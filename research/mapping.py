"""Which column is which variable, and whether each objective has the data it needs.

Omixa suggests, the researcher decides. A name that looks alike is only ever a suggestion, and says so, until the owner
confirms it. Kept in research_specs/<pid>:

  maps    {dataset id: [{var, column}]}      column "" means "it isn't in this data"
  aims    [{objective, vars: [names]}]       which variables answer which objective, once the owner has said so
"""
from __future__ import annotations

import re

from research import datasets, files, history, spec
from research.projects import ProjectError, _frame, get_for, owned

ROLE = {"iv": "Influence", "dv": "Outcome", "other": "Other"}
WANT = {"numbers": "numbers", "groups": "groups", "scale": "a rating scale"}
FITS = {"numbers": ("numeric",), "groups": ("categorical", "likert"), "scale": ("likert", "numeric", "categorical")}


def _raw(pid: str) -> dict:
    from research.projects import _store
    return _store().rec_get(spec.SPECS, pid) or {}


def planned(s: dict) -> list[dict]:
    seen, out = set(), []
    for role in spec.VARS:
        for v in s[role]:
            k = datasets._norm(v["name"])
            if k and k not in seen:
                seen.add(k)
                out.append({"name": v["name"], "kind": v["kind"], "role": role})
    return out


def chosen(pid: str, did: str) -> dict:
    """{variable, normalised: column} for what the owner confirmed in this dataset."""
    return {datasets._norm(x["var"]): x["column"] for x in (_raw(pid).get("maps") or {}).get(did) or []}


def column_for(name: str, columns: list[str], confirmed: dict):
    """(column or None, 'confirmed' | 'absent' | 'gone' | 'suggested' | 'none')"""
    k = datasets._norm(name)
    if k in confirmed:
        c = confirmed[k]
        return (None, "absent") if not c else (c, "confirmed") if c in columns else (None, "gone")
    c = datasets.match(name, columns)
    return c, "suggested" if c else "none"


def fits(kind: str, v) -> bool:
    """Is this column recorded the way the study says? A short run of numbers (0 to 8 hours) is still numbers."""
    return not kind or v.kind in FITS[kind] or (kind == "numbers" and bool(v.stats and v.kind == "categorical"))


def _words(t: str) -> set:
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in datasets._norm(t).split()}


def mentioned(objective: str, names: list[str]) -> list[str]:
    """Variables an objective names in so many words. Part of a name isn't enough."""
    have = _words(objective)
    return [n for n in names if _words(n) and _words(n) <= have]


def aims(s: dict, saved: list, names: list[str]) -> list[dict]:
    said = {x["objective"]: x["vars"] for x in saved or []}
    return [{"objective": o, "vars": [v for v in said[o] if v in names], "confirmed": True} if o in said else {"objective": o, "vars": mentioned(o, names), "confirmed": False}
            for o in s["objectives"]]


def view(uid: str, pid: str, did: str) -> dict:
    from protools import describe as D
    p, role = get_for(uid, pid)
    d = datasets._find(p, did)
    df = datasets.without_label(_frame(files.get(p["id"], d["file"], d["ext"]), d["ext"]))
    cols = [str(c) for c in df.columns]
    df = df.set_axis(cols, axis=1)
    if len(set(cols)) < len(cols):
        raise ProjectError("Two columns have the same name. Rename one, then try again.")
    raw, s = _raw(pid), spec.record(pid)["spec"]
    V, said, plan_vars, n = {v.name: v for v in D.describe(df)}, chosen(pid, did), planned(s), len(df)
    out = []
    for x in plan_vars:
        c, state = column_for(x["name"], cols, said)
        row = {**x, "role_label": ROLE[x["role"]], "column": c or "", "state": state, "exact": bool(c) and (state == "confirmed" or datasets._norm(c) == datasets._norm(x["name"])), "answered": None, "problem": None}
        if c:
            v = V[c]
            row["answered"] = v.valid
            if not v.valid:
                row["problem"] = "That column is empty."
            elif not fits(x["kind"], v):
                row["problem"] = f"Your study design say {WANT[x['kind']]}, but this column doesn’t look like that."
            elif n and v.valid < n * .8:
                row["problem"] = f"Blank for {n - v.valid:,} of {n:,} rows."
        elif state == "gone":
            row["problem"] = f"“{said[datasets._norm(x['name'])]}” isn’t in this version of the data. Choose the column again."
        out.append(row)
    return {"role": role, "dataset": {"id": did, "name": d["name"], "version": datasets.versions(d)[-1]["n"], "rows": n, "simulated": datasets.is_simulated(d)},
            "columns": [{"name": c, "kind": V[c].kind, "answered": V[c].valid} for c in cols], "variables": out,
            "objectives": [{**a, "fill": fill(a, out)} for a in coverage(s, aims(s, raw.get("aims"), [x["name"] for x in plan_vars]), {x["name"]: x for x in out})],
            "to_confirm": sum(1 for x in out if x["state"] in ("suggested", "none", "gone")), "has_variables": bool(plan_vars), "has_objectives": bool(s["objectives"])}


def fill(aim: dict, rows: list[dict]) -> list[str]:
    """The variables a guided analysis starts with. An objective rarely spells a long name out in full, so a part it leaves open
    (the outcome, or the influences) comes from the study design, but only where the column has exactly that name."""
    out = list(aim["vars"])
    if aim["confirmed"]:
        return out                                       # the owner has said which variables answer it
    have, roles = _words(aim["objective"]), {x["role"] for x in rows if x["name"] in out}
    for role in ("dv", "iv"):
        some = [x["name"] for x in rows if x["role"] == role and x["exact"]] if role not in roles else []
        own = {n: _words(n) - {w for m in some if m != n for w in _words(m)} for n in some}         # words only this one has
        some = [n for n in some if {w for w in own[n] & have if len(w) > 3}] or some
        out += some[:1] if role == "dv" else some
    return out


def coverage(s: dict, links: list[dict], by_name: dict) -> list[dict]:
    """For each objective: can this data answer it, and if not, what's missing."""
    out = []
    for a in links:
        need, soft = [], []
        for name in a["vars"]:
            x = by_name.get(name)
            if not x:
                continue
            if not x["column"]:
                need.append(f"“{name}” isn’t in this data.")
            elif x["answered"] == 0:
                need.append(f"“{name}” is empty.")
            else:
                if x["problem"]:
                    soft.append(f"“{name}”: {x['problem'][:1].lower()}{x['problem'][1:]}")
                if x["state"] == "suggested":
                    soft.append(f"Confirm which column is “{name}”.")
                if not x["kind"]:
                    soft.append(f"Say how “{name}” is recorded in Study design, so Omixa can suggest a test.")
        if not a["vars"]:
            state, need = "unlinked", ["Say which variables answer this objective."]
        else:
            state = "missing" if need else "check" if soft else "ready"
        out.append({**a, "state": state, "notes": need + soft})
    return out


def save(user: dict, pid: str, did: str, raw: dict) -> dict:
    p = owned(user["uid"], pid)
    d = datasets._find(p, did)
    s = spec.record(pid)["spec"]
    names = {datasets._norm(x["name"]): x["name"] for x in planned(s)}
    patch = {}
    if "variables" in raw:
        rows = raw["variables"]
        if not isinstance(rows, list):
            raise ProjectError("Those choices couldn’t be read. Reload the page and try again.")
        cols = set(d.get("columns") or [])
        keep = {datasets._norm(x["var"]): x for x in (_raw(pid).get("maps") or {}).get(did) or [] if datasets._norm(x["var"]) in names}
        used = {}
        for x in rows[:80]:
            k, c = datasets._norm((x or {}).get("var")) if isinstance(x, dict) else "", str((x or {}).get("column") or "") if isinstance(x, dict) else ""
            if k not in names:
                raise ProjectError("One of those variables isn’t in your study design any more. Reload the page.", 409)
            if c and c not in cols:
                raise ProjectError(f"“{c[:80]}” isn’t a column in this data. Reload the page.", 409)
            if c and used.setdefault(c, k) != k:
                raise ProjectError(f"“{c[:80]}” is chosen for both “{names[used[c]]}” and “{names[k]}”. A column can only be one variable.")
            keep[k] = {"var": names[k], "column": c}
        patch["maps"] = {**(_raw(pid).get("maps") or {}), did: list(keep.values())}
    if "aims" in raw:
        rows = raw["aims"]
        if not isinstance(rows, list) or not all(isinstance(x, dict) and isinstance(x.get("vars"), list) for x in rows):
            raise ProjectError("Those choices couldn’t be read. Reload the page and try again.")
        said = {x["objective"]: x for x in _raw(pid).get("aims") or [] if x["objective"] in s["objectives"]}
        for x in rows[:15]:
            if x.get("objective") in s["objectives"]:
                said[x["objective"]] = {"objective": x["objective"], "vars": [names[k] for k in dict.fromkeys(datasets._norm(v) for v in x["vars"]) if k in names]}
        patch["aims"] = list(said.values())
    if patch:
        spec.touch(pid, patch)
        history.add(pid, user, "details", f"Variables matched to columns in {d['name']}" if "maps" in patch else "Objectives linked to variables", dataset=did)
    return view(user["uid"], pid, did)


def forget(pid: str, did: str) -> None:
    maps = _raw(pid).get("maps") or {}
    if did in maps:
        spec.touch(pid, {"maps": {k: v for k, v in maps.items() if k != did}})
