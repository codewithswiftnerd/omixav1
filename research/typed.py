"""Citations typed by hand, such as “(Gaffan et al., 2023)” or “Gaffan et al. (2023)”, matched to the project's saved sources.

A match is the first author's family name and the year. The text is never changed and nothing is ever added that isn't a
saved source: when two sources fit, the researcher says which one, and when none fits, that is all that's said.
"""
from __future__ import annotations

import re
import unicodedata

_UP = "".join(c for c in map(chr, [*range(0x41, 0x250), *range(0x1E00, 0x1F00)]) if c.isupper())
_NAME = rf"(?:(?:van|von|der|den|de|del|della|di|da|dos|du|la|le|el|al|bin|ibn|ter|ten)[ \-]){{0,3}}[{_UP}][\w\u0300-\u036f’'\-]*"
_WHO = rf"{_NAME}(?:\s+(?:(?:of|for|on|and|the)\s+){{0,2}}{_NAME}){{0,5}}"                      # a person, or “Federal Ministry of Health”
_YEAR = r"(?:1[89]|20)\d\d[a-z]?(?!\w)"
_CITE = re.compile(rf"(?<![\w’'\-])(?P<who>{_WHO})(?P<more>(?:\s*,\s*{_NAME}){{0,5}}\s*,?\s*(?:&|and)\s*{_NAME})?(?P<al>,?\s+et\.?\s+al\b\.?|\s+and\s+(?:colleagues|others)\b)?(?:[’']s?)?"
                   rf"(?P<gap>\s*,\s*|\s*\(\s*|\s+)(?P<years>{_YEAR}(?:\s*(?:,|and|&)\s*{_YEAR})*)")
_NOT_NAMES = set("january february march april may june july august september october november december table figure chapter section appendix in since from until between during by after before the year".split())


def _norm(t) -> str:
    t = unicodedata.normalize("NFKD", str(t))
    return " ".join(re.findall(r"[^\W_]+", re.sub(r"[’']s?$", "", "".join(c for c in t if not unicodedata.combining(c)).casefold())))


def _in_brackets(text: str, at: int) -> bool:
    return text.rfind("(", 0, at) > text.rfind(")", 0, at)


def find(text: str) -> list[dict]:
    """[{'text', 'first', 'second', 'etal', 'year', 'letter', 'sure'}]. sure: it can hardly be anything but a citation."""
    out = []
    for m in _CITE.finditer(text):
        who, more, al, gap = m["who"], m["more"], m["al"], m["gap"]
        inside = _in_brackets(text, m.start())
        if gap.isspace() and not (al or more or inside):                 # “Lagos 2020” in a sentence is not a citation
            continue
        if _norm(who).split()[-1:] and _norm(who).split()[-1] in _NOT_NAMES:
            continue
        names = [who] + ([x for x in re.split(r"\s*(?:,|&|\band\b)\s*", more) if x] if more else [])
        for y in re.findall(_YEAR, m["years"]):
            shown = re.sub(r"\s+", " ", who + (more or "") + (al or "")).strip()
            out.append({"text": f"{shown}, {y}", "names": names, "etal": bool(al), "year": int(y[:4]), "letter": y[4:], "sure": bool(al or more or inside or "(" in gap)})
    return out


def _fits(name: str, family: str) -> int:
    """How much of the typed name is the saved family name: 0 when it isn't. “Studies by Okafor” and “Ada Okafor” still end in Okafor."""
    a, b = _norm(name), _norm(family)
    return len(b) if b and (a == b or a.endswith(" " + b)) else 0


def fitting(c: dict, saved: list[dict]) -> list[dict]:
    """The saved sources with that first author and year."""
    who, got = c["names"][0], []
    first = re.split(r"\s+and\s+", who)[0]                               # “Okafor and Bello (2020)”
    for s in saved:
        if s.get("year") == c["year"] and s["authors"]:
            fam = s["authors"][0]["family"]
            n = max(_fits(who, fam), _fits(first, fam))
            if n:
                got.append((n, s))
    best = max((n for n, _ in got), default=0)
    got = [s for n, s in got if n == best]
    if len(got) > 1:                                                     # what else was typed can settle it
        second = c["names"][1] if len(c["names"]) > 1 else who.split(" and ", 1)[1] if " and " in who else ""
        same = [s for s in got if second and len(s["authors"]) > 1 and _fits(second, s["authors"][1]["family"])]
        got = same or ([s for s in got if len(s["authors"]) > 1] if c["etal"] else got) or got
    return got


def key(c: dict) -> str:
    return f"{_norm(c['text'])}"[:160]


def match(texts, saved: list[dict], picks: dict) -> list[dict]:
    """Every different citation typed: [{'key', 'text', 'state': 'one' | 'chosen' | 'ask' | 'none', 'source', 'options'}]"""
    out = {}
    for t in texts:
        for c in find(t):
            k = key(c)
            if k in out:
                continue
            got = fitting(c, saved)
            chosen = next((s for s in got if s["id"].split("__")[-1] == picks.get(k)), None)
            if len(got) == 1:
                out[k] = {"state": "one", "source": got[0], "options": []}
            elif got:
                out[k] = {"state": "chosen" if chosen else "ask", "source": chosen, "options": got}
            elif c["sure"]:
                out[k] = {"state": "none", "source": None, "options": []}
            else:
                continue
            out[k] |= {"key": k, "text": c["text"]}
    return list(out.values())
