"""Datasets inside a research project: every version kept, where the data came from, what changed, and whether it fits the study.

A dataset record (in research_projects.datasets) describes its CURRENT version at the top level, so everything that
only wants "the data" keeps working. 'versions' holds each one ever added, oldest first:

  {n, file, ext, rows, ncols, source, added_at, sha, what: [text], cleaning: {before, after, fixed, left} | None}

Nothing is overwritten. Going back to an older version adds a new version that points at the old file.

origin   'collected' | 'existing' | 'simulated' | None (not said yet)
         Simulated is decided here, never by the person, and can't be changed to anything else.
"""
from __future__ import annotations

import difflib
import hashlib
import logging
import re
import time

import pandas as pd

from research import files, history
from research.projects import MAX_DATASETS, PROJECTS, ProjectError, _frame, _store, get_for, owned

logger = logging.getLogger(__name__)
MAX_VERSIONS = 15
LABEL, LABEL_VALUE = "simulated_data", "SIMULATED, not real responses"
ORIGINS = {"collected": "Collected for this study", "existing": "Already existed", "simulated": "Simulated"}


# ---------------------------------------------------------------- reading a record

def versions(d: dict) -> list[dict]:
    """Datasets added before versions existed have exactly one: the file they were added with."""
    return d.get("versions") or [{"n": 1, "file": d["file"], "ext": d["ext"], "rows": d.get("rows"), "ncols": len(d.get("columns") or []),
                                  "source": d.get("source") or {}, "added_at": d.get("added_at"), "sha": None, "what": [], "cleaning": None}]


def origin(d: dict):
    if d.get("origin"):
        return d["origin"]
    return "collected" if any((v.get("source") or {}).get("kind") == "questionnaire" for v in versions(d)) else None


def is_simulated(d: dict) -> bool:
    return d.get("origin") == "simulated"


def was(d: dict, kind: str) -> bool:
    return any((v.get("source") or {}).get("kind") == kind for v in versions(d))


def all_files(d: dict) -> set:
    return {(v["file"], v["ext"]) for v in versions(d)} | {(d["file"], d["ext"])}


def public(d: dict) -> dict:
    vs = versions(d)
    return {**{k: d.get(k) for k in ("id", "name", "rows", "columns", "added_at", "origin_note")}, "source": {"kind": (d.get("source") or {}).get("kind")},
            "library": next(({"repository": x.get("repository"), "doi": x.get("doi"), "licence": x.get("licence")} for v in vs if (x := v.get("source") or {}).get("kind") == "library"), None),
            "origin": origin(d), "simulated": is_simulated(d), "version": vs[-1]["n"], "can_refresh": was(d, "questionnaire"), "cleaning_sent": bool(d.get("job")),
            "simulation": {k: d["simulation"][k] for k in ("seed", "n", "made_at", "summary")} if d.get("simulation") else None,
            "versions": [{"n": v["n"], "rows": v["rows"], "ncols": v["ncols"], "added_at": v["added_at"], "kind": (v.get("source") or {}).get("kind"),
                          "what": v.get("what") or [], "cleaning": v.get("cleaning")} for v in reversed(vs)]}


def _label_column(df: pd.DataFrame):
    """The marker Omixa puts in simulated files. It survives a download, a clean and an upload."""
    for c in df.columns:
        if re.sub(r"[\W_]+", " ", str(c)).strip().lower() == "simulated data":
            if len(df) and df[c].astype(str).str.lower().str.contains("simulat").mean() > 0.5:
                return c
    return None


def without_label(df: pd.DataFrame) -> pd.DataFrame:
    c = _label_column(df)
    return df if c is None else df.drop(columns=[c])


def _find(p: dict, did: str) -> dict:
    d = next((d for d in p.get("datasets") or [] if d["id"] == did), None)
    if not d:
        raise ProjectError("Not found.", 404)
    return d


def _put(pid: str, d: dict) -> None:
    """Writes one dataset back into the project as it is NOW, so work done meanwhile on another dataset isn't lost."""
    now = _store().rec_get(PROJECTS, pid) or {}
    rows = now.get("datasets") or []
    if not any(x["id"] == d["id"] for x in rows):
        raise ProjectError("That dataset was removed.", 404)
    _store().rec_put(PROJECTS, pid, {"datasets": [d if x["id"] == d["id"] else x for x in rows]}, merge=True)


# ---------------------------------------------------------------- adding

def changes(old: pd.DataFrame, new: pd.DataFrame) -> list[str]:
    """What is different, counted from the two files. Cell by cell only when the rows still line up."""
    out = []
    diff = len(new) - len(old)
    if diff:
        out.append(f"{abs(diff):,} {'more' if diff > 0 else 'fewer'} row{'s' if abs(diff) != 1 else ''}")
    a, b = [str(c) for c in old.columns], [str(c) for c in new.columns]
    for word, cols in (("Columns added", [c for c in b if c not in a]), ("Columns removed", [c for c in a if c not in b])):
        if cols:
            out.append(f"{word}: {', '.join(cols[:6])}" + (f" and {len(cols) - 6} more" if len(cols) > 6 else ""))
    if not diff and len(set(a)) == len(a) and len(set(b)) == len(b):
        o, n = old.set_axis(a, axis=1).reset_index(drop=True), new.set_axis(b, axis=1).reset_index(drop=True)
        counts = [(c, int((o[c].fillna("").astype(str) != n[c].fillna("").astype(str)).sum())) for c in a if c in n.columns]
        counts = sorted((x for x in counts if x[1]), key=lambda x: -x[1])
        for c, k in counts[:5]:
            out.append(f"{k:,} cell{'s' if k != 1 else ''} different in {c}")
        if len(counts) > 5:
            out.append(f"Changes in {len(counts) - 5} more columns")
    return out


def cleaning_notes(job_id: str):
    """The cleaner's own summary of that job, in the words the person saw on the cleaning page."""
    import json

    import db as metadata_db
    plain = metadata_db.get_plain(job_id)
    if not plain:                      # cleaned by a background worker: the summary is in the job's result
        try:
            r = json.loads((metadata_db.get_job(job_id) or {}).get("result_json") or "{}")
            plain = ((r.get("cleaning_summary") or {}).get("quality_comparison") or r.get("quality_comparison") or {}).get("plain")
        except ValueError:
            plain = None
    if not plain:
        return None
    return {"before": plain.get("before"), "after": plain.get("after"), "fixed": [str(x.get("text"))[:200] for x in (plain.get("fixed") or [])[:20]],
            "left": [str(x.get("text"))[:200] for x in (plain.get("left") or [])[:20]]}


def new_record(p: dict, name: str, source: dict, data: bytes, ext: str, simulation=None) -> dict:
    df = _frame(data, ext)
    fid = files.put(p["id"], ext, data)
    now, cols = time.time(), [str(c) for c in df.columns][:300]
    v = {"n": 1, "file": fid, "ext": ext, "rows": int(len(df)), "ncols": len(df.columns), "source": source, "added_at": now, "sha": hashlib.sha256(data).hexdigest(),
         "what": [], "cleaning": cleaning_notes(source["job"]) if source.get("kind") == "cleaned" else None}
    simulated = bool(simulation) or _label_column(df) is not None
    return {"id": files.new_id(), "file": fid, "ext": ext, "name": name, "source": source, "rows": v["rows"], "columns": cols, "added_at": now, "versions": [v],
            "origin": "simulated" if simulated else "collected" if source.get("kind") == "questionnaire" else None, "simulation": simulation}


def add_version(user: dict, p: dict, d: dict, source: dict, data: bytes, ext: str) -> dict:
    vs = versions(d)
    sha = hashlib.sha256(data).hexdigest()
    if sha == vs[-1].get("sha"):
        raise ProjectError("That’s the same as the version you already have, so nothing was added.", 409)
    if len(vs) >= MAX_VERSIONS:
        raise ProjectError(f"A dataset can hold {MAX_VERSIONS} versions. Add this one as a new dataset instead.")
    df = _frame(data, ext)
    marked = _label_column(df) is not None
    if marked and not is_simulated(d):
        raise ProjectError("That file is simulated data, so it can’t become a version of your real data. Add it as its own dataset.")
    if is_simulated(d) and not marked:
        raise ProjectError("This dataset is simulated. Add real data as its own dataset, so the two never get mixed up.")
    try:
        what = changes(_frame(files.get(p["id"], d["file"], d["ext"]), d["ext"]), df)
    except Exception:
        logger.warning("research: could not compare dataset versions")
        what = []
    fid = files.put(p["id"], ext, data)
    return _push(user, p, d, {"file": fid, "ext": ext, "rows": int(len(df)), "ncols": len(df.columns), "source": source, "sha": sha, "what": what,
                              "cleaning": cleaning_notes(source["job"]) if source.get("kind") == "cleaned" else None}, [str(c) for c in df.columns][:300],
                 {"cleaned": "after cleaning", "questionnaire": "with the latest responses"}.get(source.get("kind"), "from a new file"))


def _push(user, p, d, v, columns, how) -> dict:
    vs = versions(d)
    v = {**v, "n": vs[-1]["n"] + 1, "added_at": time.time()}
    d = {**d, "file": v["file"], "ext": v["ext"], "rows": v["rows"], "columns": columns, "source": v["source"], "added_at": v["added_at"], "versions": vs + [v], "job": None}
    _put(p["id"], d)
    if v["source"].get("kind") != "cleaned" and not is_simulated(d):       # "already clean" was said about the data before this
        from research import spec
        steps = spec.record(p["id"])["steps"]
        if "clean" in steps:
            spec.touch(p["id"], {"steps": {k: x for k, x in steps.items() if k != "clean"}})
    history.add(p["id"], user, "dataset", f"{d['name']}: version {v['n']} added {how} ({v['rows']:,} rows)", dataset=d["id"], version=v["n"])
    return d


# ---------------------------------------------------------------- what a person can do

def replace_with_file(user, pid, did, filename, data):
    p = owned(user["uid"], pid)
    ext = files.ext_of(filename)
    if ext not in ("csv", "xlsx", "xls"):
        raise ProjectError("Upload a CSV or Excel file.")
    return add_version(user, p, _find(p, did), {"kind": "upload"}, data, ext)


def refresh(user, pid, did):
    from questionnaires import export, service
    p = owned(user["uid"], pid)
    d = _find(p, did)
    src = next((v["source"] for v in reversed(versions(d)) if (v.get("source") or {}).get("kind") == "questionnaire"), None)
    if not src:
        raise ProjectError("This data didn’t come from an Omixa questionnaire.")
    store = _store()
    try:
        doc = service.get_owned(store, user["uid"], src["id"])
    except service.QError:
        raise ProjectError("That questionnaire was deleted, so there’s nothing new to bring in.", 404)
    items = store.all_responses(user["uid"], src["id"])
    if not items:
        raise ProjectError("This questionnaire has no responses.")
    data = export.to_csv(doc, items, use_vars=False, meta=False, bom=False)
    last = next(v for v in reversed(versions(d)) if (v.get("source") or {}).get("kind") == "questionnaire")
    if last.get("sha") == hashlib.sha256(data).hexdigest():
        raise ProjectError("No new responses since you last brought them in.", 409)
    return add_version(user, p, d, src, data, "csv")


def use_version(user, pid, did, n):
    p = owned(user["uid"], pid)
    d = _find(p, did)
    vs = versions(d)
    v = next((v for v in vs if v["n"] == n), None)
    if not v:
        raise ProjectError("Not found.", 404)
    if v is vs[-1]:
        raise ProjectError("You’re already using that version.")
    if len(vs) >= MAX_VERSIONS:
        raise ProjectError(f"A dataset can hold {MAX_VERSIONS} versions.")
    df = _frame(files.get(p["id"], v["file"], v["ext"]), v["ext"])
    return _push(user, p, d, {**{k: v.get(k) for k in ("file", "ext", "rows", "ncols", "source", "sha", "cleaning")}, "what": [f"Same as version {n}"]},
                 [str(c) for c in df.columns][:300], f"by going back to version {n}")


def version_bytes(uid, pid, did, n):
    p = owned(uid, pid)
    d = _find(p, did)
    v = next((v for v in versions(d) if v["n"] == n), None)
    if not v:
        raise ProjectError("Not found.", 404)
    return files.get(p["id"], v["file"], v["ext"]), d, v


def set_origin(user, pid, did, value, note):
    p = owned(user["uid"], pid)
    d = _find(p, did)
    if is_simulated(d):
        raise ProjectError("Simulated data always stays marked as simulated.")
    if value not in ("collected", "existing"):
        raise ProjectError("Say whether you collected it or it already existed.")
    note = re.sub(r"\s+", " ", str(note or "")).strip()[:300]
    if value == "existing" and len(note) < 3:
        raise ProjectError("Say where it came from: the organisation, report or website.")
    if (d.get("origin"), d.get("origin_note")) != (value, note):
        d = {**d, "origin": value, "origin_note": note}
        _put(p["id"], d)
        history.add(p["id"], user, "dataset", f"{d['name']}: {ORIGINS[value].lower()}" + (f", {note}" if note else ""), dataset=did)
    return d


def send_to_cleaning(user, pid, did) -> dict:
    """Project -> Omixa Data. The job number is remembered, so the cleaned copy comes back as a new version of this dataset."""
    from urllib.parse import quote

    from accounts import features
    from routes.upload import job_from_bytes
    p = owned(user["uid"], pid)
    d = _find(p, did)
    data = files.get(p["id"], d["file"], d["ext"])
    top = features.limit(user, "data.file_mb")
    if len(data) > top * 1024 * 1024:
        raise ProjectError(f"This file is bigger than the {top} MB the cleaner takes on your plan.", 413)
    safe = re.sub(r"[^A-Za-z0-9 _-]+", "", d["name"]).strip()[:60] or "dataset"
    name = f"{safe}.{d['ext']}"
    job = job_from_bytes(data, d["ext"], name, user["uid"])
    if not job:
        raise ProjectError("Omixa couldn’t open this for cleaning. Try again.", 503)
    _put(p["id"], {**d, "job": job})
    return {"job_id": job, "url": f"/?job={job}&name={quote(name)}&size={len(data)}#tool"}


def waiting_for(p: dict, job_id: str):
    return next((d for d in p.get("datasets") or [] if job_id and d.get("job") == job_id), None)


def add_simulated(user, pid, raw) -> dict:
    from research import simulate
    p = owned(user["uid"], pid)
    if len(p.get("datasets") or []) >= MAX_DATASETS:
        raise ProjectError(f"A project can hold up to {MAX_DATASETS} datasets. Remove one first.")
    try:
        df, record = simulate.make(raw)
    except simulate.SimulationError as exc:
        raise ProjectError(str(exc))
    df.insert(0, LABEL, LABEL_VALUE)
    d = new_record(p, "Practice data (simulated)", {"kind": "simulated"}, df.to_csv(index=False).encode("utf-8"), "csv", simulation=record)
    now = _store().rec_get(PROJECTS, p["id"])
    _store().rec_put(PROJECTS, p["id"], {"datasets": list(now.get("datasets") or []) + [d]}, merge=True)
    history.add(p["id"], user, "dataset", f"Simulated practice data made: {record['n']:,} rows, seed {record['seed']}", dataset=d["id"])
    return d


# ---------------------------------------------------------------- does it fit the study?

def _norm(t) -> str:
    return re.sub(r"[\W_]+", " ", str(t).lower()).strip()


def match(name: str, columns: list[str]):
    """The column that looks like a planned variable, or None. Close spelling counts; a guess doesn't."""
    want = _norm(name)
    exact = [c for c in columns if _norm(c) == want]
    if exact:
        return exact[0]
    words = set(want.split())
    inside = [c for c in columns if words and words <= set(_norm(c).split())]
    if len(inside) == 1:
        return inside[0]
    close = [(difflib.SequenceMatcher(None, want, _norm(c)).ratio(), c) for c in columns]
    best = max(close, default=(0, None))
    return best[1] if best[0] >= 0.82 else None


PERSONAL = re.compile(r"(?<![a-z])(full ?name|first ?name|last ?name|surname|name|e ?-?mail|phone|mobile|whatsapp|matric|reg(istration)? ?no|address|bvn|nin)(?![a-z])", re.I)


def check(uid: str, pid: str, did: str) -> dict:
    """Compares the data with the study details, then looks for the usual problems. Reports; never changes anything."""
    from protools import describe as D
    from research import spec
    p, _ = get_for(uid, pid)
    d = _find(p, did)
    df = without_label(_frame(files.get(p["id"], d["file"], d["ext"]), d["ext"]))
    s = spec.record(pid)["spec"]
    cols = [str(c) for c in df.columns]
    df = df.set_axis(cols, axis=1)
    if len(set(cols)) < len(cols):
        raise ProjectError("Two columns have the same name. Rename one, then check again.")
    V = {v.name: v for v in D.describe(df)}
    study, look, planned = [], [], {}
    n = len(df)
    if s["sample_size"]:
        study.append({"ok": n >= s["sample_size"], "text": f"{n:,} rows. You planned for {s['sample_size']:,}."})
    fits = {"numbers": ("numeric",), "groups": ("categorical", "likert"), "scale": ("likert", "numeric", "categorical")}
    for var in s["iv"] + s["dv"] + s["other"]:
        c = match(var["name"], cols)
        if not c:
            study.append({"ok": False, "text": f"No column looks like “{var['name']}”. It may have a different name in the file."})
            continue
        planned[c] = var["kind"]
        v = V[c]
        same = "" if _norm(c) == _norm(var["name"]) else f" (column “{c[:80]}”)"
        # a short run of numbers (0 to 8 hours) is still numbers
        numeric = v.kind == "numeric" or bool(v.stats and v.kind == "categorical")
        if var["kind"] and v.kind not in fits[var["kind"]] and not (var["kind"] == "numbers" and numeric):
            study.append({"ok": False, "text": f"“{var['name']}”{same} should be {dict(numbers='numbers', groups='groups', scale='a rating scale')[var['kind']]}, but the column doesn’t look like that."})
        elif not v.valid:
            study.append({"ok": False, "text": f"“{var['name']}”{same} is there but empty."})
        else:
            study.append({"ok": True, "text": f"“{var['name']}”{same}: {v.valid:,} of {n:,} answered."})
    ids = [c for c in cols if V[c].kind == "identifier"]
    rest = [c for c in cols if c not in ids]
    dup = int(df[rest].astype(str).apply(lambda x: x.str.strip()).duplicated().sum()) if len(rest) > 2 else 0
    if dup:
        look.append(f"{dup:,} row{'s have' if dup != 1 else ' has'} exactly the same answers as another row. {'They' if dup != 1 else 'It'} may be repeated submissions.")
    empty = [(c, V[c]) for c in cols if V[c].missing_pct > 20]
    for c, v in sorted(empty, key=lambda x: -x[1].missing_pct)[:6]:
        look.append(f"“{c[:80]}” is blank for {v.missing_pct:g}% of rows.")
    for c in cols:
        v = V[c]
        if v.kind == "identifier" or not v.valid:
            continue
        nums = pd.Series([x for x in (D._num(x) for x in df[c]) if x is not None], dtype=float)
        if v.kind in ("text", "categorical") and 0.5 < len(nums) / v.valid < 0.98 and v.valid - len(nums) > 0:
            look.append(f"“{c[:80]}” is mostly numbers, but {v.valid - len(nums):,} entr{'ies aren’t' if v.valid - len(nums) != 1 else 'y isn’t'}.")
        elif len(nums) >= 10 and (v.kind == "numeric" or (v.kind == "categorical" and v.stats and planned.get(c) != "groups")):
            q1, q3 = nums.quantile(.25), nums.quantile(.75)
            far = nums[(nums < q1 - 3 * (q3 - q1)) | (nums > q3 + 3 * (q3 - q1))] if q3 > q1 else nums[:0]
            if len(far):
                eg = far.iloc[(far - nums.median()).abs().argmax()]
                look.append(f"“{c[:80]}” has {len(far):,} value{'s' if len(far) != 1 else ''} far from the rest, such as {eg:g}. Check {'them' if len(far) != 1 else 'it'} against your records before you change anything.")
        elif v.kind == "categorical" and planned.get(c) in ("groups", ""):
            tiny = [str(k) for k, k_n, _ in v.freq if k_n < 5]
            if tiny and len(v.freq) > 1:
                look.append(f"“{c[:80]}” has groups with fewer than 5 people ({', '.join(x[:30] for x in tiny[:4])}). Comparisons with them won’t be reliable.")
    who = [c for c in cols if PERSONAL.search(c.replace("_", " ")) and V[c].valid]
    private = f"This file can identify people ({', '.join(x[:40] for x in who[:5])}). Remove those columns before you share it, unless your ethics approval covers it." if who else None
    score = None
    if n <= 20000:
        try:
            from cleaning.quality_report import generate_report
            score = generate_report(df).get("score")
        except Exception:
            logger.exception("research: quality score failed")
    return {"version": versions(d)[-1]["n"], "rows": n, "columns": len(cols), "score": score, "study": study, "look": look[:15], "private": private,
            "simulated": is_simulated(d), "has_details": bool(s["iv"] or s["dv"] or s["sample_size"])}
