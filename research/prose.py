"""The small amount of formatting a section can hold, kept as plain text so nothing is ever locked in.

  **bold**   *italic*   ### subheading   - bullet   1. numbered   [@source] a citation   \\* a real asterisk

A blank line starts a new paragraph. Anything else is just text, so sections written before this existed read the same.
"""
from __future__ import annotations

import re

CITE = re.compile(r"\[@([0-9a-f]{16})\]")
_GROUP = re.compile(r"\[@[0-9a-f]{16}\](?:\s*[;,]?\s*\[@[0-9a-f]{16}\])*")
_MARK = re.compile(r"\\([\\*#\-\[])|(\*\*)|(\*)")


def esc(t: str) -> str:
    """Words from a record, shown exactly as they are."""
    return re.sub(r"([\\*])", r"\\\1", str(t))


def cited(t: str) -> list[str]:
    return CITE.findall(t or "")


def count(t: str) -> int:
    return len(re.findall(r"\S+", re.sub(r"^(?:#{3} |- |\d+\. )", "", CITE.sub("", t or ""), flags=re.M)))


def with_citations(t: str, in_text: dict) -> str:
    """[@a][@b] -> (A, 2020; B, 2021). A source that was removed says so instead of vanishing."""
    def one(m):
        got = [in_text.get(k) for k in CITE.findall(m.group(0))]
        words = [re.sub(r"^\(|\)$", "", g) if g else "source removed" for g in got]
        sep = ", " if all(w.isdigit() for w in words) else "; "
        return esc("(" + sep.join(dict.fromkeys(words)) + ")")
    return _GROUP.sub(one, t)


def lines(t: str) -> list[tuple]:
    """[('p' | 'h3' | 'bullet' | 'number', text)]"""
    out = []
    for raw in (t or "").split("\n"):
        s = raw.strip()
        if not s:
            continue
        m = re.match(r"(### |- |(\d+)\. )(.*)", s)
        kind = "p" if not m or not m.group(3).strip() else "h3" if m.group(1) == "### " else "bullet" if m.group(1) == "- " else "number"
        out.append((kind, s if kind == "p" else m.group(3).strip()) + ((m.group(2),) if kind == "number" else ()))
    return out


def runs(t: str) -> list[tuple]:
    """[(text, bold, italic)]. An unmatched * is just an asterisk."""
    toks, i = [], 0
    for m in _MARK.finditer(t):
        toks.append(("t", t[i:m.start()]))
        toks.append(("t", m.group(1)) if m.group(1) else ("m", m.group(0)))
        i = m.end()
    toks.append(("t", t[i:]))
    left = {"**": sum(1 for k, v in toks if k == "m" and v == "**"), "*": sum(1 for k, v in toks if k == "m" and v == "*")}
    on, out = {"**": False, "*": False}, []
    for k, v in toks:
        if k == "m":
            left[v] -= 1
            if on[v] or left[v]:
                on[v] = not on[v]
                continue
        if v:
            if out and out[-1][1:] == (on["**"], on["*"]):
                out[-1] = (out[-1][0] + v, *out[-1][1:])
            else:
                out.append((v, on["**"], on["*"]))
    return out


def plain(t: str) -> str:
    return "".join(x[0] for x in runs(t))
