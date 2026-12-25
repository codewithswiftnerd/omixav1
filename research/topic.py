"""Reads a research title and works out what it is probably asking: variables, people studied, place, kind of study.

Fixed wording rules, no outside service: the same title always gives the same reading, and it costs nothing to run.
It is a starting point the researcher confirms or corrects, never a decision. Anything the title doesn't say is
left out rather than guessed.
"""
from __future__ import annotations

import re

LAB = re.compile(r"\b(isolat(?:ion|ing|e)|characteri[sz]ation|antimicrobial|antibacterial|antifungal|antioxidant|phytochemical|"
                 r"proximate|in[ -]?vitro|in[ -]?vivo|extracts?|toxicity|biodegradation|bioremediation|enzymes?|assay|"
                 r"physicochemical|susceptibility|wistar|albino rats?)\b", re.I)
QUAL = re.compile(r"\b(lived experiences?|perspectives? of|narratives?|phenomenolog\w+|ethnograph\w+|exploratory study|qualitative)\b", re.I)
REVIEW = re.compile(r"\b(systematic review|literature review|scoping review|meta-?analysis)\b", re.I)
PEOPLE = (r"(?:students?|undergraduates?|postgraduates?|pupils?|teachers?|lecturers?|women|men|mothers?|fathers?|parents|children|"
          r"adolescents?|adults?|youths?|patients?|nurses?|doctors?|workers?|employees?|staff|farmers?|residents?|households?|"
          r"traders?|customers?|consumers?|users?|smes|entrepreneurs?|civil servants?|respondents?|people|persons)")

# Title shape -> which part is the influence and which is the outcome.
_CUT = r"(?=\s+(?:among|amongst|of the|in|at|within|by|using)\s+|\s*[:(]|$)"
_ASPECT = r"(?:prevalence|incidence|knowledge|awareness|attitudes?|practices?|perceptions?)"
SHAPES = [
    ("effect", re.compile(r"\b(?:effects?|impacts?|influence|roles?|contributions?)\s+of\s+(?P<iv>.+?)\s+(?:on|in|to|towards)\s+(?P<dv>.+?)" + _CUT, re.I)),
    ("relationship", re.compile(r"\b(?:relationships?|associations?|correlations?|links?)\s+between\s+(?P<iv>.+?)\s+and\s+(?P<dv>.+?)" + _CUT, re.I)),
    ("factors", re.compile(r"\b(?:factors|determinants|predictors)\s+(?:affecting|influencing|associated with|responsible for|of)\s+(?P<dv>.+?)" + _CUT, re.I)),
    ("predictor", re.compile(r"^(?P<iv>.+?)\s+as\s+(?:an?\s+)?(?:predictors?|determinants?|correlates?)\s+of\s+(?P<dv>.+?)" + _CUT, re.I)),
    ("activity", re.compile(r"\b(?P<dv>(?:anti\w+|cytotoxic|inhibitory)(?:\s+and\s+\w+)?\s+(?:activity|activities|effects?|potential|properties))\s+of\s+(?P<iv>.+?)(?=\s+(?:against|on|in|using)\s+|\s*[:(]|$)", re.I)),
    ("describe", re.compile(rf"\b(?P<dv>{_ASPECT}(?:\s*(?:,|and|&|,\s*and)\s*{_ASPECT})*\s+(?:of|about|towards?|on)\s+.+?)" + _CUT, re.I)),
    ("assess", re.compile(r"\b(?:assessment|evaluation|determination|appraisal)\s+of\s+(?P<dv>.+?)" + _CUT, re.I)),
]


def _tidy(t: str) -> str:
    t = re.sub(r"\s+", " ", t or "").strip(" .,:;()-")
    return re.sub(r"^(?:the|a|an)\s+", "", t, flags=re.I)[:120]


def _split_list(t: str) -> list[str]:
    """'sleep and diet' -> two variables, but a long phrase is kept whole."""
    parts = [_tidy(x) for x in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", t or "")]
    parts = [p for p in parts if p]
    return parts if len(parts) > 1 and all(len(p.split()) <= 4 for p in parts) else [_tidy(t)] if _tidy(t) else []


def read(title: str) -> dict:
    """{'shape', 'iv': [...], 'dv': [...], 'population', 'location', 'design'}; empty values where the title is silent."""
    t = re.sub(r"\s+", " ", str(title or "")).strip()
    out = {"shape": None, "iv": [], "dv": [], "population": "", "location": "", "design": ""}
    if not t:
        return out
    body = t
    case = re.search(r"[(:,]?\s*\b(?:an?\s+)?case study of\s+(?P<c>[^)]+)\)?\s*$", t, re.I)
    if case:
        out["location"] = _tidy(case.group("c"))
        body = t[:case.start()].strip(" (:,")
    who = re.search(rf"\b(?:among|amongst)\s+(?P<p>.+?)(?=\s+(?:in|at|within|of the university)\s+|\s*[:(]|$)", body, re.I)
    if who:
        out["population"] = _tidy(who.group("p"))
    else:
        who = re.search(rf"\b(?:of|by|for|in)\s+(?P<p>(?:(?!(?:of|and|the|in|on|for|by|to|among)\b)[\w-]+\s+){{0,3}}?{PEOPLE})\b", body, re.I)
        if who:
            out["population"] = _tidy(who.group("p"))
    if not out["location"]:
        spot = re.findall(r"\b(?:in|at|within)\s+((?:the\s+)?[A-Z][^:()]*?)(?=\s*[:(]|$)", body)
        if spot:
            out["location"] = _tidy(spot[-1])
    for name, rx in SHAPES:
        m = rx.search(body)
        if m:
            g = m.groupdict()
            out["shape"] = name
            out["iv"] = _split_list(g.get("iv") or "")
            dv = _tidy(g.get("dv") or "")
            if out["population"]:       # "study habits of students": the people aren't part of the variable
                dv = _tidy(re.sub(rf"\s+(?:of|by|in|for)\s+{re.escape(out['population'])}$", "", dv, flags=re.I)) or dv
            out["dv"] = [dv] if dv else []
            break
    if REVIEW.search(t):
        out["design"] = "review"
    elif QUAL.search(t):
        out["design"] = "qualitative"
    elif LAB.search(t):
        out["design"] = "experiment"
    elif out["shape"] and out["population"]:
        out["design"] = "survey"
    return out
