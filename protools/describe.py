"""Understand each column of a cleaned survey/dataset: what kind of variable it is, and its exact descriptive numbers.

Everything is counted from the data; nothing is estimated or generated. The thesis pack, codebook, exports and
ask-your-data all read from here, so they can never disagree with each other.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import pandas as pd

# ------------------------------------------------------------------ Likert scales (ordered, coded 1..n)
LIKERT_SCALES = [
    ["strongly disagree", "disagree", "neutral", "agree", "strongly agree"],
    ["strongly disagree", "disagree", "undecided", "agree", "strongly agree"],
    ["strongly disagree", "disagree", "agree", "strongly agree"],
    ["very dissatisfied", "dissatisfied", "neutral", "satisfied", "very satisfied"],
    ["very poor", "poor", "fair", "good", "very good"],
    ["poor", "fair", "good", "very good", "excellent"],
    ["never", "rarely", "sometimes", "often", "always"],
    ["very low", "low", "moderate", "high", "very high"],
    ["not at all", "a little", "somewhat", "very much"],
]
LIKERT_ALIASES = {"sd": "strongly disagree", "d": "disagree", "n": "neutral", "a": "agree", "sa": "strongly agree",
                  "u": "undecided", "und": "undecided"}

DEMOGRAPHIC_WORDS = ("gender", "sex", "age", "state", "country", "level", "department", "faculty", "marital",
                     "religion", "occupation", "education", "qualification", "income", "employment", "location",
                     "ethnic", "tribe", "lga", "residence", "class", "year of study", "course", "programme", "program")
ID_WORDS = ("id", "matric", "reg no", "registration", "serial", "s/n", "sn", "timestamp", "email", "e-mail", "phone",
            "mobile", "name", "full name", "first name", "last name", "surname")

MISSING = {"", "n/a", "na", "none", "null", "nil", "-", "--", "nan"}


def _blank(v) -> bool:
    try:
        if pd.isna(v):
            return True
    except (TypeError, ValueError):
        pass
    return v is None or str(v).strip().lower() in MISSING or str(v).strip() == "<NA>"


def _num(v):
    if _blank(v):
        return None
    s = str(v).strip().replace(",", "")
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(?:hrs?|hours?|yrs?|years?|mins?|minutes?|days?|weeks?|kg|km|%)\.?", s, re.I)
    if m:
        s = m.group(1)
    try:
        x = float(s)
        return x if math.isfinite(x) else None
    except ValueError:
        return None


@dataclass
class Var:
    name: str
    kind: str                 # categorical | likert | numeric | date | text | identifier
    n: int
    missing: int
    distinct: int
    label: str = ""
    demographic: bool = False
    freq: list = field(default_factory=list)        # [(value, count, pct)] in display order
    stats: dict = field(default_factory=dict)        # numeric: n, mean, sd, min, median, max
    scale: list = field(default_factory=list)        # likert: ordered labels (Title Case)
    codes: dict = field(default_factory=dict)        # value -> numeric code (categorical/likert) for exports

    @property
    def valid(self) -> int:
        return self.n - self.missing

    @property
    def missing_pct(self) -> float:
        return round(100.0 * self.missing / self.n, 1) if self.n else 0.0


def _likert_scale(values: list[str]):
    low = {LIKERT_ALIASES.get(v.strip().lower(), v.strip().lower()) for v in values}
    best = None
    for scale in LIKERT_SCALES:
        if low <= set(scale) and len(low) >= 2:
            if best is None or len(scale) < len(best):
                best = scale
    return best


def _name_has(name: str, words) -> bool:
    n = " " + re.sub(r"[_\-]+", " ", str(name).lower()) + " "
    return any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", n) for w in words)


def describe_column(name: str, series: pd.Series) -> Var:
    vals = series.astype(object).tolist()
    n = len(vals)
    present = [str(v).strip() for v in vals if not _blank(v)]
    missing = n - len(present)
    distinct = len(set(present))
    v = Var(name=str(name), kind="text", n=n, missing=missing, distinct=distinct, label=str(name))
    if not present:
        v.kind = "text"
        return v
    nums = [_num(x) for x in present]
    num_share = sum(x is not None for x in nums) / len(present)
    is_id_name = _name_has(name, ID_WORDS) and not any(x is not None and x % 1 for x in nums)        # 98.6 “mobile lines per 100 people” is no phone number
    v.demographic = _name_has(name, DEMOGRAPHIC_WORDS) and not is_id_name
    scale = _likert_scale(list(set(present)))
    if scale:
        v.kind = "likert"
        v.scale = [s.title() for s in scale]
        counts = {s: 0 for s in scale}
        for x in present:
            counts[LIKERT_ALIASES.get(x.lower(), x.lower())] += 1
        v.freq = [(s.title(), c, round(100.0 * c / len(present), 1)) for s, c in counts.items()]
        v.codes = {s.title(): i + 1 for i, s in enumerate(scale)}
        coded = [i + 1 for i, s in enumerate(scale) for _ in range(counts[s])]
        v.stats = _num_stats(coded)
        return v
    code_like = sum(bool(re.fullmatch(r"[A-Za-z]{0,5}[-_/ ]?\d{1,8}", x)) for x in present) / len(present)
    if is_id_name or (distinct == len(present) and len(present) > 20 and num_share < 0.9) \
            or (distinct == len(present) and len(present) >= 5 and code_like >= 0.9 and num_share < 0.9) \
            or _name_has(name, ("respondent", "respondent id", "participant", "case")) and distinct == len(present):
        v.kind = "identifier"
        return v
    if num_share >= 0.9 and distinct > 8:
        v.kind = "numeric"
        v.stats = _num_stats([x for x in nums if x is not None])
        return v
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", present[0]) and sum(bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", x)) for x in present) / len(present) > 0.9:
        v.kind = "date"
        return v
    if distinct <= 15 or distinct <= 0.3 * len(present):
        v.kind = "categorical"
        if all(x == x.lower() for x in present) and any(c.isalpha() for x in present for c in x):
            present = [x.title() if not re.search(r"\d", x) else x for x in present]   # "female" -> "Female" in tables
        vc = pd.Series(present).value_counts()
        v.freq = [(str(k), int(c), round(100.0 * c / len(present), 1)) for k, c in vc.items()]
        v.codes = {str(k): i + 1 for i, k in enumerate(sorted(vc.index, key=lambda s: str(s).lower()))}
        if num_share >= 0.9:
            v.stats = _num_stats([x for x in nums if x is not None])
        return v
    v.kind = "text"
    return v


def _num_stats(xs: list) -> dict:
    if not xs:
        return {}
    s = pd.Series(xs, dtype=float)
    return {"n": int(s.size), "mean": round(float(s.mean()), 2), "sd": round(float(s.std(ddof=1)), 2) if s.size > 1 else 0.0,
            "min": _fmt(s.min()), "median": _fmt(s.median()), "max": _fmt(s.max())}


def _fmt(x):
    x = float(x)
    return int(x) if x == int(x) else round(x, 2)


def describe(df: pd.DataFrame) -> list[Var]:
    return [describe_column(c, df[c]) for c in df.columns]


AGE_BANDS = [(0, 19, "Below 20"), (20, 24, "20-24"), (25, 29, "25-29"), (30, 39, "30-39"), (40, 49, "40-49"), (50, 200, "50 and above")]


def age_bands(var: Var, series: pd.Series) -> list:
    nums = [x for x in (_num(v) for v in series.tolist()) if x is not None]
    if not nums:
        return []
    out = []
    for lo, hi, label in AGE_BANDS:
        c = sum(1 for x in nums if lo <= x <= hi)
        if c:
            out.append((label, c, round(100.0 * c / len(nums), 1)))
    return out


def likert_decision(mean: float, points: int) -> str:
    """The usual cut-off in Nigerian theses: the midpoint of the scale (3.0 on 5 points, 2.5 on 4 points)."""
    cut = (points + 1) / 2
    return "Agreed" if mean >= cut else "Disagreed"


def respondent_word(df: pd.DataFrame) -> str:
    return "respondents" if any(_name_has(c, ("gender", "sex", "age", "respond")) for c in df.columns) else "records"
