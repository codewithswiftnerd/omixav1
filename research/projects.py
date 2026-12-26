"""Research projects: a home for one piece of research (a final-year project, MSc or PhD work).

  research_projects/<pid>   owner, title, level, field, stage, summary, shared_with [uid], datasets [...]
  research_comments/<id>    project, author, author_name, text (supervisor feedback and replies)

A dataset is a durable copy (research/files.py) of either a cleaned Omixa Data file, the responses of one of the
owner's questionnaires, or a file the owner uploads, so it doesn't vanish when a cleaning job expires.

Who sees what:
  owner        everything, and decides who else sees it
  supervisor   someone the owner shares the project with: title, notes, datasets' column list and analyses,
               deliverables from expert help, and comments. They can't download raw data or change anything
               except adding comments.
"""
from __future__ import annotations

import io
import re
import time
from typing import Optional

import pandas as pd

from research import files, history

PROJECTS, COMMENTS, SHARES = "research_projects", "research_comments", "research_shares"
LEVELS = {"undergraduate": "Undergraduate project", "masters": "Master’s", "phd": "PhD", "other": "Other research"}
STAGES = {"planning": "Planning", "collecting": "Collecting data", "analysing": "Analysing", "writing": "Writing up", "done": "Finished"}
MAX_DATASETS = 10
MAX_ROWS = 200_000


class ProjectError(Exception):
    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.message, self.status, self.extra = message, status, extra


def _store():
    from accounts.store import get_store
    return get_store()


def _clean(t, n=200) -> str:
    return re.sub(r"[ \t]+", " ", str(t or "")).strip()[:n]


# ---------------------------------------------------------------- access

def get_for(uid: str, pid: str) -> tuple[dict, str]:
    """(project, 'owner' | 'supervisor') or 404. Nobody else learns it exists."""
    p = _store().rec_get(PROJECTS, pid) if pid and len(pid) <= 40 else None
    if not p or p.get("deleted"):
        raise ProjectError("Not found.", 404)
    if p["owner"] == uid:
        return p, "owner"
    if uid in (p.get("shared_with") or []):
        return p, "supervisor"
    raise ProjectError("Not found.", 404)


def owned(uid: str, pid: str) -> dict:
    p, role = get_for(uid, pid)
    if role != "owner":
        raise ProjectError("Only the project owner can do this.", 403)
    return p


# ---------------------------------------------------------------- projects

def list_for(uid: str) -> dict:
    store = _store()
    mine = [p for p in store.rec_find(PROJECTS, {"owner": uid}, limit=500) if not p.get("deleted")]
    shared = []
    for sh in store.rec_find(SHARES, {"uid": uid}, limit=500):
        p = store.rec_get(PROJECTS, sh["project"])
        if p and not p.get("deleted") and uid in (p.get("shared_with") or []):
            shared.append(p)
    mine.sort(key=lambda p: -(p.get("updated_at") or 0))
    return {"mine": [summary(p) for p in mine], "shared": [summary(p, with_owner=True) for p in shared]}


def with_glance(uid: str, rows: list[dict]) -> list[dict]:
    """Adds what's next for each project. One query for all of them; the few most recent without a saved summary are worked out."""
    from research import plan, spec
    have = {r["id"]: r.get("glance") for r in _store().rec_find(spec.SPECS, {"owner": uid}, limit=500)}
    for i, p in enumerate(rows):
        g = have.get(p["id"])
        if g is None and i < 3:
            try:
                plan.workspace(uid, p["id"])
                g = (_store().rec_get(spec.SPECS, p["id"]) or {}).get("glance")
            except Exception:
                g = None
        p["glance"] = g
    return rows


def summary(p: dict, with_owner: bool = False) -> dict:
    out = {k: p.get(k) for k in ("id", "title", "level", "field", "stage", "updated_at", "created_at")}
    out["datasets"] = len(p.get("datasets") or [])
    out["shared"] = bool(p.get("shared_with"))
    if with_owner:
        o = _store().get_user(p["owner"]) or {}
        out["owner_name"], out["owner_email"] = o.get("name"), o.get("email")
    return out


def create(user: dict, title: str, level: str = "undergraduate", field: str = "", summary_text: str = "") -> dict:
    from accounts import features
    title = _clean(title, 160)
    if len(title) < 3:
        raise ProjectError("Give your project a working title.")
    if level not in LEVELS:
        raise ProjectError("Choose the level of study.")
    store = _store()
    count = len([p for p in store.rec_find(PROJECTS, {"owner": user["uid"]}, limit=1000) if not p.get("deleted")])
    if count >= features.limit(user, "research.projects"):
        raise ProjectError("You’ve reached the number of research projects on your plan. Omixa Pro allows more.", 402, upgrade_required=True)
    p = store.rec_put(PROJECTS, None, {"owner": user["uid"], "title": title, "level": level, "field": _clean(field, 120),
                                       "stage": "planning", "summary": _clean(summary_text, 3000), "shared_with": [],
                                       "datasets": [], "deleted": False})
    history.add(p["id"], user, "created", f"Project started: {title}")
    return p


def update(uid: str, pid: str, raw: dict) -> dict:
    p = owned(uid, pid)
    patch = {}
    if "title" in raw:
        t = _clean(raw["title"], 160)
        if len(t) < 3:
            raise ProjectError("Give your project a working title.")
        patch["title"] = t
    if "level" in raw:
        if raw["level"] not in LEVELS:
            raise ProjectError("Choose the level of study.")
        patch["level"] = raw["level"]
    if "stage" in raw:
        if raw["stage"] not in STAGES:
            raise ProjectError("Choose a stage.")
        patch["stage"] = raw["stage"]
    for k, n in (("field", 120), ("summary", 3000)):
        if k in raw:
            patch[k] = _clean(raw[k], n)
    out = _store().rec_put(PROJECTS, p["id"], patch, merge=True)
    if patch.get("title", p["title"]) != p["title"]:
        history.add(p["id"], _store().get_user(uid), "title", f"Title changed to: {patch['title']}", change=[history.diff("Title", p["title"], patch["title"])])
    if patch.get("stage", p["stage"]) != p["stage"]:
        history.add(p["id"], _store().get_user(uid), "stage", f"Stage set to {STAGES[patch['stage']]}")
    return out


def _erase_contents(p: dict) -> None:
    """Dataset files, sharing, comments, sources, study design and history. The caller deals with the project record itself."""
    from research import datasets, runs, sources, spec, writeup
    store = _store()
    for d in p.get("datasets") or []:
        for f, ext in datasets.all_files(d):
            files.delete(p["id"], f, ext)
    for s in p.get("shared_with") or []:
        store.rec_delete(SHARES, f"{p['id']}__{s}")
    for c in store.rec_find(COMMENTS, {"project": p["id"]}, limit=5000):
        store.rec_delete(COMMENTS, c["id"])
    sources.delete_all(p["id"])
    runs.delete_all(p["id"])
    writeup.delete_all(p["id"])
    spec.delete_all(p["id"])
    history.delete_all(p["id"])


def forget_user(uid: str) -> int:
    """Account deletion: removes every research project this person owns, with its files, and takes them off projects
    shared with them. Expert-help requests stay, because they are payment records. Returns how many projects went."""
    store = _store()
    mine = store.rec_find(PROJECTS, {"owner": uid}, limit=5000)
    for p in mine:
        _erase_contents(p)
        store.rec_delete(PROJECTS, p["id"])
    for sh in store.rec_find(SHARES, {"uid": uid}, limit=5000):
        p = store.rec_get(PROJECTS, sh["project"])
        if p:
            store.rec_put(PROJECTS, p["id"], {"shared_with": [s for s in p.get("shared_with") or [] if s != uid]}, merge=True)
        store.rec_delete(SHARES, sh["id"])
    return len(mine)


def delete(uid: str, pid: str) -> None:
    p = owned(uid, pid)
    from research import services
    if any(r["status"] in services.OPEN for r in services.for_project(p["id"])):
        raise ProjectError("This project has expert help in progress. Finish or cancel it first.")
    _erase_contents(p)
    _store().rec_put(PROJECTS, p["id"], {"deleted": True, "datasets": [], "shared_with": [], "deleted_at": time.time()}, merge=True)


def view(uid: str, pid: str) -> dict:
    p, role = get_for(uid, pid)
    out = {k: p.get(k) for k in ("id", "title", "level", "field", "stage", "summary", "created_at", "updated_at")}
    out["role"] = role
    from research import datasets
    out["datasets"] = [datasets.public(d) for d in p.get("datasets") or []]
    store = _store()
    people = {s: store.get_user(s) or {} for s in p.get("shared_with") or []}
    out["supervisors"] = [{"uid": s, "name": u.get("name"), "email": u.get("email")} for s, u in people.items()]
    owner = store.get_user(p["owner"]) or {}
    out["owner"] = {"name": owner.get("name"), "email": owner.get("email")} if role != "owner" else None
    if role == "owner":
        out["suggested_supervisor"] = _institution_supervisor(uid)
    return out


def _institution_supervisor(uid: str) -> Optional[dict]:
    try:
        from accounts import institutions
        m = institutions.membership(uid)
        if m and m.get("supervisor"):
            s = _store().get_user(m["supervisor"]) or {}
            return {"uid": m["supervisor"], "name": s.get("name"), "email": s.get("email")}
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- sharing and comments

def share(uid: str, pid: str, email: str) -> dict:
    p = owned(uid, pid)
    store = _store()
    email = (email or "").strip().lower()
    target = store.find_user("email", email) if email else None
    if not target:
        raise ProjectError("No Omixa account uses that email. Ask your supervisor to sign in to Omixa once, then try again.", 404)
    if target["uid"] == uid:
        raise ProjectError("That’s your own account.")
    shared = list(p.get("shared_with") or [])
    if target["uid"] not in shared:
        if len(shared) >= 5:
            raise ProjectError("A project can be shared with up to 5 people.")
        shared.append(target["uid"])
        store.rec_put(PROJECTS, p["id"], {"shared_with": shared}, merge=True)
        store.rec_put(SHARES, f"{p['id']}__{target['uid']}", {"project": p["id"], "uid": target["uid"]})
        store.save_doc("notifications", target["uid"], f"rs_{p['id']}", {
            "kind": "research_shared", "title": "A research project was shared with you",
            "message": f"{(store.get_user(uid) or {}).get('name') or 'A student'} shared “{p['title']}” so you can follow it and leave comments.",
            "link": f"/research/{p['id']}", "read_at": None})
        history.add(p["id"], store.get_user(uid), "shared", f"Shared with {target.get('name') or target.get('email')}")
    return {"uid": target["uid"], "name": target.get("name"), "email": target.get("email")}


def unshare(uid: str, pid: str, other: str) -> None:
    p = owned(uid, pid)
    _store().rec_put(PROJECTS, p["id"], {"shared_with": [s for s in p.get("shared_with") or [] if s != other]}, merge=True)
    _store().rec_delete(SHARES, f"{p['id']}__{other}")
    if other in (p.get("shared_with") or []):
        o = _store().get_user(other) or {}
        history.add(p["id"], _store().get_user(uid), "shared", f"Stopped sharing with {o.get('name') or o.get('email') or 'someone'}")


def comments(uid: str, pid: str) -> list[dict]:
    get_for(uid, pid)
    rows = _store().rec_find(COMMENTS, {"project": pid}, limit=1000)
    return sorted(({k: c.get(k) for k in ("id", "author", "author_name", "text", "created_at")} for c in rows), key=lambda c: c["created_at"])


def add_comment(user: dict, pid: str, text: str) -> dict:
    p, role = get_for(user["uid"], pid)
    text = str(text or "").strip()[:3000]
    if len(text) < 2:
        raise ProjectError("Write a comment first.")
    store = _store()
    c = store.rec_put(COMMENTS, None, {"project": pid, "author": user["uid"], "author_name": user.get("name") or user.get("email"), "text": text})
    for other in [p["owner"]] + list(p.get("shared_with") or []):
        if other != user["uid"]:
            store.save_doc("notifications", other, f"rc_{c['id']}", {
                "kind": "research_comment", "title": f"New comment on “{p['title']}”", "message": text[:200],
                "link": f"/research/{pid}", "read_at": None})
    return {k: c.get(k) for k in ("id", "author", "author_name", "text", "created_at")}


# ---------------------------------------------------------------- datasets

def _frame(data: bytes, ext: str) -> pd.DataFrame:
    try:
        if ext == "csv":
            df = pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False, encoding="utf-8-sig")
        else:
            df = pd.read_excel(io.BytesIO(data), dtype=str).fillna("")
    except Exception:
        raise ProjectError("That file couldn’t be read as a table.")
    if df.empty or len(df.columns) == 0:
        raise ProjectError("That file has no rows.")
    if len(df) > MAX_ROWS:
        raise ProjectError(f"Research datasets can have up to {MAX_ROWS:,} rows.")
    return df


def _add_dataset(p: dict, name: str, source: dict, data: bytes, ext: str, keys=None) -> dict:
    from research import datasets
    if len(p.get("datasets") or []) >= MAX_DATASETS:
        raise ProjectError(f"A project can hold up to {MAX_DATASETS} datasets. Remove one first.")
    d = datasets.new_record(p, _clean(name, 120) or "Dataset", source, data, ext, keys=keys)
    datasets.append(p["id"], d)
    where = {"questionnaire": "from a questionnaire", "connection": "from a connected form", "cleaned": "cleaned in Omixa", "upload": "uploaded"}.get(source.get("kind"), "")
    history.add(p["id"], _store().get_user(p["owner"]), "dataset", f"Data added: {d['name']} ({d['rows']:,} rows, {where}{', simulated' if d['origin'] == 'simulated' else ''})", dataset=d["id"], version=1)
    return d


def add_upload(uid: str, pid: str, filename: str, data: bytes) -> dict:
    p = owned(uid, pid)
    ext = files.ext_of(filename)
    if ext not in ("csv", "xlsx", "xls"):
        raise ProjectError("Upload a CSV or Excel file.")
    return _add_dataset(p, filename.rsplit(".", 1)[0], {"kind": "upload"}, data, ext)


def add_from_questionnaire(user: dict, pid: str, qid: str) -> dict:
    """Omixa Forms -> Omixa Research: a snapshot of a questionnaire's responses, coded column names kept readable."""
    p = owned(user["uid"], pid)
    from research import intake
    got = intake.pull(user, {"kind": "questionnaire", "id": qid})
    return _add_dataset(p, f"{got['name']} responses", {"kind": "questionnaire", "id": qid}, got["data"], "csv", keys=got["keys"])


def add_from_connection(user: dict, pid: str, cid: str) -> dict:
    """Google Forms or KoboToolbox -> Omixa Research: the responses as they were sent, not the cleaned copy."""
    p = owned(user["uid"], pid)
    from research import intake
    got = intake.pull(user, {"kind": "connection", "id": cid})
    return _add_dataset(p, f"{got['name']} responses", {"kind": "connection", "id": cid, "provider": got["provider"]}, got["data"], "csv", keys=got["keys"])


def add_from_job(user: dict, pid: str, job_id: str) -> dict:
    """Omixa Data -> Omixa Research: keep a copy of a cleaned file (cleaning jobs are temporary)."""
    p = owned(user["uid"], pid)
    import db as metadata_db
    from protools import loader
    from utils.file_handler import is_valid_job_id, job_owner_hash
    from utils.session import owns
    if not is_valid_job_id(job_id or ""):
        raise ProjectError("Not found.", 404)
    owner = job_owner_hash(job_id) or (metadata_db.get_job(job_id) or {}).get("session_hash")
    if not owns(owner):          # same rule as every Data tool: only the browser session that cleaned it
        raise ProjectError("That cleaned file has expired or isn’t yours. Clean it again, then add it.", 404)
    try:
        data = loader.cleaned_bytes(job_id)
    except Exception:
        raise ProjectError("That cleaned file has expired. Clean it again, then add it.", 404)
    name = (metadata_db.get_job_filename(job_id) or "Cleaned data").rsplit(".", 1)[0]
    ext = (metadata_db.get_job_filename(job_id) or "x.csv").rsplit(".", 1)[-1].lower()
    ext = ext if ext in ("csv", "xlsx", "xls") else "csv"
    from research import datasets
    sent = datasets.waiting_for(p, job_id)       # it left from this project to be cleaned: it comes back as a new version
    if sent:
        return datasets.add_version(user, p, sent, {"kind": "cleaned", "job": job_id}, data, ext)
    return _add_dataset(p, f"{name} (cleaned)", {"kind": "cleaned", "job": job_id}, data, ext)


def remove_dataset(uid: str, pid: str, did: str) -> None:
    p = owned(uid, pid)
    gone = next((d for d in p.get("datasets") or [] if d["id"] == did), None)
    if not gone:
        raise ProjectError("Not found.", 404)
    from research import datasets
    for f, e in datasets.all_files(gone):
        files.delete(p["id"], f, e)
    _store().rec_update(PROJECTS, p["id"], lambda now: {"datasets": [d for d in (now or p).get("datasets") or [] if d["id"] != did]})
    from research import mapping
    mapping.forget(p["id"], did)
    history.add(p["id"], _store().get_user(uid), "dataset", f"Data removed: {gone['name']}", dataset=did)


def dataset_frame(uid: str, pid: str, did: str) -> tuple[pd.DataFrame, dict, str]:
    p, role = get_for(uid, pid)
    d = next((d for d in p.get("datasets") or [] if d["id"] == did), None)
    if not d:
        raise ProjectError("Not found.", 404)
    return _frame(files.get(p["id"], d["file"], d["ext"]), d["ext"]), d, role


def dataset_bytes_for_owner(uid: str, pid: str, did: str) -> tuple[bytes, dict]:
    p = owned(uid, pid)
    d = next((d for d in p.get("datasets") or [] if d["id"] == did), None)
    if not d:
        raise ProjectError("Not found.", 404)
    return files.get(p["id"], d["file"], d["ext"]), d
