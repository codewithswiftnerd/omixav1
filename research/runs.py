"""Saved analyses.

  research_runs/<id>   project, dataset, version, sha, tool, args, result, in_report, engine, ran_at, by

The id comes from the dataset, its version, the tool and the choices, so running the same thing twice keeps one record.
What's stored is enough to run it again and get the same numbers: which file (by fingerprint), which choices, which
library versions. A result belongs to the version of the data it was made from; if the data moves on, it says so.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

import pandas as pd

from research import analysis, datasets, history
from research.projects import ProjectError, _store, dataset_frame, get_for, owned

RUNS = "research_runs"
MAX_RUNS = 200


def engine() -> dict:
    import platform

    import numpy
    import scipy
    return {"python": platform.python_version(), "pandas": pd.__version__, "numpy": numpy.__version__, "scipy": scipy.__version__}


def rows(pid: str) -> list[dict]:
    return sorted(_store().rec_find(RUNS, {"project": pid}, limit=1000), key=lambda r: r.get("ran_at") or 0)


def current(p: dict, r: dict) -> str:
    """'now' made from the data as it is, 'old' from an earlier version, 'gone' when that dataset was removed."""
    d = next((d for d in p.get("datasets") or [] if d["id"] == r["dataset"]), None)
    return "gone" if not d else "now" if datasets.versions(d)[-1]["n"] == r["version"] else "old"


def _neutral(p: dict, r: dict) -> dict:
    """Counts saved before rows were called “records”. Said properly when shown; what's stored stays as it was."""
    x = json.loads(r["result"])
    d = next((d for d in p.get("datasets") or [] if d["id"] == r["dataset"]), None)
    if r["tool"] == "frequencies" and d and not datasets.was(d, "questionnaire"):
        x["reading"] = re.sub(r" (\d+) left it blank\.$", r" \1 more had no value.", re.sub(r"^(\d+) people answered\.", lambda m: f"{m[1]} record{'' if m[1] == '1' else 's'}.", x["reading"]))
        if (x.get("chart") or {}).get("x") == "Number of people":
            x["chart"]["x"] = "Number of records"
    return x


def public(p: dict, r: dict) -> dict:
    return {**{k: r.get(k) for k in ("id", "tool", "args", "dataset", "dataset_name", "version", "ran_at", "by_name", "in_report", "engine", "objective")}, "result": _neutral(p, r), "state": current(p, r)}


def run(user: dict, pid: str, did: str, tool: str, args: dict) -> dict:
    df, d, role = dataset_frame(user["uid"], pid, did)
    args = analysis.tidy_args(tool, args)
    result = analysis.run(datasets.without_label(df), tool, args, people=datasets.was(d, "questionnaire"))
    v = datasets.versions(d)[-1]
    result["simulated"], result["version"] = datasets.is_simulated(d), v["n"]
    if result["simulated"]:
        result["warnings"] = ["This is simulated practice data. Use it to learn the test. Don’t report these numbers as findings."] + list(result.get("warnings") or [])
    basis = json.dumps([pid, did, v["n"], tool, args], sort_keys=True)
    rid = hashlib.sha256(basis.encode()).hexdigest()[:20]
    old = _store().rec_get(RUNS, rid)
    if not old and len(rows(pid)) >= MAX_RUNS:
        raise ProjectError(f"A project can hold up to {MAX_RUNS} saved results. Remove some first.")
    # stored as text: the database can't hold a table as a list of lists
    rec = _store().rec_put(RUNS, rid, {"project": pid, "dataset": did, "dataset_name": d["name"], "version": v["n"], "sha": v.get("sha"), "tool": tool, "args": args, "result": json.dumps(result),
                                       "engine": engine(), "ran_at": time.time(), "by": user["uid"], "by_name": user.get("name") or user.get("email"),
                                       "in_report": (old or {}).get("in_report", role == "owner") and not result["simulated"], "objective": (old or {}).get("objective", "")})
    history.add(pid, user, "analysis", f"{(result['test']['name'] + ': ') if (result.get('test') or {}).get('name') else ''}{result['title']}, on {d['name']}, version {v['n']}", dataset=did, tool=tool, version=v["n"])
    return public(get_for(user["uid"], pid)[0], rec)


def listing(uid: str, pid: str) -> list[dict]:
    p, _ = get_for(uid, pid)
    return [public(p, r) for r in reversed(rows(pid))]


def find(uid: str, pid: str, rid: str) -> tuple[dict, dict]:
    p, _ = get_for(uid, pid)
    r = _store().rec_get(RUNS, rid[:40]) if rid else None
    if not r or r.get("project") != pid:
        raise ProjectError("Not found.", 404)
    return p, r


def update(user: dict, pid: str, rid: str, raw: dict) -> dict:
    owned(user["uid"], pid)
    p, r = find(user["uid"], pid, rid)
    patch = {}
    if isinstance(raw.get("in_report"), bool):
        if raw["in_report"] and json.loads(r["result"]).get("simulated"):
            raise ProjectError("Results from simulated data can’t go in your write-up.")
        patch["in_report"] = raw["in_report"]
    if "objective" in raw:
        patch["objective"] = str(raw["objective"] or "")[:300]
    return public(p, _store().rec_put(RUNS, r["id"], patch, merge=True))


def remove(user: dict, pid: str, rid: str) -> None:
    owned(user["uid"], pid)
    _, r = find(user["uid"], pid, rid)
    _store().rec_delete(RUNS, r["id"])
    history.add(pid, user, "analysis", f"Saved result removed: {json.loads(r['result'])['title']}")


def for_report(p: dict, ran: list[dict] | None = None) -> list[dict]:
    """Only what the owner chose, only real data, only the data as it stands now."""
    out = [public(p, r) for r in (rows(p["id"]) if ran is None else ran) if r.get("in_report") and current(p, r) == "now"]
    real = {d["id"] for d in p.get("datasets") or [] if not datasets.is_simulated(d)}
    return [r for r in out if r["dataset"] in real and not r["result"].get("simulated")]


def delete_all(pid: str) -> None:
    for r in _store().rec_find(RUNS, {"project": pid}, limit=5000):
        _store().rec_delete(RUNS, r["id"])
