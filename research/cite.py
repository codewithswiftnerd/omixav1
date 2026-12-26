"""Writes references from saved sources: APA 7, Harvard (Cite Them Right), MLA 9 and Vancouver.

Each reference is a list of (text, italic) pieces so the page and the Word file show the same thing. Nothing is made up:
a missing year is 'n.d.', and missing() says what the researcher still has to find. Titles keep the capitals the
publisher registered, because changing them safely needs a person.
"""
from __future__ import annotations

import re

STYLES = {"apa": "APA 7", "harvard": "Harvard", "mla": "MLA 9", "vancouver": "Vancouver"}
WHOLE = ("book", "thesis", "report", "website", "dataset")       # the title itself is the work, so it's in italics


def _initials(given: str, dot=".", gap=" ") -> str:
    g = str(given or "").strip()
    if re.fullmatch(r"[A-Z]{2,3}", g):          # 'AJ' is two initials, not a name
        g = " ".join(g)
    out = []
    for w in re.split(r"[\s.]+", g):
        parts = [x[0].upper() + dot for x in w.split("-") if x]
        if parts:
            out.append(("-" if dot else "").join(parts))
    return gap.join(out)


def _apa_name(a):
    i = "" if a.get("group") else _initials(a.get("given"))
    return f"{a['family']}, {i}" if i else a["family"]


def _harvard_name(a):
    i = "" if a.get("group") else _initials(a.get("given"), ".", "")
    return f"{a['family']}, {i}" if i else a["family"]


def _van_name(a):
    i = "" if a.get("group") else _initials(a.get("given"), "", "")
    return f"{a['family']} {i}" if i else a["family"]


def _dot(t: str) -> str:
    return t if not t or t[-1] in ".?!" else t + "."


def _pages(p: str) -> str:
    return re.sub(r"(?<=\d)\s*-+\s*(?=\w)", "–", p or "")


def _where(s) -> str:
    return f"https://doi.org/{s['doi']}" if s.get("doi") else s.get("url") or ""


def _apa(s, suffix):
    A = [_apa_name(a) for a in s["authors"]]
    if len(A) > 20:
        who = ", ".join(A[:19]) + ", . . . " + A[-1]
    elif len(A) > 1:
        who = ", ".join(A[:-1]) + ", & " + A[-1]
    else:
        who = A[0] if A else ""
    year = f"({s['year']}{suffix})." if s.get("year") else f"(n.d.{'-' + suffix if suffix else ''})."
    t, c, whole = s["title"], s.get("container"), s["type"] in WHOLE or not s.get("container")
    if s["type"] == "thesis":
        title = [(t, True), (f" [Thesis{', ' + s['publisher'] if s.get('publisher') else ''}].", False)]
    elif s["type"] == "dataset":
        title = [(t, True), (" [Data set].", False)]
    else:
        title = [(t if t[-1:] in ".?!" else t + ".", whole)]
    out = [(_dot(who) + " " + year + " ", False)] + title if who else title + [(" " + year, False)]
    if c and s["type"] == "chapter":
        out += [(" In ", False), (c, True), (f" (pp. {_pages(s['pages'])})." if s.get("pages") else ".", False)]
    elif c and not whole:
        out += [(" ", False), (c, True)]
        if s.get("volume"):
            out += [(", ", False), (s["volume"], True)]
        if s.get("issue"):
            out.append((f"({s['issue']})" if s.get("volume") else f", ({s['issue']})", False))
        out.append((f", {_pages(s['pages'])}." if s.get("pages") else ".", False))
    if s.get("publisher") and s["type"] in ("book", "chapter", "report", "dataset", "website"):
        out.append((" " + _dot(s["publisher"]), False))
    return out + ([(" " + _where(s), False)] if _where(s) else [])


def _harvard(s, suffix):
    A = [_harvard_name(a) for a in s["authors"]]
    who = (", ".join(A[:-1]) + " and " + A[-1]) if len(A) > 1 else A[0] if A else ""
    year = f"({s['year']}{suffix})" if s.get("year") else f"(no date{' ' + suffix if suffix else ''})"
    t, c, whole = s["title"], s.get("container"), s["type"] in WHOLE or not s.get("container")
    title = [(t, True)] if whole else [(f"‘{t}’", False)]
    out = [(f"{who} {year} ", False)] + title if who else title + [(f" {year}", False)]
    if c and not whole:
        out += [(", in " if s["type"] == "chapter" else ", ", False), (c, True)]
        if s.get("volume") or s.get("issue"):
            out.append((", " + (s.get("volume") or "") + (f"({s['issue']})" if s.get("issue") else ""), False))
    if s["type"] == "dataset":
        out.append((" [Dataset]", False))
    if s["type"] == "thesis":
        out.append((". Thesis", False))
    out.append((".", False))
    if s.get("publisher") and s["type"] in ("book", "chapter", "report", "thesis", "dataset", "website"):
        out.append((" " + _dot(s["publisher"]), False))
    if c and not whole and s.get("pages"):
        out[-1] = (f", {'pp' if re.search(r'[-–,]', s['pages']) else 'p'}. {_pages(s['pages'])}." if out[-1][0] == "." else out[-1][0][:-1] + f", pp. {_pages(s['pages'])}.", False)
    return out + ([(f" Available at: {_where(s)}.", False)] if _where(s) else [])


def _mla(s, _):
    A = s["authors"]
    first = (f"{A[0]['family']}, {A[0]['given']}" if A[0].get("given") else A[0]["family"]) if A else ""
    if len(A) == 2:
        first += f", and {(A[1].get('given') or '') + ' ' if A[1].get('given') else ''}{A[1]['family']}"
    elif len(A) > 2:
        first += ", et al"
    t, c, whole = s["title"], s.get("container"), s["type"] in WHOLE or not s.get("container")
    out = [(_dot(first) + " ", False)] if first else []
    out += [(t, True), (".", False)] if whole else [(f"“{_dot(t)}”", False)]
    bits = []
    if c and not whole:
        out += [(" ", False), (c, True)]
        bits += [f"vol. {s['volume']}"] if s.get("volume") else []
        bits += [f"no. {s['issue']}"] if s.get("issue") else []
    if s.get("publisher") and s["type"] in ("book", "chapter", "report", "thesis", "dataset", "website"):
        bits.append(s["publisher"])
    bits.append(str(s["year"]) if s.get("year") else "n.d.")
    if c and not whole and s.get("pages"):
        bits.append(("pp. " if re.search(r"[-–,]", s["pages"]) else "p. ") + _pages(s["pages"]))
    if _where(s):
        bits.append(_where(s))
    return out + [((", " if c and not whole else " ") + ", ".join(bits) + ".", False)]


def _vancouver(s, _):
    A = [_van_name(a) for a in s["authors"]]
    who = ", ".join(A[:6]) + (", et al" if len(A) > 6 else "")
    out = (_dot(who) + " " if who else "") + _dot(s["title"] + (" [dataset]" if s["type"] == "dataset" else " [thesis]" if s["type"] == "thesis" else ""))
    y = str(s["year"]) if s.get("year") else "date unknown"
    if s.get("container") and s["type"] not in WHOLE:
        if s["type"] == "chapter":
            out += f" In: {_dot(s['container'])}" + (f" {s['publisher']};" if s.get("publisher") else "") + f" {y}." + (f" p. {_pages(s['pages'])}." if s.get("pages") else "")
        else:
            out += f" {_dot(s['container'])} {y}"
            if s.get("volume") or s.get("issue"):
                out += f";{s.get('volume') or ''}" + (f"({s['issue']})" if s.get("issue") else "")
            out += (f":{_pages(s['pages'])}" if s.get("pages") else "") + "."
    else:
        out += (f" {s['publisher']};" if s.get("publisher") else "") + f" {y}."
    if s.get("doi"):
        out += f" doi: {s['doi']}"
    elif s.get("url"):
        out += f" Available from: {s['url']}"
    return [(out, False)]


_FORMAT = {"apa": _apa, "harvard": _harvard, "mla": _mla, "vancouver": _vancouver}


def in_text(s, style, suffix="", number=None) -> str:
    F = [a["family"] for a in s["authors"]] or [f"“{' '.join(s['title'].split()[:4])}”"]
    if style == "vancouver":
        return f"({number})"
    if style == "mla":
        return "(" + (F[0] if len(F) == 1 else f"{F[0]} and {F[1]}" if len(F) == 2 else f"{F[0]} et al.") + ")"
    if style == "apa":
        who = F[0] if len(F) == 1 else f"{F[0]} & {F[1]}" if len(F) == 2 else f"{F[0]} et al."
        return f"({who}, {str(s['year']) + suffix if s.get('year') else 'n.d.' + ('-' + suffix if suffix else '')})"
    who = F[0] if len(F) == 1 else f"{', '.join(F[:-1])} and {F[-1]}" if len(F) <= 3 else f"{F[0]} et al."
    return f"({who}, {str(s['year']) + suffix if s.get('year') else 'no date' + (' ' + suffix if suffix else '')})"


def names(s) -> str:
    F = [a["family"] for a in s["authors"]]
    return " and ".join(F) if len(F) < 3 else f"{F[0]}, {F[1]} and {len(F) - 2} other{'s' if len(F) > 3 else ''}"


def missing(s) -> list[str]:
    out = [] if s["authors"] else ["author"]
    out += [] if s.get("year") else ["year"]
    if s["type"] in ("article", "conference", "chapter") and not s.get("container"):
        out.append("journal or book title")
    if s["type"] == "article" and not s.get("volume"):
        out.append("volume")
    if s["type"] in ("article", "chapter") and not s.get("pages"):
        out.append("pages")
    if s["type"] in ("book", "thesis", "report") and not s.get("publisher"):
        out.append("university" if s["type"] == "thesis" else "publisher")
    return out


def reference_list(sources: list[dict], style: str, order: list | None = None) -> list[dict]:
    """[{'id', 'number', 'parts': [(text, italic)], 'in_text', 'missing'}] in the order the style wants.
    order: source ids as they first appear in a document, which is how Vancouver numbers them."""
    style = style if style in STYLES else "apa"

    def alpha(s):
        names = [re.sub(r"^(the|a|an)\s+", "", (a["family"] + " " + (a.get("given") or "")).lower()) for a in s["authors"]] or [re.sub(r"^(the|a|an)\s+", "", s["title"].lower())]
        return names, s.get("year") or 0, s["title"].lower()
    rows = sorted(sources, key=(lambda s: (order.index(s["id"]) if order and s["id"] in order else len(order or []), s.get("created_at") or 0)) if style == "vancouver" else alpha)
    suffix = {}
    if style in ("apa", "harvard"):
        groups = {}
        for s in rows:
            groups.setdefault(in_text(s, style), []).append(s)
        for g in groups.values():
            if len(g) > 1 and all([a["family"] for a in s["authors"]] == [a["family"] for a in g[0]["authors"]] for s in g):
                for n, s in enumerate(g[:26]):
                    suffix[s["id"]] = "abcdefghijklmnopqrstuvwxyz"[n]
    return [{"id": s["id"], "number": n, "parts": [p for p in _FORMAT[style](s, suffix.get(s["id"], "")) if p[0]],
             "in_text": in_text(s, style, suffix.get(s["id"], ""), n), "missing": missing(s)} for n, s in enumerate(rows, 1)]


# ---------------------------------------------------------------- files

def to_ris(sources: list[dict]) -> str:
    """For Zotero, Mendeley and EndNote."""
    T = {"article": "JOUR", "conference": "CPAPER", "book": "BOOK", "chapter": "CHAP", "thesis": "THES", "report": "RPRT", "dataset": "DATA", "website": "ELEC", "preprint": "UNPB"}
    out = []
    for s in sources:
        def add(k, v):
            v = re.sub(r"[\r\n]+", " ", str(v or "")).strip()
            if v:
                out.append(f"{k}  - {v}")
        add("TY", T.get(s["type"], "GEN"))
        for a in s["authors"]:
            add("AU", f"{a['family']}, {a['given']}" if a.get("given") else a["family"])
        add("TI", s["title"]); add("PY", s.get("year")); add("T2", s.get("container")); add("VL", s.get("volume")); add("IS", s.get("issue"))
        p = re.split(r"\s*[-–]+\s*", s.get("pages") or "", maxsplit=1)
        add("SP", p[0]); add("EP", p[1] if len(p) > 1 else "")
        add("PB", s.get("publisher")); add("DO", s.get("doi")); add("UR", _where(s)); add("AB", s.get("abstract"))
        out.append("ER  - \n")
    return "\r\n".join(out)


def to_docx(project_title: str, sources: list[dict], style: str) -> bytes:
    """The reference list, then a reading table of what the researcher wrote about each source."""
    import io

    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.oxml.ns import qn
    from docx.shared import Pt, Cm
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(12)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")

    def heading(t):
        p = doc.add_paragraph()
        r = p.add_run(t)
        r.bold = True
        p.paragraph_format.keep_with_next = True
    refs = reference_list(sources, style)
    heading({"mla": "Works Cited", "harvard": "Reference list"}.get(style, "References"))
    for r in refs:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Cm(1.27), Cm(-1.27)
        p.paragraph_format.space_after = Pt(8)
        if style == "vancouver":
            p.add_run(f"{r['number']}. ")
        for t, it in r["parts"]:
            p.add_run(t).italic = it
    gaps = [(r, next(s for s in sources if s["id"] == r["id"])) for r in refs if r["missing"]]
    if gaps:
        heading("Still to complete (delete this part before you submit)")
        for r, s in gaps:
            doc.add_paragraph(f"{s['title']}: {', '.join(r['missing'])}")
    bad = [s for s in sources if s.get("retracted")]
    if bad:
        heading("Retracted papers in this list (check with your supervisor, then delete this part)")
        for s in bad:
            doc.add_paragraph(s["title"])
    noted = [(r, s) for r in refs for s in sources if s["id"] == r["id"] and (s.get("method") or s.get("findings") or s.get("notes"))]
    if noted:
        sec = doc.add_section()
        sec.orientation, sec.page_width, sec.page_height = WD_ORIENT.LANDSCAPE, sec.page_height, sec.page_width
        heading("Reading table")
        cols = ["Source", "Method and sample", "What they found", "Your notes"]
        t = doc.add_table(rows=1, cols=4)
        t.style = "Table Grid"
        for i, c in enumerate(cols):
            t.rows[0].cells[i].paragraphs[0].add_run(c).bold = True
        for r, s in noted:
            cells = t.add_row().cells
            for c, v in zip(cells, (f"{s['title']} {r['in_text']}", s.get("method"), s.get("findings"), s.get("notes"))):
                c.text = v or ""
        for row in t.rows:
            for c in row.cells:
                for p in c.paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(10)
    doc.core_properties.title, doc.core_properties.author = f"References: {project_title}"[:250], ""
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
