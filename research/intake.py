"""Responses that keep coming in: Omixa questionnaires, Google Forms and KoboToolbox -> a research dataset.

  pull(user, source)          the responses as they were sent, with a number for each one
  waiting(user, pid, did)     what a refresh would bring in, before anything changes
  refresh(user, pid, did)     adds them as a new version; earlier versions, results and cleaning stay as they were
  clean_again(user, pid, did) repeats the last cleaning choices on the newest version

How responses are recognised:
  Omixa questionnaire   its own response number
  KoboToolbox           Kobo's submission number
  Google Forms          the time it was submitted, because the responses sheet has no number. Editing a response in
                        Google changes that time, so it counts as one deleted and one new.

Nothing here writes to the form. A response deleted at the source stays in the versions that already had it.
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import logging
import time

from research import datasets, files
from research.projects import ProjectError, _frame, _store, owned

logger = logging.getLogger(__name__)
LOCKS, HOLD = "locks", 180


@contextlib.contextmanager
def lock(name: str, busy: str):
    """One at a time, across every server process. A lock left behind by a crash lets go after three minutes."""
    store, mine = _store(), hashlib.sha256(f"{name}{time.time_ns()}".encode()).hexdigest()[:16]
    rid = hashlib.sha256(name.encode()).hexdigest()[:32]

    def take(old):
        return None if old and old.get("by") and old.get("until", 0) > time.time() else {"by": mine, "until": time.time() + HOLD}
    if (store.rec_update(LOCKS, rid, take) or {}).get("by") != mine:
        raise ProjectError(busy, 409)
    try:
        yield
    finally:
        store.rec_update(LOCKS, rid, lambda old: {"by": None} if old and old.get("by") == mine else None)


def _print(row) -> str:
    return hashlib.sha256("\x1f".join("" if v is None else str(v) for v in row).encode()).hexdigest()[:12]


def _csv(rows) -> bytes:
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8")


def _same_shape(rows):
    width = len(rows[0])
    return [list(r[:width]) + [""] * (width - len(r)) for r in rows]


def pull(user: dict, src: dict) -> dict:
    if src.get("kind") == "questionnaire":
        return _from_omixa(user, src["id"])
    if src.get("kind") == "connection":
        return _from_connection(user, src["id"])
    raise ProjectError("This data didn’t come from a form, so there’s nothing to bring in. Upload the newer file instead.")


def _from_omixa(user, qid):
    from questionnaires import export, service
    store = _store()
    try:
        doc = service.get_owned(store, user["uid"], qid)
    except service.QError:
        raise ProjectError("That questionnaire was deleted, so there’s nothing new to bring in.", 404)
    items = store.all_responses(user["uid"], qid)
    if not items:
        raise ProjectError("This questionnaire has no responses yet.")
    rows = list(export.rows(doc, items, use_vars=False, meta=False))
    return {"name": doc.get("title") or "Questionnaire", "provider": "omixa", "data": _csv(rows), "columns": [str(c) for c in rows[0]],
            "keys": [[r["id"], _print(row)] for r, row in zip(items, rows[1:])]}


def _from_connection(user, cid):
    from accounts.entitlements import effective
    from connectors import google, kobo, sync
    from questionnaires.export import _safe
    if not effective(user)["is_pro"]:
        raise ProjectError("Connected Google Forms and KoboToolbox come with Omixa Pro.", 402, upgrade_required=True)
    conn = _store().get_doc(sync.KIND, user["uid"], str(cid)[:40])
    if not conn:
        raise ProjectError("That form isn’t connected any more. Connect it again from Live cleaning.", 404)
    try:
        if conn["provider"] == "google":
            rows = sync.google_client(user["uid"]).read(conn["source_id"], conn["tab"])
            ids = _by_time(rows)
        else:
            recs = sync.kobo_client(user["uid"]).records(conn["source_id"])
            rows, ids = kobo.records_to_rows(recs), [str(r.get("_id") or r.get("_uuid") or i) for i, r in enumerate(recs)]
    except (google.GoogleError, kobo.KoboError) as exc:
        raise ProjectError(str(exc), 409)
    if len(rows) < 2:
        raise ProjectError("This form has no responses yet.")
    head = [str(h).strip() or f"Column {i + 1}" for i, h in enumerate(rows[0])]
    rows = _same_shape([head] + [[_safe(v) for v in r] for r in rows[1:]])
    return {"name": conn.get("name") or "Connected form", "provider": conn["provider"], "data": _csv(rows), "columns": head,
            "keys": [[i, _print(r)] for i, r in zip(ids, rows[1:])]}


def _by_time(rows):
    """Google's first column is the time submitted. Two people in the same second are told apart by their order."""
    seen, out = {}, []
    for r in rows[1:]:
        t = str(r[0]) if r else ""
        seen[t] = seen.get(t, 0) + 1
        out.append(f"{t}#{seen[t]}")
    return out


# ---------------------------------------------------------------- what is new

def _had(p: dict, v: dict, new_keys):
    """The numbered responses in an earlier pull. Pulls from before numbers were kept are matched on what they say."""
    if v.get("keys"):
        try:
            return dict(json.loads(files.get(p["id"], v["keys"], "txt")))
        except Exception:
            logger.warning("research: response numbers missing for a dataset version")
    left, out = {}, {}
    for i, r in enumerate(_frame(files.get(p["id"], v["file"], v["ext"]), v["ext"]).itertuples(index=False)):
        left.setdefault(_print(r), []).append(i)
    for k, h in new_keys:
        if left.get(h):
            left[h].pop()
            out[k] = h
    out.update({f"?{i}": h for h, xs in left.items() for i in xs})
    return out


def compare(p: dict, v: dict, got: dict) -> dict:
    now, old = dict(got["keys"]), _had(p, v, got["keys"])
    before = [str(c) for c in _frame(files.get(p["id"], v["file"], v["ext"]), v["ext"]).columns]
    added, dropped = [c for c in got["columns"] if c not in before], [c for c in before if c not in got["columns"]]
    n, g = [k for k in now if k not in old], [k for k in old if k not in now]
    # a new or removed question alters every row, so "changed" would only mean "the form changed"
    c = [] if added or dropped or len(got["columns"]) != len(before) else [k for k in now if k in old and old[k] != now[k]]
    s = lambda xs: "" if len(xs) == 1 else "s"      # noqa: E731
    lines = [f"{len(n):,} new response{s(n)}"] if n else []
    lines += [f"{len(c):,} response{s(c)} changed since last time"] if c else []
    lines += [f"{len(g):,} response{s(g)} no longer in the form. Earlier versions still have {'it' if len(g) == 1 else 'them'}"] if g else []
    lines += [f"Questions added: {', '.join(x[:80] for x in added[:6])}"] if added else []
    lines += [f"Questions removed: {', '.join(x[:80] for x in dropped[:6])}"] if dropped else []
    return {"new": len(n), "changed": len(c), "gone": len(g), "columns_added": added[:20], "columns_removed": dropped[:20], "total": len(now), "lines": lines}


def _look(user, pid, did):
    p = owned(user["uid"], pid)
    d = datasets._find(p, did)
    v = datasets.last_pull(d)
    if not v:
        raise ProjectError("This data didn’t come from a form, so there’s nothing to bring in. Upload the newer file instead.")
    got = pull(user, v["source"])
    if v.get("sha") == hashlib.sha256(got["data"]).hexdigest():
        return p, d, v, got, None
    diff = compare(p, v, got)
    return p, d, v, got, diff if diff["lines"] else None


def waiting(user: dict, pid: str, did: str) -> dict:
    """Shown before a refresh. Reads only."""
    from research import runs
    p, d, v, got, diff = _look(user, pid, did)
    cur = datasets.versions(d)[-1]["n"]
    using = [r for r in runs.rows(p["id"]) if r["dataset"] == did and r["version"] == cur]
    return {"changes": diff, "results": [json.loads(r["result"])["title"] for r in using][:20], "version": cur, "clean_again": bool(datasets.last_cleaning(d)),
            "google": got["provider"] == "google"}


def refresh(user: dict, pid: str, did: str) -> dict:
    with lock(f"refresh:{pid}:{did}", "Omixa is already bringing in these responses. Give it a moment, then reload."):
        p, d, v, got, diff = _look(user, pid, did)
        if not diff:
            raise ProjectError("No new responses since you last brought them in.", 409)
        return datasets.add_version(user, p, d, v["source"], got["data"], "csv", what=diff["lines"], keys=got["keys"])


# ---------------------------------------------------------------- the same cleaning again

def clean_again(user: dict, pid: str, did: str) -> dict:
    """Runs the choices from the last cleaning on the version in use. Counts as a normal clean on the person's plan."""
    from accounts import credits, features
    from accounts.entitlements import effective
    from cleaning.engine import FeatureNotAvailable, RuleConfigError
    from config import Config
    from processing.pipeline import run_pipeline
    from protools import loader
    from routes.upload import job_from_bytes
    from utils.security import client_key
    from utils.session import current_session_hash
    import db as metadata_db
    p = owned(user["uid"], pid)
    d = datasets._find(p, did)
    kept = datasets.last_cleaning(d)
    if not kept:
        raise ProjectError("Omixa doesn’t have the choices from your last cleaning. Choose Clean it instead.")
    if datasets.versions(d)[-1].get("cleaning"):
        raise ProjectError("This version is already cleaned.")
    if Config.PROCESSING_MODE == "queue":
        raise ProjectError("Choose Clean it instead. Cleaning runs in the background on this server.", 409)
    s, uid, sess, pro = json.loads(kept["settings"]), user["uid"], current_session_hash(), effective(user)["is_pro"]
    data = files.get(p["id"], d["file"], d["ext"])
    if len(data) > features.limit(user, "data.file_mb") * 1024 * 1024:
        raise ProjectError("This file is bigger than the cleaner takes on your plan.", 413)
    with lock(f"clean:{pid}:{did}", "Omixa is already cleaning this. Give it a moment, then reload."):
        job = job_from_bytes(data, d["ext"], f"{d['name'][:60]}.{d['ext']}", uid)
        if not job:
            raise ProjectError("Omixa couldn’t open this for cleaning. Try again.", 503)
        try:
            credits.charge(job, uid, sess, pro, ip=client_key())
        except credits.OutOfCredits as exc:
            body = exc.to_response()
            raise ProjectError(body.get("error") or "You’ve used today’s free cleans.", 402, upgrade_required=True)
        started = time.monotonic()
        try:
            out = run_pipeline(job, rules=s.get("rules"), resolutions=s.get("resolutions"), has_header=s.get("has_header") is not False, pro=pro, profile=None,
                               cleaning_profile=s.get("cleaning_profile"), leave_as_is=s.get("leave_as_is"), options=s.get("options"))
        except (RuleConfigError, FeatureNotAvailable):
            credits.refund(job, uid, sess)
            raise ProjectError("Your last cleaning used a column or a Pro choice that isn’t available now. Choose Clean it and look through the choices.", 422)
        except Exception:
            credits.refund(job, uid, sess)
            logger.exception("research: repeating a clean failed")
            raise ProjectError("The cleaning didn’t finish, and nothing changed. Choose Clean it instead.", 422)
        summ = out.get("cleaning_summary") or {}
        metadata_db.record_processed(job, rows_in=out.get("rows_in", 0), rows_out=out.get("rows_out", 0), columns_in=summ.get("counts", {}).get("columns_processed", 0),
                                     quality_before=out.get("quality_report_before"), quality_after=out.get("quality_report"), rules_applied=out.get("rules_applied") or [],
                                     processing_ms=round((time.monotonic() - started) * 1000))
        plain = (summ.get("quality_comparison") or out.get("quality_comparison") or {}).get("plain")
        if plain:
            metadata_db.set_plain(job, {**plain, "settings": s})
        return datasets.add_version(user, p, d, {"kind": "cleaned", "job": job}, loader.cleaned_bytes(job), (metadata_db.get_job(job) or {}).get("cleaned_ext") or d["ext"])


# ---------------------------------------------------------------- choosing a project from another part of Omixa

def choices(user: dict, qid: str = "", cid: str = "") -> list[dict]:
    """The person's projects, and which already hold this form, so the same responses aren't added twice."""
    from research.projects import PROJECTS
    want = ("questionnaire", qid) if qid else ("connection", cid) if cid else None
    out = []
    for p in _store().rec_find(PROJECTS, {"owner": user["uid"]}, limit=500):
        if p.get("deleted"):
            continue
        has = next((d for d in p.get("datasets") or [] if want and (s := datasets.live_source(d)) and (s.get("kind"), s.get("id")) == want), None)
        out.append({"id": p["id"], "title": p["title"], "updated_at": p.get("updated_at"), "has": {"id": has["id"], "name": has["name"], "rows": datasets.last_pull(has)["rows"]} if has else None})
    return sorted(out, key=lambda x: -(x["updated_at"] or 0))


def outdated(p: dict, rows: list[dict]) -> dict:
    """dataset id -> saved results made from an earlier version of it that haven't been run again on the current one."""
    now = {d["id"]: datasets.versions(d)[-1]["n"] for d in p.get("datasets") or []}
    key = lambda r: (r["dataset"], r["tool"], json.dumps(r["args"], sort_keys=True))      # noqa: E731
    fresh = {key(r) for r in rows if now.get(r["dataset"]) == r["version"]}
    out = {}
    for r in rows:
        if r["dataset"] in now and r["version"] != now[r["dataset"]] and key(r) not in fresh:
            fresh.add(key(r))                 # the same test on versions 1 and 2 needs running once, not twice
            out.setdefault(r["dataset"], []).append(r["id"])
    return out


def fresh(p: dict) -> dict:
    """dataset id -> responses at the source beyond the ones already brought in. Counts only, so it's cheap enough for every
    page view: Omixa questionnaires count as they arrive; connected forms use the count from their last sync."""
    from connectors import sync
    store, out = _store(), {}
    for d in p.get("datasets") or []:
        v = datasets.last_pull(d)
        if not v:
            continue
        try:
            if v["source"]["kind"] == "questionnaire":
                doc = store.get_doc("questionnaires", p["owner"], v["source"]["id"]) or {}
                n = (store.get_form_link(doc["public_id"]) or {}).get("response_count") if doc.get("public_id") else None
            else:
                n = (store.get_doc(sync.KIND, p["owner"], v["source"]["id"]) or {}).get("rows")
        except Exception:
            logger.exception("research: could not count new responses")
            continue
        if n and n > (v.get("rows") or 0):
            out[d["id"]] = n - (v.get("rows") or 0)
    return out
