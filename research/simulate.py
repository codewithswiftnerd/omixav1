"""Makes practice data that follows a study's variables, so a student can try the analysis before the real data is in.

Every value is random. The same settings and seed give the same file, and both are kept with the dataset. The caller
adds a column saying SIMULATED to every row.

How: each variable gets a standard normal draw; variables the researcher linked share a correlation; each draw is then
turned into a number (a normal cut to the allowed range), a group (by share) or a point on a scale.
"""
from __future__ import annotations

import re
import secrets
import time

import numpy as np
import pandas as pd

METHOD = "Correlated normal draws turned into numbers, groups and scale points (Omixa simulator 1)"
MAX_ROWS, MAX_VARS, MAX_LINKS = 5000, 30, 8
STRENGTH = {"weak": 0.2, "moderate": 0.4, "strong": 0.6}
SCALES = {"agree": ["Strongly Disagree", "Disagree", "Neutral", "Agree", "Strongly Agree"], "often": ["Never", "Rarely", "Sometimes", "Often", "Always"],
          "satisfied": ["Very Dissatisfied", "Dissatisfied", "Neutral", "Satisfied", "Very Satisfied"]}
BELL = [0.1, 0.2, 0.3, 0.25, 0.15]


class SimulationError(Exception):
    pass


def defaults(spec: dict) -> dict:
    """A starting point from the study details. Ranges are only filled for things with a usual range."""
    known = [(r"\bc?gpa\b", dict(min=0, max=5, mean=3.2, sd=0.7, decimals=2)), (r"\bage\b", dict(min=16, max=35, mean=21, sd=3, decimals=0)),
             (r"\b(hours?|sleep|duration)\b", dict(min=0, max=12, mean=6, sd=1.5, decimals=1)), (r"\b(score|marks?|percent\w*)\b", dict(min=0, max=100, mean=55, sd=12, decimals=0))]
    groups = [(r"\b(gender|sex)\b", "Female, Male"), (r"\blevel\b", "100, 200, 300, 400"), (r"\bmarital\b", "Single, Married")]
    out = []
    for v in (spec["iv"] + spec["dv"] + spec["other"])[:MAX_VARS]:
        low, kind = re.sub(r"[_\W]+", " ", v["name"].lower()), v["kind"]
        g = next((o for rx, o in groups if re.search(rx, low)), None)
        kind = kind or ("groups" if g else "numbers")
        item = {"name": v["name"], "kind": kind}
        if kind == "numbers":
            item.update(next((d for rx, d in known if re.search(rx, low)), dict(min=0, max=100, mean=50, sd=15, decimals=0)))
        elif kind == "groups":
            item["options"] = g or "Group A, Group B"
        else:
            item["scale"] = "agree"
        out.append(item)
    return {"n": min(spec["sample_size"] or 100, MAX_ROWS), "variables": out, "scales": [[k, f"{v[0]} to {v[-1]}"] for k, v in SCALES.items()], "strengths": list(STRENGTH)}


def _num(v, name, what):
    try:
        x = float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        raise SimulationError(f"“{name}” needs a number for {what}.")
    if not np.isfinite(x) or abs(x) > 1e12:
        raise SimulationError(f"“{name}” needs a sensible number for {what}.")
    return x


def _variable(v: dict) -> dict:
    v = v if isinstance(v, dict) else {}
    name = re.sub(r"\s+", " ", str(v.get("name") or "")).strip()[:120]
    if not name:
        raise SimulationError("Every variable needs a name.")
    kind = v.get("kind")
    if kind == "numbers":
        lo, hi, mean, sd = (_num(v.get(k), name, w) for k, w in (("min", "the lowest value"), ("max", "the highest value"), ("mean", "the average"), ("sd", "the spread")))
        if lo >= hi:
            raise SimulationError(f"For “{name}”, the lowest value has to be below the highest.")
        if not lo <= mean <= hi:
            raise SimulationError(f"For “{name}”, the average has to be between the lowest and highest values.")
        if sd <= 0:
            raise SimulationError(f"For “{name}”, the spread has to be more than 0.")
        return {"name": name, "kind": kind, "min": lo, "max": hi, "mean": mean, "sd": sd, "decimals": max(0, min(4, int(_num(v.get("decimals") or 0, name, "decimal places"))))}
    if kind == "groups":
        labels, shares = [], []
        for part in re.split(r"[,\n]", str(v.get("options") or "")):
            label, _, share = part.partition("=")
            label = re.sub(r"\s+", " ", label).strip()[:80]
            if not label:
                continue
            labels.append(label)
            shares.append(_num(share.strip().rstrip("%"), name, f"the share of {label}") if share.strip() else None)
        if len(labels) < 2 or len(labels) > 20 or len({x.lower() for x in labels}) < len(labels):
            raise SimulationError(f"“{name}” needs 2 to 20 different groups, separated by commas.")
        if any(x is not None for x in shares) and any(x is None for x in shares):
            raise SimulationError(f"For “{name}”, give every group a share or none of them.")
        shares = [1.0] * len(labels) if shares[0] is None else shares
        if any(x <= 0 for x in shares):
            raise SimulationError(f"For “{name}”, every share has to be more than 0.")
        return {"name": name, "kind": kind, "labels": labels, "shares": [x / sum(shares) for x in shares]}
    if kind == "scale":
        if v.get("scale") not in SCALES:
            raise SimulationError(f"Choose the rating scale for “{name}”.")
        return {"name": name, "kind": kind, "scale": v["scale"], "labels": SCALES[v["scale"]], "shares": BELL}
    raise SimulationError(f"Say whether “{name}” is numbers, groups or a rating scale.")


def make(raw: dict) -> tuple[pd.DataFrame, dict]:
    from scipy import stats
    raw = raw if isinstance(raw, dict) else {}
    try:
        n = int(str(raw.get("n")).replace(",", ""))
    except ValueError:
        raise SimulationError("Say how many rows to make.")
    if not 10 <= n <= MAX_ROWS:
        raise SimulationError(f"Make between 10 and {MAX_ROWS:,} rows.")
    items = raw.get("variables") if isinstance(raw.get("variables"), list) else []
    if not 1 <= len(items) <= MAX_VARS:
        raise SimulationError(f"Add between 1 and {MAX_VARS} variables.")
    V = [_variable(v) for v in items]
    names = [v["name"] for v in V]
    if len({x.lower() for x in names} | {"respondent", "simulated_data", "simulated data"}) < len(names) + 3:
        raise SimulationError("Two variables have the same name, or one uses a name Omixa needs (respondent, simulated data).")
    if raw.get("seed") in (None, ""):
        seed = secrets.randbelow(900000) + 100000
    else:
        try:
            seed = int(raw["seed"])
        except (TypeError, ValueError):
            raise SimulationError("The seed should be a whole number.")
        if not 0 <= seed < 2 ** 32:
            raise SimulationError("The seed should be a whole number.")
    R, links = np.eye(len(V)), []
    for x in (raw.get("links") if isinstance(raw.get("links"), list) else [])[:MAX_LINKS]:
        x = x if isinstance(x, dict) else {}
        a, b, r = x.get("a"), x.get("b"), STRENGTH.get(x.get("strength"))
        if a not in names or b not in names or a == b or r is None:
            raise SimulationError("Each link needs two different variables and a strength.")
        r = -r if x.get("direction") == "down" else r
        i, j = names.index(a), names.index(b)
        R[i, j] = R[j, i] = r
        links.append({"a": a, "b": b, "strength": x["strength"], "direction": "down" if r < 0 else "up"})
    if np.linalg.eigvalsh(R).min() < 1e-6:
        raise SimulationError("Those links contradict each other. Remove one or make it weaker.")
    z = np.random.default_rng(seed).standard_normal((n, len(V))) @ np.linalg.cholesky(R).T
    u = np.clip(stats.norm.cdf(z), 1e-9, 1 - 1e-9)
    out = {"respondent": [f"S{i:0{len(str(n))}d}" for i in range(1, n + 1)]}
    for k, v in enumerate(V):
        if v["kind"] == "numbers":
            a, b = (v["min"] - v["mean"]) / v["sd"], (v["max"] - v["mean"]) / v["sd"]
            x = np.clip(np.round(stats.truncnorm.ppf(u[:, k], a, b, loc=v["mean"], scale=v["sd"]), v["decimals"]), v["min"], v["max"])
            out[v["name"]] = [f"{i:.{v['decimals']}f}" for i in x]
        else:
            at = np.minimum(np.searchsorted(np.cumsum(v["shares"]), u[:, k]), len(v["labels"]) - 1)
            out[v["name"]] = [v["labels"][i] for i in at]
    text = [f"{v['name']}: " + (f"{v['min']:g} to {v['max']:g}, average about {v['mean']:g}" if v["kind"] == "numbers" else
                                ", ".join(f"{a} {round(100 * s)}%" for a, s in zip(v["labels"], v["shares"]))) for v in V]
    text += [f"{x['a']} and {x['b']}: {x['strength']} link, {'one goes down as the other goes up' if x['direction'] == 'down' else 'both go up together'}" for x in links]
    return pd.DataFrame(out), {"method": METHOD, "seed": seed, "n": n, "variables": V, "links": links, "numpy": np.__version__, "made_at": time.time(), "summary": text}
