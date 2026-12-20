"""Question types, and the two validators everything else relies on:

* clean_definition(): whatever the editor sends is reduced to a known, size-limited shape (unknown keys dropped,
  lengths capped, ids and codes kept stable), so nothing odd is ever stored or shown to respondents.
* clean_answers(): a respondent's submission is checked against the questions, question by question, and only
  valid values for real questions are kept.

Answers are stored by option id, not label, so renaming an option later does not break earlier responses.
Each option also gets a numeric code that never changes once given (used for SPSS-style exports).
"""
from __future__ import annotations

import re
import secrets
from datetime import date, datetime

TYPES = {
    "short_text": "Short answer",
    "long_text": "Paragraph",
    "single_choice": "Multiple choice",
    "multi_choice": "Checkboxes",
    "dropdown": "Dropdown",
    "yes_no": "Yes or no",
    "linear_scale": "Linear scale",
    "rating": "Star rating",
    "likert": "Likert grid",
    "number": "Number",
    "email": "Email",
    "phone": "Phone number",
    "date": "Date",
    "time": "Time",
    "ranking": "Ranking",
    "statement": "Text block",
    "page_break": "New page",
}
CHOICE_TYPES = {"single_choice", "multi_choice", "dropdown", "ranking"}
NO_ANSWER = {"statement", "page_break"}
ACCENTS = ("violet", "indigo", "glow", "ink")

MAX_QUESTIONS = 150
MAX_OPTIONS = 60
MAX_ROWS = 30
TITLE_LEN, HELP_LEN, OPTION_LEN = 300, 1000, 200
TEXT_ANSWER = {"short_text": 500, "long_text": 5000, "email": 254, "phone": 30}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9 ()\-]{6,25}$")
VAR_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")
SPSS_RESERVED = {"ALL", "AND", "BY", "EQ", "GE", "GT", "LE", "LT", "NE", "NOT", "OR", "TO", "WITH"}
ID_RE = re.compile(r"^[a-z0-9_]{3,24}$")


# Show-if rules: which comparisons make sense for each kind of earlier question.
OPS_FOR = {
    "single_choice": ("is", "is_not", "answered", "not_answered"),
    "dropdown": ("is", "is_not", "answered", "not_answered"),
    "multi_choice": ("includes", "excludes", "answered", "not_answered"),
    "yes_no": ("is", "is_not", "answered", "not_answered"),
    "linear_scale": ("eq", "ne", "gt", "gte", "lt", "lte", "answered", "not_answered"),
    "rating": ("eq", "ne", "gt", "gte", "lt", "lte", "answered", "not_answered"),
    "number": ("eq", "ne", "gt", "gte", "lt", "lte", "answered", "not_answered"),
}
DEFAULT_OPS = ("answered", "not_answered")
MAX_RULES = 10
OTHER = "__other"


class DefinitionError(ValueError):
    pass


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(4)}"


def _s(value, limit: int) -> str:
    if value is None:
        return ""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value)).strip()[:limit]


def _int(value, default, lo, hi):
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _id(value, prefix):
    v = str(value or "")
    return v if ID_RE.match(v) else new_id(prefix)


def _options(raw, prefix="o", limit=MAX_OPTIONS):
    out, seen_ids, used_codes = [], set(), set()
    items = raw if isinstance(raw, list) else []
    for item in items[:limit]:
        if not isinstance(item, dict):
            item = {"label": item}
        label = _s(item.get("label"), OPTION_LEN)
        if not label:
            continue
        oid = _id(item.get("id"), prefix)
        while oid in seen_ids:
            oid = new_id(prefix)
        seen_ids.add(oid)
        code = item.get("code")
        code = code if isinstance(code, int) and 0 <= code < 10000 and code not in used_codes else None
        if code is not None:
            used_codes.add(code)
        out.append({"id": oid, "label": label, "code": code})
    nxt = 1
    for o in out:                       # give new options the next free code; existing ones keep theirs
        if o["code"] is None:
            while nxt in used_codes:
                nxt += 1
            o["code"] = nxt
            used_codes.add(nxt)
    return out


def default_question(qtype: str) -> dict:
    q = {"type": qtype, "title": "", "help": "", "required": False}
    if qtype in CHOICE_TYPES:
        q["options"] = [{"label": "Option 1"}, {"label": "Option 2"}]
    if qtype == "likert":
        q["rows"] = [{"label": "Statement 1"}, {"label": "Statement 2"}]
        q["options"] = [{"label": l} for l in ("Strongly disagree", "Disagree", "Neutral", "Agree", "Strongly agree")]
    if qtype == "linear_scale":
        q.update(min=1, max=5, min_label="", max_label="")
    if qtype == "rating":
        q["max"] = 5
    return q


def clean_question(raw: dict, index: int, used_vars: set) -> dict:
    if not isinstance(raw, dict):
        raise DefinitionError("Each question must be an object.")
    qtype = raw.get("type")
    if qtype not in TYPES:
        raise DefinitionError(f"Unknown question type: {str(qtype)[:30]}")
    q = {"id": _id(raw.get("id"), "q"), "type": qtype, "title": _s(raw.get("title"), TITLE_LEN),
         "help": _s(raw.get("help"), HELP_LEN), "required": bool(raw.get("required")) and qtype not in NO_ANSWER}
    if qtype not in NO_ANSWER:                 # text blocks and page breaks have no column in exports
        var = str(raw.get("var") or "")
        if not VAR_RE.match(var) or var.lower() in used_vars or var.upper() in SPSS_RESERVED:
            n = index + 1
            var = f"Q{n}"
            while var.lower() in used_vars:
                n += 1
                var = f"Q{n}"
        used_vars.add(var.lower())
        q["var"] = var
    if qtype in CHOICE_TYPES or qtype == "likert":
        q["options"] = _options(raw.get("options"), "o")
    if qtype in ("single_choice", "multi_choice"):
        q["other"] = bool(raw.get("other"))
    if qtype == "multi_choice":
        q["min_select"] = _int(raw.get("min_select"), 0, 0, MAX_OPTIONS)
        q["max_select"] = _int(raw.get("max_select"), 0, 0, MAX_OPTIONS)      # 0 = no limit
    if qtype == "likert":
        q["rows"] = _options(raw.get("rows"), "r", MAX_ROWS)
    if qtype == "linear_scale":
        q["min"] = _int(raw.get("min"), 1, 0, 1)
        q["max"] = _int(raw.get("max"), 5, 2, 10)
        q["min_label"] = _s(raw.get("min_label"), 60)
        q["max_label"] = _s(raw.get("max_label"), 60)
    if qtype == "rating":
        q["max"] = _int(raw.get("max"), 5, 3, 10)
    if qtype == "number":
        for k in ("min", "max"):
            v = raw.get(k)
            q[k] = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e15 else None
        q["integer"] = bool(raw.get("integer"))
    if qtype in ("short_text", "long_text"):
        q["placeholder"] = _s(raw.get("placeholder"), 120)
    return q


def clean_show_if(raw, earlier: dict) -> dict | None:
    """Keeps only rules that point at an earlier answerable question, with an operator and value that fit it."""
    if not isinstance(raw, dict):
        return None
    rules = []
    for r in (raw.get("rules") or [])[:MAX_RULES]:
        if not isinstance(r, dict):
            continue
        q = earlier.get(r.get("q"))
        if not q:
            continue
        op = r.get("op")
        if op not in OPS_FOR.get(q["type"], DEFAULT_OPS):
            continue
        rule = {"q": q["id"], "op": op}
        if op in ("is", "is_not", "includes", "excludes"):
            ids = {o["id"] for o in q.get("options") or []}
            if q["type"] == "yes_no":
                ids = {"yes", "no"}
            if q.get("other"):
                ids.add(OTHER)
            if r.get("value") not in ids:
                continue
            rule["value"] = r["value"]
        elif op in ("eq", "ne", "gt", "gte", "lt", "lte"):
            v = r.get("value")
            if isinstance(v, str):
                try:
                    v = float(v)
                except ValueError:
                    continue
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > 1e15:
                continue
            rule["value"] = int(v) if float(v) == int(v) else float(v)
        rules.append(rule)
    if not rules:
        return None
    return {"match": "any" if raw.get("match") == "any" else "all", "rules": rules}


def clean_settings(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    close_at = raw.get("close_at")
    max_responses = raw.get("max_responses")
    return {
        "thank_you": _s(raw.get("thank_you"), 1000) or "Thank you. Your response has been recorded.",
        "close_at": float(close_at) if isinstance(close_at, (int, float)) and not isinstance(close_at, bool) and close_at > 0 else None,
        "max_responses": int(max_responses) if isinstance(max_responses, int) and not isinstance(max_responses, bool) and max_responses > 0 else None,
        "one_per_device": bool(raw.get("one_per_device")),
        "show_progress": raw.get("show_progress") is not False,
        "accent": raw.get("accent") if raw.get("accent") in ACCENTS else "violet",
        "hide_branding": bool(raw.get("hide_branding")),
    }


def clean_definition(raw: dict) -> dict:
    """{title, description, questions, settings} from the editor -> the stored shape. Raises DefinitionError."""
    if not isinstance(raw, dict):
        raise DefinitionError("Nothing to save.")
    questions = raw.get("questions") or []
    if not isinstance(questions, list):
        raise DefinitionError("Questions must be a list.")
    if len(questions) > MAX_QUESTIONS:
        raise DefinitionError(f"A questionnaire can have up to {MAX_QUESTIONS} questions.")
    used_vars, seen, out, earlier = set(), set(), [], {}
    answerable = 0
    for q in questions:
        cq = clean_question(q, answerable, used_vars)
        while cq["id"] in seen:
            cq["id"] = new_id("q")
        seen.add(cq["id"])
        cq["show_if"] = clean_show_if(q.get("show_if") if isinstance(q, dict) else None, earlier)
        if cq["type"] not in NO_ANSWER:
            earlier[cq["id"]] = cq
            answerable += 1
        out.append(cq)
    return {
        "title": _s(raw.get("title"), 200) or "Untitled questionnaire",
        "description": _s(raw.get("description"), 3000),
        "questions": out,
        "settings": clean_settings(raw.get("settings")),
    }


def publish_problems(defn: dict) -> list[str]:
    problems = []
    answerable = [q for q in defn.get("questions", []) if q["type"] not in NO_ANSWER]
    if not answerable:
        problems.append("Add at least one question people can answer.")
    for n, q in enumerate(defn.get("questions", []), 1):
        name = f"Question {n}"
        if not q["title"] and q["type"] not in NO_ANSWER:
            problems.append(f"{name} needs a question title.")
        if q["type"] in CHOICE_TYPES and len(q.get("options") or []) < 2:
            problems.append(f"{name} needs at least two options.")
        if q["type"] == "likert" and (len(q.get("rows") or []) < 1 or len(q.get("options") or []) < 2):
            problems.append(f"{name} needs at least one statement and two answer columns.")
        if q["type"] == "statement" and not (q["title"] or q["help"]):
            problems.append(f"{name} is an empty text block.")
    return problems


def public_view(defn: dict) -> dict:
    """What a respondent's browser receives: no codes, variable names or owner details."""
    qs = []
    for q in defn["questions"]:
        pq = {k: v for k, v in q.items() if k not in ("var",) and not (k == "show_if" and not v)}
        for key in ("options", "rows"):
            if key in pq:
                pq[key] = [{"id": o["id"], "label": o["label"]} for o in pq[key]]
        qs.append(pq)
    s = defn.get("settings") or {}
    return {"title": defn["title"], "description": defn.get("description", ""), "questions": qs,
            "settings": {"show_progress": s.get("show_progress", True), "accent": s.get("accent", "violet"),
                         "one_per_device": s.get("one_per_device", False)}}


# ------------------------------------------------------------------------------------------------ answers

def _blank(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _check(q: dict, v):
    """Returns the cleaned value, or raises ValueError with a message for the respondent."""
    t = q["type"]
    if t in TEXT_ANSWER:
        if not isinstance(v, str):
            raise ValueError("Please type an answer.")
        v = _s(v, TEXT_ANSWER[t] + 1)
        if len(v) > TEXT_ANSWER[t]:
            raise ValueError(f"Please keep this under {TEXT_ANSWER[t]} characters.")
        if t == "email" and not EMAIL_RE.match(v):
            raise ValueError("That doesn't look like an email address.")
        if t == "phone" and not PHONE_RE.match(v):
            raise ValueError("That doesn't look like a phone number.")
        return v
    ids = {o["id"] for o in q.get("options") or []}
    if t in ("single_choice", "dropdown"):
        if isinstance(v, dict) and q.get("other") and t == "single_choice":
            other = _s(v.get("other"), OPTION_LEN)
            if not other:
                raise ValueError("Please type your other answer.")
            return {"other": other}
        if not isinstance(v, str) or v not in ids:
            raise ValueError("Please choose one of the options.")
        return v
    if t == "multi_choice":
        if not isinstance(v, dict):
            v = {"selected": v}
        sel = v.get("selected") or []
        if not isinstance(sel, list) or any(not isinstance(x, str) or x not in ids for x in sel):
            raise ValueError("Please choose from the options.")
        sel = list(dict.fromkeys(sel))
        other = _s(v.get("other"), OPTION_LEN) if q.get("other") else ""
        count = len(sel) + (1 if other else 0)
        if q.get("min_select") and count and count < q["min_select"]:
            raise ValueError(f"Please choose at least {q['min_select']}.")
        if q.get("max_select") and count > q["max_select"]:
            raise ValueError(f"Please choose no more than {q['max_select']}.")
        out = {"selected": sel}
        if other:
            out["other"] = other
        return out if count else None
    if t == "ranking":
        if not isinstance(v, list) or sorted(v) != sorted(ids) or len(set(v)) != len(v):
            raise ValueError("Please put every option in order.")
        return v
    if t == "yes_no":
        if v not in ("yes", "no"):
            raise ValueError("Please choose yes or no.")
        return v
    if t in ("linear_scale", "rating"):
        lo = q.get("min", 1) if t == "linear_scale" else 1
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= q["max"]:
            raise ValueError("Please pick a point on the scale.")
        return v
    if t == "likert":
        rows = {r["id"] for r in q.get("rows") or []}
        if not isinstance(v, dict) or any(k not in rows or val not in ids for k, val in v.items()):
            raise ValueError("Please choose an answer for each statement.")
        if q["required"] and set(v) != rows:
            raise ValueError("Please answer every statement.")
        return v or None
    if t == "number":
        if isinstance(v, str):
            try:
                v = float(v.replace(",", "")) if v.strip() else None
            except ValueError:
                raise ValueError("Please enter a number.")
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > 1e15:
            raise ValueError("Please enter a number.")
        if q.get("integer") and float(v) != int(v):
            raise ValueError("Please enter a whole number.")
        if q.get("min") is not None and v < q["min"]:
            raise ValueError(f"The smallest allowed is {q['min']:g}.")
        if q.get("max") is not None and v > q["max"]:
            raise ValueError(f"The largest allowed is {q['max']:g}.")
        return int(v) if float(v) == int(v) else float(v)
    if t == "date":
        try:
            return date.fromisoformat(str(v)).isoformat()
        except ValueError:
            raise ValueError("Please enter a date.")
    if t == "time":
        try:
            return datetime.strptime(str(v), "%H:%M").strftime("%H:%M")
        except ValueError:
            raise ValueError("Please enter a time.")
    raise ValueError("This question can't be answered.")


def _rule_true(rule: dict, answers: dict) -> bool:
    v = answers.get(rule["q"])
    op = rule["op"]
    if op == "answered":
        return v is not None
    if op == "not_answered":
        return v is None
    if v is None:                   # an unanswered question never matches a comparison
        return False
    target = rule.get("value")
    if op in ("is", "is_not"):
        same = (isinstance(v, dict) and target == OTHER) or v == target
        return same if op == "is" else not same
    if op in ("includes", "excludes"):
        picked = set(v.get("selected") or []) if isinstance(v, dict) else set()
        if isinstance(v, dict) and v.get("other"):
            picked.add(OTHER)
        return (target in picked) if op == "includes" else (target not in picked)
    if not isinstance(v, (int, float)):
        return False
    return {"eq": v == target, "ne": v != target, "gt": v > target, "gte": v >= target, "lt": v < target, "lte": v <= target}[op]


def shown(q: dict, answers: dict) -> bool:
    cond = q.get("show_if")
    if not cond:
        return True
    results = [_rule_true(r, answers) for r in cond["rules"]]
    return any(results) if cond["match"] == "any" else all(results)


def visible_ids(questions: list[dict], answers: dict) -> set:
    """Which questions a respondent with these answers would see. A hidden page hides everything on it;
    answers to hidden questions never count towards later conditions."""
    seen, kept, page_on = set(), {}, True
    for q in questions:
        if q["type"] == "page_break":
            page_on = shown(q, kept)
            if page_on:
                seen.add(q["id"])
            continue
        if page_on and shown(q, kept):
            seen.add(q["id"])
            if q["id"] in answers:
                kept[q["id"]] = answers[q["id"]]
    return seen


def clean_answers(questions: list[dict], raw) -> tuple[dict, dict]:
    """-> (answers {question_id: value}, errors {question_id: message}).
    Questions hidden by show-if rules are skipped: their answers are dropped and they are never required."""
    raw = raw if isinstance(raw, dict) else {}
    answers, errors, page_on = {}, {}, True
    for q in questions:
        if q["type"] == "page_break":
            page_on = shown(q, answers)
            continue
        if q["type"] in NO_ANSWER or not page_on or not shown(q, answers):
            continue
        v = raw.get(q["id"])
        if not _blank(v):
            try:
                v = _check(q, v)
            except ValueError as exc:
                errors[q["id"]] = str(exc)
                continue
        if _blank(v):
            if q["required"]:
                errors[q["id"]] = "This question needs an answer."
            continue
        answers[q["id"]] = v
    return answers, errors


def answer_label(q: dict, v) -> str:
    """Readable text for one stored answer (exports and the responses table)."""
    if v is None:
        return ""
    labels = {o["id"]: o["label"] for o in q.get("options") or []}
    t = q["type"]
    if t in ("single_choice", "dropdown"):
        return f"Other: {v['other']}" if isinstance(v, dict) else labels.get(v, "(removed option)")
    if t == "multi_choice":
        parts = [labels.get(x, "(removed option)") for x in v.get("selected", [])]
        if v.get("other"):
            parts.append(f"Other: {v['other']}")
        return "; ".join(parts)
    if t == "ranking":
        return " > ".join(labels.get(x, "(removed option)") for x in v)
    if t == "yes_no":
        return "Yes" if v == "yes" else "No"
    if t == "likert":
        rows = {r["id"]: r["label"] for r in q.get("rows") or []}
        return "; ".join(f"{rows.get(k, '?')}: {labels.get(x, '?')}" for k, x in v.items())
    return str(v)
