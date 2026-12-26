"""Suggests an analysis from the data itself, and says why.

Looks at how each chosen column is really recorded, how many groups and answers there are, what is missing, and the
study's design. Names are never used to decide. A suggestion is a starting point: the assumptions still have to be
checked, and the result says which of them hold (research/analysis.py).
"""
from __future__ import annotations

from research import analysis, datasets, files, mapping, spec
from research.projects import ProjectError, _frame, get_for

PURPOSES = {"describe": "Describe one thing", "relate": "See if things are related or differ", "change": "See if the same people changed",
            "explain": "See what explains an outcome", "consistent": "Check that questions measure the same thing"}
ASSUMES = {
    "frequencies": [],
    "describe": [],
    "crosstab": ["Each person is counted once.", "Most cells expect 5 or more people."],
    "compare_groups": ["People are independent of each other.", "Scores are roughly normal in each group.", "The spread is similar across groups."],
    "correlation": ["The link is roughly a straight line.", "No few extreme values drive it."],
    "paired": ["Both scores come from the same people, on the same row.", "The differences are roughly normal."],
    "linear": ["The links are roughly straight lines.", "The spread of what’s left over is even.", "The explanations don’t repeat each other."],
    "logistic": ["The outcome has two answers.", "Enough people gave each answer.", "The explanations don’t repeat each other."],
    "reliability": ["The questions share the same scale.", "They run in the same direction, or were reversed first."],
}
NEUTRAL = {"Each person is counted once.": "Each record is counted once.", "Most cells expect 5 or more people.": "Most cells expect 5 or more records.", "People are independent of each other.": "Records are independent of each other.",
           "Both scores come from the same people, on the same row.": "Both scores come from the same record, on the same row.", "Enough people gave each answer.": "Enough records have each answer."}
NAMES = {"describe": "Mean, median and spread", "frequencies": "Frequencies and percentages", "crosstab": "Chi-square test", "correlation": "Correlation", "paired": "Paired t-test",
         "linear": "Linear regression", "logistic": "Logistic regression", "reliability": "Cronbach’s alpha"}


def _shape(v) -> str:
    """number, order (a rating scale), groups, or other. Few whole numbers can be a score or a code: the study design decides."""
    if v.kind == "numeric" or (v.kind == "categorical" and v.stats):
        return "number"
    return {"likert": "order", "categorical": "groups"}.get(v.kind, "other")


def suggest(uid: str, pid: str, did: str, raw: dict) -> dict:
    from protools import describe as D
    p, _ = get_for(uid, pid)
    d = datasets._find(p, did)
    purpose = str(raw.get("purpose") or "relate")
    if purpose not in PURPOSES:
        raise ProjectError("Choose what you want to find out.")
    picked = [str(x) for x in raw.get("others") or []][:40] if isinstance(raw.get("others") or [], list) else []
    main = str(raw.get("main") or "")
    names = list(dict.fromkeys([x for x in [main] + picked if x]))
    df = datasets.without_label(_frame(files.get(p["id"], d["file"], d["ext"]), d["ext"]))
    df = df.set_axis([str(c) for c in df.columns], axis=1)
    missing = [x for x in names if x not in df.columns]
    if missing:
        raise ProjectError(f"“{missing[0][:80]}” isn’t in this data any more. Choose again.")
    if not names:
        return _ask("Choose at least one column.")
    s = spec.record(pid)["spec"]
    said, kinds = mapping.chosen(pid, did), {datasets._norm(x["name"]): x["kind"] for x in mapping.planned(s)}
    declared = {c: kinds.get(k) for k, c in said.items() if c and kinds.get(k)}           # only what the owner confirmed
    V = {n: D.describe_column(n, df[n]) for n in names}
    shape = {n: {"groups": "groups", "numbers": "number", "scale": "order"}.get(declared.get(n)) or _shape(V[n]) for n in names}
    for n in names:
        if V[n].kind == "identifier" or (shape[n] == "other"):
            return _ask(f"“{n[:80]}” is free text or an ID, so there’s no test for it. Choose another column, or group the answers first.")
        if n not in declared and shape[n] in ("number", "order") and V[n].distinct <= 2:
            shape[n] = "groups"                       # 1 and 2 are far more often codes than scores
        as_numbers = analysis._numeric(df[n]).notna().sum()
        if shape[n] == "number" and as_numbers < .9 * V[n].valid:
            return _ask(f"“{n[:80]}” should be numbers, but many answers aren’t. Clean it first, or change how it’s recorded in Study design.")
        if shape[n] == "order" and purpose in ("relate", "change") and as_numbers < .9 * V[n].valid:
            shape[n] = "groups"                       # “Agree”, “Disagree”: words, so count them
    people = datasets.was(d, "questionnaire")
    who = "people" if people else "records"
    score = lambda n: shape[n] in ("number", "order")                                     # noqa: E731
    levels = {n: V[n].distinct for n in names}
    others = [x for x in names if x != main]
    out = None

    def go(tool, args, why, name=None, instead=None):
        return {"tool": tool, "args": args, "name": name or NAMES[tool], "why": why, "instead": instead}

    if purpose == "describe":
        if declared.get(names[0]) == "numbers" or (names[0] not in declared and V[names[0]].kind == "numeric"):
            out = go("describe", {"col": names[0]}, "This column holds numbers, so this gives the average and the spread.")
        else:
            out = go("frequencies", {"col": names[0]}, "You chose one column, so this counts each answer.")
    elif purpose == "consistent":
        if len(names) < 2:
            return _ask("Choose two or more questions that are meant to measure the same thing.")
        out = go("reliability", {"items": names}, f"You chose {len(names)} questions meant to measure one thing. Alpha says how well they agree.")
    elif purpose == "change":
        if len(names) != 2:
            return _ask("Choose two columns: the score before, and the score after.")
        if not all(score(n) for n in names):
            return _ask("Both columns need to be numbers for a before and after comparison.")
        out = go("paired", {"before": names[0], "after": names[1]}, "The same people were measured twice, so each person is compared with themselves." if people else "The same records were measured twice, so each one is compared with itself.")
    elif len(others) < 1:
        return _ask("Choose what to compare it with.")
    elif len(others) > 1 or purpose == "explain":
        if shape[main] == "groups" and levels[main] == 2:
            out = go("logistic", {"outcome": main, "predictors": others}, f"“{main[:80]}” has two answers, and you chose {len(others)} thing{'s' if len(others) != 1 else ''} that might explain it.")
        elif score(main):
            out = go("linear", {"outcome": main, "predictors": others}, f"“{main[:80]}” is a score, and you chose {len(others)} thing{'s' if len(others) != 1 else ''} that might explain it.")
        else:
            return _ask(f"“{main[:80]}” has {levels[main]} groups. Omixa can’t explain an outcome with more than two groups. Compare it with one thing at a time instead.")
    else:
        b = others[0]
        if score(main) and score(b):
            order = [n for n in (main, b) if shape[n] == "order"]
            out = go("correlation", {"x": b, "y": main}, "Both are scores, so this asks whether they rise and fall together."
                     + (" At least one is a rating scale, so the Spearman result usually fits better." if order else ""))
        elif shape[main] == "groups" and shape[b] == "groups":
            out = go("crosstab", {"row": b, "col": main}, "Both are groups, so this compares how the answers are spread.")
        else:
            value, group = (main, b) if score(main) else (b, main)
            k = levels[group]
            if k < 2:
                return _ask(f"“{group[:80]}” only has one answer, so there’s nothing to compare.")
            if k > 12:
                return _ask(f"“{group[:80]}” has {k} different answers. Combine them into fewer groups first.")
            out = go("compare_groups", {"value": value, "group": group}, f"“{value[:80]}” is a score and “{group[:80]}” has {k} groups.",
                     name="t-test" if k == 2 else "One-way ANOVA",
                     instead="If you want to predict the group from the score, choose “See what explains an outcome”." if not score(main) and k == 2 else None)
    keep = df[names].apply(lambda c: c.astype(str).str.strip().replace("", None)).notna().all(axis=1)
    n, care = int(keep.sum()), []
    if n < 5:
        return _ask(f"Only {n} {('person' if people else 'record') if n == 1 else who} {'answered' if people else 'has' if n == 1 else 'have'} all of these. That’s too few to test.")
    if len(df) - n:
        care.append(f"{len(df) - n:,} of {len(df):,} rows are blank in at least one of these and will be left out.")
    if n < 30 and out["tool"] not in ("frequencies", "describe"):
        care.append(f"Only {n} {who} have complete answers, so a real difference could be missed.")
    if out["tool"] == "compare_groups":
        sizes = df.loc[keep, out["args"]["group"]].astype(str).str.strip().value_counts()
        small = [str(k) for k, c in sizes.items() if c < 5]
        if small:
            care.append(f"Fewer than 5 {who} in: {', '.join(x[:40] for x in small[:4])}.")
    if out["tool"] in ("linear", "logistic") and n < 10 * len(others):
        care.append(f"{len(others)} explanations is a lot for {n} {who}. Aim for at least 10 {who} for each.")
    if s["design"] in ("survey", "secondary", "mixed") and out["tool"] not in ("frequencies", "describe", "reliability"):
        care.append(f"Your study observes {'people' if people else 'things as they are'}, so this can show things go together, not that one causes the other.")
    if not s["design"] and out["tool"] not in ("frequencies", "describe", "reliability"):
        care.append("You haven’t said what type of study this is. Paired and repeated designs need a different test.")
    guessed = [n for n in names if n not in declared]
    if guessed and any(V[n].kind in ("categorical", "likert") and V[n].stats or V[n].kind == "likert" for n in guessed):
        care.append("Omixa worked out how these are recorded from the answers. If numbers stand for groups (1 = Male), say so in Study design.")
    if datasets.is_simulated(d):
        care.append("This is simulated practice data. Don’t report the result.")
    try:
        analysis.run(df, out["tool"], analysis.tidy_args(out["tool"], out["args"]), people)         # never suggest something that can't run
    except analysis.AnalysisError as exc:
        return _ask(str(exc))
    return {"ready": True, **out, "assumes": [t if people else NEUTRAL.get(t, t) for t in ASSUMES[out["tool"]]], "care": care, "n": n, "free": out["tool"] in analysis.FREE_TOOLS,
            "columns": [{"name": x, "as": {"number": "numbers", "order": "a rating scale", "groups": f"{levels[x]} groups"}[shape[x]]} for x in names]}


def _ask(text: str) -> dict:
    return {"ready": False, "need": text}
