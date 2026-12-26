"""Study design: the written-down definition of one research project, which every later step reads.

  research_specs/<pid>               the current version, plus plan approval and the steps the owner ticked
  research_spec_versions/<pid>__<n>  every saved version, so it's always possible to see what was planned when

Nothing here is required to save. What's missing comes back as questions, and what doesn't fit together comes back
as things to check. Both are advice: the researcher and their supervisor decide.
"""
from __future__ import annotations

import re
import time

from research import history, topic
from research.projects import ProjectError, get_for, owned

SPECS, VERSIONS = "research_specs", "research_spec_versions"
DESIGNS = {"": "Not decided yet", "survey": "Survey or questionnaire", "experiment": "Experiment or laboratory work",
           "secondary": "Existing records or datasets", "qualitative": "Interviews or focus groups",
           "mixed": "Survey plus interviews", "review": "Review of published studies"}
SOURCES = {"": "Not decided yet", "primary": "I’ll collect it myself", "secondary": "It already exists", "both": "Both"}
ETHICS = {"": "Not sure yet", "not_needed": "Not needed for this study", "needed": "Needed, not applied yet",
          "applied": "Applied, waiting", "approved": "Approved"}
KINDS = {"": "Not sure", "numbers": "Numbers", "groups": "Groups or categories", "scale": "Rating scale"}
LISTS = {"objectives": 300, "questions": 300, "hypotheses": 300}
TEXTS = {"population": 300, "location": 200, "sampling": 300, "scope": 1500, "methods": 600, "constraints": 1500,
         "aim": 500, "collection": 1000, "instruments": 1000, "criteria": 1000, "treatments": 1000, "searched": 1000, "area": 1500, "sample_basis": 1000}
# Which extra parts each kind of study usually needs. The others stay out of the way, and anything already typed is kept.
PARTS = {"": ("collection", "instruments"), "survey": ("collection", "instruments", "criteria"), "experiment": ("treatments", "instruments", "collection"), "secondary": ("collection", "criteria"),
         "qualitative": ("collection", "instruments", "criteria"), "mixed": ("collection", "instruments", "criteria"), "review": ("searched", "criteria")}
CHOICES = {"design": DESIGNS, "source": SOURCES, "ethics": ETHICS}
VARS = ("iv", "dv", "other")
NUMBERS = {"population_size": 1_000_000_000, "sample_size": 10_000_000}
QUANT = ("survey", "experiment", "secondary", "mixed")


def _store():
    from accounts.store import get_store
    return get_store()


def blank() -> dict:
    return {**{k: [] for k in LISTS}, **{k: "" for k in TEXTS}, **{k: "" for k in CHOICES}, **{k: [] for k in VARS},
            **{k: None for k in NUMBERS}}


def _text(v, n) -> str:
    return re.sub(r"[ \t]+", " ", str(v or "")).strip()[:n]


def clean(raw: dict) -> dict:
    """Only known fields, trimmed and typed. Raises ProjectError with a message the person can act on."""
    if not isinstance(raw, dict):
        raise ProjectError("Those details couldn’t be read. Reload the page and try again.")
    out = blank()
    for k, n in LISTS.items():
        v = raw.get(k) or []
        if not isinstance(v, list):
            raise ProjectError("Those details couldn’t be read. Reload the page and try again.")
        out[k] = [t for t in (_text(x, n) for x in v[:15]) if t]
    for k, n in TEXTS.items():
        out[k] = _text(raw.get(k), n)
    for k, allowed in CHOICES.items():
        v = str(raw.get(k) or "")
        if v not in allowed:
            raise ProjectError("Choose one of the options listed.")
        out[k] = v
    for k in VARS:
        v = raw.get(k) or []
        if not isinstance(v, list):
            raise ProjectError("Those details couldn’t be read. Reload the page and try again.")
        items = []
        for x in v[:20]:
            x = x if isinstance(x, dict) else {"name": x}
            name, kind = _text(x.get("name"), 120), str(x.get("kind") or "")
            if name:
                items.append({"name": name, "kind": kind if kind in KINDS else ""})
        out[k] = items
    for k, top in NUMBERS.items():
        v = raw.get(k)
        if v in (None, ""):
            continue
        try:
            n = int(str(v).replace(",", "").strip())
        except ValueError:
            raise ProjectError("Sample size and population size need to be whole numbers.")
        if not 1 <= n <= top:
            raise ProjectError("Sample size and population size need to be 1 or more.")
        out[k] = n
    return out


def record(pid: str) -> dict:
    """The stored record, or an empty one for projects made before study design existed."""
    r = _store().rec_get(SPECS, pid) or {}
    return {"version": r.get("version", 0), "spec": {**blank(), **(r.get("spec") or {})}, "steps": r.get("steps") or {},
            "approved": r.get("approved"), "updated_at": r.get("saved_at") or r.get("updated_at"), "glance": r.get("glance")}


def save(user: dict, pid: str, raw: dict, base_version) -> dict:
    p = owned(user["uid"], pid)
    new, old = clean(raw), record(pid)
    if base_version is not None and base_version != old["version"]:
        raise ProjectError("These details were changed in another tab or device. Reload to see the latest, then make your change.", 409)
    if old["version"] and new == old["spec"]:
        return old
    n = old["version"] + 1
    store = _store()
    store.rec_put(VERSIONS, f"{pid}__{n}", {"project": pid, "version": n, "title": p["title"], "spec": new, "by": user["uid"]})
    store.rec_put(SPECS, pid, {"project": pid, "owner": p["owner"], "version": n, "spec": new, "saved_at": time.time()}, merge=True)
    changed = [LABELS[k] for k in LABELS if new[k] != old["spec"][k]]
    history.add(pid, user, "details", ("Study design written" if n == 1 else "Study design changed")
                + (f": {', '.join(changed)}" if changed else ""), version=n,
                change=[history.diff(LABELS[k][:1].upper() + LABELS[k][1:], _say(k, old["spec"][k]), _say(k, new[k])) for k in LABELS if new[k] != old["spec"][k]] if n > 1 else [])
    for a, b in _reworded(old["spec"]["objectives"], new["objectives"]):
        _carry(pid, a, b)
    return record(pid)


def _say(k: str, v) -> str:
    if isinstance(v, list):
        return "; ".join(x["name"] + (f" ({KINDS[x['kind']].lower()})" if x.get("kind") else "") if isinstance(x, dict) else x for x in v)
    return CHOICES[k].get(v, v) if k in CHOICES and v else f"{v:,}" if isinstance(v, int) else v or ""


def _reworded(old: list[str], new: list[str]) -> list[tuple]:
    """Objectives that were edited in place, not swapped for different ones: same position, neither elsewhere, mostly the same words."""
    from difflib import SequenceMatcher
    if len(old) != len(new):
        return []
    return [(a, b) for a, b in zip(old, new) if a != b and a not in new and b not in old and SequenceMatcher(None, a.lower(), b.lower()).ratio() > .6]


def _carry(pid: str, a: str, b: str) -> None:
    """Results, sources and variables stay linked to an objective when only its wording changes."""
    from research import runs, sources
    store = _store()
    for coll, rows in ((runs.RUNS, runs.rows(pid)), (sources.SOURCES, sources.rows(pid))):
        for r in rows:
            if r.get("objective") == a:
                store.rec_put(coll, r["id"], {"objective": b}, merge=True)
    aims = (store.rec_get(SPECS, pid) or {}).get("aims") or []
    if any(x["objective"] == a for x in aims):
        touch(pid, {"aims": [{**x, "objective": b} if x["objective"] == a else x for x in aims]})


LABELS = {"aim": "aim", "collection": "how data is collected", "instruments": "instruments", "criteria": "who or what is included", "treatments": "groups and treatments", "searched": "where you searched", "objectives": "objectives", "questions": "research questions", "hypotheses": "hypotheses", "iv": "independent variables",
          "dv": "dependent variables", "other": "other variables", "population": "population", "population_size": "population size",
          "location": "location", "design": "study type", "source": "where data comes from", "sample_size": "sample size",
          "area": "description of the place", "sample_basis": "how the sample size was reached", "sampling": "sampling", "ethics": "ethics approval", "scope": "scope", "methods": "planned analysis", "constraints": "limits"}


# ---------------------------------------------------------------- reading the details

def yamane(population: int, error: float = 0.05) -> int:
    """Taro Yamane (1967): n = N / (1 + N e^2), rounded up."""
    import math
    return math.ceil(population / (1 + population * error * error) - 1e-9)


def gaps(s: dict) -> list[dict]:
    """Questions still open. 'must' ones have to be answered before the plan can be approved."""
    out = []

    def ask(field, question, why, must=True):
        out.append({"field": field, "question": question, "why": why, "must": must})
    quant = s["design"] in QUANT or not s["design"]
    if not s["objectives"]:
        ask("objectives", "What does this study set out to do?", "Each objective becomes something to measure and report.")
    if not s["design"]:
        ask("design", "How will you carry out the study?", "It decides how data is collected and which tests make sense.")
    if s["design"] != "review" and not s["population"]:
        ask("population", "Who or what are you studying?", "Your sample has to come from a clearly defined group.")
    if quant and s["design"] and not s["dv"]:
        ask("dv", "What are you measuring as the outcome?", "The dependent variable decides which test fits.")
    if s["design"] != "review" and not s["source"]:
        ask("source", "Will you collect the data, or does it already exist?", "The next steps are different for each.")
    if s["design"] != "review" and not s["sample_size"]:
        ask("sample_size", "How many will you include?", "Supervisors ask for this number and how you arrived at it.", must=False)
    if not s["questions"]:
        ask("questions", "What questions will the study answer?", "Usually one for each objective.", must=False)
    if quant and s["iv"] and s["dv"] and not s["hypotheses"]:
        ask("hypotheses", "What are you expecting to find or rule out?", "You have an influence and an outcome, so most departments expect a null hypothesis.", must=False)
    if s["design"] in ("survey", "qualitative", "mixed") and not s["ethics"]:
        ask("ethics", "Does your department need ethics approval for this?", "You’re collecting information from people. Ask before you start.", must=False)
    if s["design"] != "review" and not s["location"]:
        ask("location", "Where is the study taking place?", "It sets the scope of what you can conclude.", must=False)
    return out


_CAUSE = re.compile(r"\b(effects?|impacts?|influences?|causes?)\b", re.I)
_STATS = re.compile(r"\b(t-?tests?|anova|chi-?square|regression|correlation|pearson|spearman|mann|kruskal)\b", re.I)


def checks(s: dict, title: str = "") -> list[str]:
    """Parts of the details that don't sit well together."""
    out = []
    iv, dv = {v["name"].lower() for v in s["iv"]}, {v["name"].lower() for v in s["dv"]}
    for name in sorted(iv & dv):
        out.append(f"“{name}” is listed as both independent and dependent. A variable can only play one of those parts in the same comparison.")
    if s["population_size"] and s["sample_size"] and s["sample_size"] > s["population_size"]:
        out.append(f"The sample ({s['sample_size']:,}) is bigger than the population ({s['population_size']:,}).")
    if s["objectives"] and s["questions"] and len(s["objectives"]) != len(s["questions"]):
        out.append(f"You have {len(s['objectives'])} objective{'s' if len(s['objectives']) != 1 else ''} and {len(s['questions'])} "
                   f"research question{'s' if len(s['questions']) != 1 else ''}. Most departments expect them to match one to one.")
    if s["design"] in ("survey", "secondary", "mixed") and _CAUSE.search(" ".join([title] + s["objectives"])):
        out.append("Your wording talks about an effect or impact. A survey or existing records can show that two things go together, "
                   "not that one causes the other. Keep that in mind when you write your conclusion.")
    if s["design"] == "qualitative" and _STATS.search(s["methods"]):
        out.append("You planned a statistical test, but interviews and focus groups are usually analysed by themes. Check which one you mean.")
    if s["design"] in ("survey", "secondary", "mixed") and s["sample_size"] and s["sample_size"] < 30:
        out.append("A sample under 30 makes most tests weak. A real difference could easily be missed.")
    if s["source"] == "secondary" and s["design"] in ("survey", "experiment", "qualitative"):
        out.append(f"You chose “{DESIGNS[s['design']].lower()}” but said the data already exists. Check that both are right.")
    return out


def tests(s: dict) -> list[dict]:
    """The usual test for each influence and outcome pair, why, and what it assumes. Only tests Omixa can run."""
    if s["design"] not in QUANT:
        return []
    out = []
    for d in s["dv"][:4]:
        for i in s["iv"][:6]:
            a, b = i["kind"], d["kind"]
            if not a or not b:
                continue
            num = ("numbers", "scale")
            if a == "groups" and b == "groups":
                t = ("Chi-square test", "both are groups", "Each record is counted once, and most cells expect 5 or more.", "crosstab")
            elif a == "groups" and b in num:
                t = ("t-test for two groups, ANOVA for three or more", "you’re comparing a score between groups",
                     "Records are independent of each other, and scores are roughly normal in each group. If not, Omixa also reports the rank-based version.", "compare_groups")
            elif a in num and b in num:
                t = ("Correlation", "both are scores", "The link is roughly a straight line. If not, use the Spearman result Omixa reports beside it.", "correlation")
            else:
                t = ("t-test for two groups, ANOVA for three or more", "one is a score and the other is groups",
                     "This compares the score between the groups. To predict the group from the score, use logistic regression (two groups only).", "compare_groups")
            out.append({"iv": i["name"], "dv": d["name"], "test": t[0], "why": t[1], "assumes": t[2], "tool": t[3]})
    if any(d["kind"] == "scale" or i["kind"] == "scale" for d in s["dv"] for i in s["iv"]):
        for x in out:
            if x["tool"] != "crosstab" and "Single rating questions" not in x["assumes"]:
                x["assumes"] += " Single rating questions are better suited to the rank-based result."
    return out


def suggestions(s: dict, title: str) -> dict:
    """What the title seems to say, for fields the researcher hasn't filled in."""
    r = topic.read(title)
    out = {}
    for k in ("iv", "dv"):
        if r[k] and not s[k]:
            out[k] = [{"name": n, "kind": ""} for n in r[k]]
    for k in ("population", "location", "design"):
        if r[k] and not s[k]:
            out[k] = r[k]
    if s["population_size"] and not s["sample_size"]:
        out["sample_size"] = yamane(s["population_size"])
    return out


def versions(uid: str, pid: str) -> list[dict]:
    get_for(uid, pid)
    rows = _store().rec_find(VERSIONS, {"project": pid}, limit=500)
    return [{"version": r["version"], "at": r["created_at"], "title": r.get("title"), "spec": r["spec"]}
            for r in sorted(rows, key=lambda r: -r["version"])]


def delete_all(pid: str) -> None:
    store = _store()
    for r in store.rec_find(VERSIONS, {"project": pid}, limit=5000):
        store.rec_delete(VERSIONS, r["id"])
    store.rec_delete(SPECS, pid)


def touch(pid: str, patch: dict) -> None:
    _store().rec_put(SPECS, pid, {"project": pid, **patch, "touched_at": time.time()}, merge=True)
