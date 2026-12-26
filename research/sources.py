"""Sources saved in a research project.

  research_sources/<id>   project, the record (see scholar.blank), retrieved_at, checked, read, method, findings, notes, objective

checked   the index whose registered record these details came from, or None when the researcher typed them in
read      how far the researcher says they have read it. Omixa itself only ever holds the details and, sometimes, the abstract.
"""
from __future__ import annotations

import hashlib
import re
import time

from research import cite, history, scholar
from research.projects import ProjectError, get_for, owned

SOURCES = "research_sources"
MAX_SOURCES = 300
SAME_WORK = "looks the same"
READ = {"no": "Not read yet", "abstract": "Read the abstract", "full": "Read the full text"}
FIELDS = ("title", "authors", "year", "container", "volume", "issue", "pages", "publisher", "type", "doi", "pmid", "url", "free_url", "abstract", "retracted", "found_in")


def _store():
    from accounts.store import get_store
    return get_store()


def rows(pid: str) -> list[dict]:
    return sorted(_store().rec_find(SOURCES, {"project": pid}, limit=1000), key=lambda s: s["created_at"])


def public(s: dict) -> dict:
    out = {k: s.get(k) for k in ("id", "created_at", "retrieved_at", "checked", "read", "method", "findings", "notes", "objective", "theme", "licence") + FIELDS}
    out["key"] = s["id"].split("__")[-1]
    out["theme"] = out["theme"] or ""
    out["kind"] = scholar.KINDS.get(s.get("type"), "Other")
    return out


def view(uid: str, pid: str, style: str = "apa") -> dict:
    p, role = get_for(uid, pid)
    from research import spec
    found = rows(pid)
    objectives = spec.record(pid)["spec"]["objectives"]
    papers = [s for s in found if s.get("type") != "dataset"]
    return {"role": role, "sources": [public(s) for s in found], "references": cite.reference_list(found, style), "styles": list(cite.STYLES.items()),
            "read_options": list(READ.items()), "kinds": list(scholar.KINDS.items()), "objectives": objectives,
            "uncovered": [o for o in objectives if papers and not any(s.get("objective") == o for s in papers)],
            "wide": bool(scholar.Config.OPENALEX_KEY), "title": p["title"], "questions": spec.record(pid)["spec"]["questions"]}


def _key(rec: dict) -> str:
    """The same work always gets the same key, so saving twice (or a double tap) can't make two copies."""
    fam = rec["authors"][0]["family"] if rec["authors"] else ""
    basis = rec["doi"] or (f"pmid:{rec['pmid']}" if rec["pmid"] else re.sub(r"\W+", "", rec["title"].lower()) + f":{rec['year']}:{fam.lower()}")
    return hashlib.sha256(basis.encode()).hexdigest()[:16]


def _twin(have: list[dict], rec: dict):
    """The same work saved another way: typed by hand first, then found by search, or registered twice."""
    t = re.sub(r"\W+", "", rec["title"].lower())
    for s in have:
        if re.sub(r"\W+", "", s["title"].lower()) != t or (s.get("doi") and rec["doi"] and s["doi"] != rec["doi"]):
            continue
        if s.get("year") and rec["year"] and abs(s["year"] - rec["year"]) > 1:
            continue
        a, b = s["authors"], rec["authors"]
        if not a or not b or a[0]["family"].lower() == b[0]["family"].lower():
            return s
    return None


def _save(user: dict, p: dict, rec: dict, checked, anyway=False) -> dict:
    store, sid = _store(), f"{p['id']}__{_key(rec)}"
    if store.rec_get(SOURCES, sid):
        raise ProjectError("That one is already in your sources.", 409)
    have = rows(p["id"])
    if not anyway and len(re.sub(r"\W+", "", rec["title"])) > 12 and (twin := _twin(have, rec)):
        if checked and not twin.get("checked"):       # the researcher typed it in, and now the registered record is here: keep their notes, use its details
            s = store.rec_put(SOURCES, twin["id"], {**{k: rec.get(k) for k in FIELDS}, "licence": rec.get("licence") or "", "retrieved_at": time.time(), "checked": checked}, merge=True)
            history.add(p["id"], user, "source", f"Source details confirmed by {checked}: {rec['title'][:200]}", source=twin["id"])
            return public(s)
        raise ProjectError(f"This {SAME_WORK} as one you already saved: “{twin['title'][:120]}”.", 409)
    if len(have) >= MAX_SOURCES:
        raise ProjectError(f"A project can hold up to {MAX_SOURCES} sources. Remove some first.")
    s = store.rec_put(SOURCES, sid, {"project": p["id"], **{k: rec.get(k) for k in FIELDS}, "licence": rec.get("licence") or "", "retrieved_at": time.time(),
                                     "checked": checked, "read": "no", "method": "", "findings": "", "notes": "", "objective": "", "theme": ""})
    history.add(p["id"], user, "source", f"Source added: {rec['title'][:200]}" + (f" ({rec['year']})" if rec.get("year") else ""), source=sid)
    return public(s)


def add_found(user: dict, pid: str, ref: dict) -> dict:
    """Saves something from a search. The browser only says which one; the details are fetched again from the index, so
    nobody can save altered details as a checked record."""
    p = owned(user["uid"], pid)
    ref = ref if isinstance(ref, dict) else {}
    d, pmid = scholar.doi(ref.get("doi")), str(ref.get("pmid") or "")
    pmid = pmid if pmid.isdigit() and len(pmid) <= 9 else ""
    try:
        rec = scholar.by_doi(d) if d else None
    except scholar.ScholarError as exc:
        raise ProjectError(str(exc), 503)
    for x in scholar.extras(d, pmid):
        if d and x["doi"] != d:                 # a different work: the browser's DOI and PubMed number don't belong together
            continue
        if rec is None:
            rec = x
        else:
            rec = {**rec, **{k: x[k] for k in ("abstract", "pmid", "free_url") if x[k] and not rec.get(k)}, "retracted": rec["retracted"] or x["retracted"],
                   "found_in": rec["found_in"] + [i for i in x["found_in"] if i not in rec["found_in"]]}
    if rec is None:
        raise ProjectError("Omixa couldn’t confirm that one just now. Try again, or add it by hand.", 404 if d or pmid else 400)
    return _save(user, p, rec, scholar.NAMES[rec["found_in"][0]])


def _typed(raw: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    t = scholar.text
    rec = {**scholar.blank(), "title": t(raw.get("title"), 500), "container": t(raw.get("container"), 300), "volume": t(raw.get("volume"), 30), "issue": t(raw.get("issue"), 30),
           "pages": t(raw.get("pages"), 40), "publisher": t(raw.get("publisher"), 200)}
    if len(rec["title"]) < 3:
        raise ProjectError("Add the title.")
    rec["type"] = raw.get("type") if raw.get("type") in scholar.KINDS else "other"
    names = raw.get("authors")
    for line in (names.split("\n") if isinstance(names, str) else [])[:60]:
        line = t(line, 200)
        if not line:
            continue
        if "," in line:
            fam, giv = line.split(",", 1)
            rec["authors"].append({"family": fam.strip(), "given": giv.strip()})
        else:
            rec["authors"].append({"family": line, "given": "", "group": True})       # an organisation, or a single name
    if raw.get("year") not in (None, ""):
        rec["year"] = scholar._year(raw["year"])
        if not rec["year"]:
            raise ProjectError("The year should be four digits, like 2021.")
    if str(raw.get("url") or "").strip():
        rec["url"] = scholar.link(raw["url"])
        if not rec["url"]:
            raise ProjectError("The link should start with http:// or https://.")
    return rec


def add_typed(user: dict, pid: str, raw: dict, anyway=False) -> dict:
    return _save(user, owned(user["uid"], pid), _typed(raw), None, anyway)


def _mine(uid: str, pid: str, sid: str) -> dict:
    owned(uid, pid)
    s = _store().rec_get(SOURCES, sid[:60]) if sid else None
    if not s or s.get("project") != pid:
        raise ProjectError("Not found.", 404)
    return s


def _say(v) -> str:
    return "; ".join(", ".join(x for x in (a["family"], a.get("given")) if x) for a in v) if isinstance(v, list) else str(v or "")


def update(user: dict, pid: str, sid: str, raw: dict) -> dict:
    s, patch = _mine(user["uid"], pid, sid), {}
    if raw.get("typed") is not None:        # correcting the details: from here on they are the researcher's, not the index's
        new = _typed(raw["typed"])
        patch = {k: new[k] for k in ("title", "authors", "year", "container", "volume", "issue", "pages", "publisher", "type")}
        patch["url"] = new["url"] or (s["url"] if s.get("doi") else "")
        if any(patch[k] != s.get(k) for k in patch):
            patch["checked"] = None
            history.add(pid, user, "source", f"Source details edited: {new['title'][:200]}", source=sid,
                        change=[history.diff(k, _say(s.get(k)), _say(patch[k])) for k in patch if k != "checked" and _say(patch[k]) != _say(s.get(k))])
    if "read" in raw:
        if raw["read"] not in READ:
            raise ProjectError("Choose how much of it you’ve read.")
        patch["read"] = raw["read"]
    for k, n in (("method", 1500), ("findings", 3000), ("notes", 3000), ("objective", 300), ("theme", 60)):
        if k in raw:
            patch[k] = str(raw[k] or "").strip()[:n]
    if patch.get("read", s["read"]) != s["read"]:
        history.add(pid, user, "source", f"{READ[patch['read']]}: {s['title'][:200]}", source=sid)
    return public(_store().rec_put(SOURCES, s["id"], patch, merge=True))


def remove(user: dict, pid: str, sid: str) -> None:
    s = _mine(user["uid"], pid, sid)
    _store().rec_delete(SOURCES, s["id"])
    history.add(pid, user, "source", f"Source removed: {s['title'][:200]}", source=sid)


def delete_all(pid: str) -> None:
    for s in _store().rec_find(SOURCES, {"project": pid}, limit=5000):
        _store().rec_delete(SOURCES, s["id"])
