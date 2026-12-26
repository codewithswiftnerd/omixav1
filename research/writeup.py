"""The write-up: a proposal, methodology and results put together from the project's own records.

Three kinds of text, never mixed up:
  own     typed by the researcher here
  record  sentences filled from what is on file: study design, sources and the researcher's notes on them, datasets,
          cleaning, saved results. If something isn't on file, the sentence isn't written.
  gap     "[To write: ...]", highlighted in the Word file, for anything only the researcher can say

  research_writeups/<pid>               the current text of each section, and a revision number
  research_writeup_versions/<pid>__<n>  earlier text, so nothing typed is lost
"""
from __future__ import annotations

import io
import re

from research import charts, cite, datasets, history, runs, sources, spec
from research.projects import LEVELS, ProjectError, _store, get_for, owned

DOCS, VERSIONS = "research_writeups", "research_writeup_versions"
MAX_TEXT = 20000
KINDS = {"proposal": "Proposal", "methodology": "Methodology chapter", "results": "Results chapter", "full": "Full report"}
PRO = ("results", "full")

# key, title, what to write
OWN = {
    "abstract": ("Abstract", "One paragraph: why, how, what you found, what it means. Write this last."),
    "background": ("Background", "What is already known, and why this matters here. Use your own words and cite your sources."),
    "problem": ("Statement of the problem", "What is wrong or missing, who it affects, and what nobody has answered yet."),
    "significance": ("Significance of the study", "Who will use the answer, and for what."),
    "literature": ("Literature review", "Say how the studies fit together, where they disagree, and the gap your study fills."),
    "methods_extra": ("More about your method", "Anything a reader needs to repeat your study: instruments, procedure, dates, how you tested your questionnaire."),
    "results_extra": ("Response and participants", "How many people you approached, how many took part, and who they were."),
    "discussion": ("Discussion", "What each result means, and whether it agrees with the studies you read."),
    "limitations": ("Limitations", "What your sample, method or time didn’t allow."),
    "conclusion": ("Conclusion", "Answer each research question in a sentence or two, using only what you found."),
    "recommendations": ("Recommendations", "Who should do what because of your findings."),
}


def record(pid: str) -> dict:
    r = _store().rec_get(DOCS, pid) or {}
    return {"revision": r.get("revision", 0), "text": {k: (r.get("text") or {}).get(k, "") for k in OWN}}


def save(user: dict, pid: str, key: str, text, base) -> dict:
    p = owned(user["uid"], pid)
    if key not in OWN:
        raise ProjectError("Not found.", 404)
    text = str(text or "").replace("\r\n", "\n").strip()
    if len(text) > MAX_TEXT:
        raise ProjectError(f"Keep each section under {MAX_TEXT:,} characters.")
    old = record(pid)
    if base != old["revision"]:
        raise ProjectError("This was changed in another tab or device. Copy your text, reload, then paste it back in.", 409)
    if text == old["text"][key]:
        return old
    n = old["revision"] + 1
    if old["text"][key]:
        _store().rec_put(VERSIONS, f"{pid}__{n}", {"project": pid, "revision": n, "key": key, "text": old["text"][key]})
    _store().rec_put(DOCS, pid, {"project": pid, "owner": p["owner"], "revision": n, "text": {**old["text"], key: text}})
    if bool(old["text"][key]) != bool(text) or n % 10 == 0:
        history.add(pid, user, "writeup", f"{OWN[key][0]} {'written' if text and not old['text'][key] else 'cleared' if not text else 'revised'}")
    return record(pid)


def earlier(uid: str, pid: str, key: str) -> list[dict]:
    owned(uid, pid)
    vs = [v for v in _store().rec_find(VERSIONS, {"project": pid}, limit=1000) if v.get("key") == key]
    return [{"at": v["created_at"], "text": v["text"]} for v in sorted(vs, key=lambda v: -v["revision"])[:20]]


def delete_all(pid: str) -> None:
    for v in _store().rec_find(VERSIONS, {"project": pid}, limit=5000):
        _store().rec_delete(VERSIONS, v["id"])
    _store().rec_delete(DOCS, pid)


# ---------------------------------------------------------------- sentences from the record

def _low(t: str) -> str:
    """Lower-case a first letter to join a sentence, but leave names and abbreviations alone."""
    w = t.split(" ", 1)[0]
    return t[:1].lower() + t[1:] if t and w[1:].islower() and w.lower() in ("the", "a", "an", "all", "simple", "stratified", "systematic", "cluster", "purposive", "convenience", "random", "undergraduates", "undergraduate", "students", "patients", "women", "men", "children", "adults", "residents", "households", "farmers", "nurses", "teachers") else t


def _and(xs) -> str:
    xs = [str(x) for x in xs]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def _end(t: str) -> str:
    t = str(t).strip()
    return t if not t or t[-1] in ".?!" else t + "."


class Book:
    """Everything a section can draw on, read once."""

    def __init__(self, uid: str, pid: str, style: str):
        self.p, self.role = get_for(uid, pid)
        self.s = spec.record(pid)["spec"]
        self.own = record(pid)["text"]
        self.style = style if style in cite.STYLES else "apa"
        self.src = sources.rows(pid)
        self.refs = {r["id"]: r for r in cite.reference_list(self.src, self.style)}
        self.real = [d for d in self.p.get("datasets") or [] if not datasets.is_simulated(d)]
        self.runs = runs.for_report(self.p)
        self.used = [d for d in self.real if any(r["dataset"] == d["id"] for r in self.runs)] or self.real

    def cite(self, s) -> str:
        return self.refs[s["id"]]["in_text"]


# A block is (kind, value): h1, h2, own, record, gap, list, numbers, run, refs, table
def _own(b: Book, key: str, heading=True) -> list:
    title, hint = OWN[key]
    out = [("h2", title)] if heading else []
    return out + ([("own", x.strip()) for x in re.split(r"\n\s*\n", b.own[key]) if x.strip()] if b.own[key] else [("gap", hint)])


def _aims(b: Book) -> list:
    s, out = b.s, []
    for k, t, lead in (("objectives", "Objectives of the study", "The objectives of this study are to:"), ("questions", "Research questions", ""), ("hypotheses", "Hypotheses", "")):
        if s[k]:
            items = [re.sub(r"^to\s+", "", x, flags=re.I) for x in s[k]] if k == "objectives" else s[k]
            items = [x[:1].lower() + x[1:] if k == "objectives" and x[1:2].islower() else x for x in items]
            out += [("h2", t)] + ([("record", lead)] if lead else []) + [("numbers", [_end(x) for x in items])]
        elif k != "hypotheses":
            out += [("h2", t), ("gap", f"Add your {'objectives' if k == 'objectives' else 'research questions'} in Study design.")]
    return out


def _scope(b: Book) -> list:
    s = b.s
    bits = [f"The study covers {_low(s['population'])}" + (f" in {s['location']}" if s["location"] and s["location"].lower() not in s["population"].lower() else "") + "."] if s["population"] else []
    out = [("h2", "Scope of the study")] + [("record", x) for x in bits] + ([("own", _end(s["scope"]))] if s["scope"] else [])
    return out if len(out) > 1 else out + [("gap", "Say what the study covers and what it leaves out.")]


def _literature(b: Book) -> list:
    out = _own(b, "literature", heading=False)
    noted = [s for s in b.src if s.get("type") != "dataset" and (s.get("findings") or s.get("method"))]

    def lines(rows):
        got = []
        for s in rows:
            words = " ".join(_end(x) for x in (s.get("method"), s.get("findings")) if x)
            got.append(("own", f"{s['title']} {b.cite(s)}: {words}"))
        return got
    left = list(noted)
    for o in b.s["objectives"]:
        mine = [s for s in noted if s.get("objective") == o]
        if mine:
            out += [("h2", f"Studies on: {o.rstrip('.')}")] + lines(mine)
            left = [s for s in left if s not in mine]
    if left:
        out += [("h2", "Other studies reviewed")] + lines(left)
    if not noted:
        out.append(("gap", "In Literature, add notes on what each study did and found. They appear here with the citation."))
    unread = [s for s in noted if s.get("read") != "full"]
    if unread:
        out.append(("gap", f"You haven’t marked {len(unread)} of these as read in full. Read them before you rely on them, then delete this line."))
    if any(s.get("retracted") for s in noted):
        out.append(("gap", "At least one of these papers has been retracted. Check Literature, and don’t rely on its findings."))
    return out


TESTS = {"frequencies": "frequencies and percentages", "crosstab": "the chi-square test of independence", "correlation": "Pearson and Spearman correlation", "paired": "the paired t-test and Wilcoxon signed-rank test",
         "reliability": "Cronbach’s alpha", "linear": "multiple linear regression", "logistic": "binary logistic regression"}


def _tests(b: Book) -> list[str]:
    out = []
    for r in b.runs:
        name = TESTS.get(r["tool"]) or ("Welch’s t-test and the Mann-Whitney U test" if (r["result"].get("test") or {}).get("t") is not None else "one-way ANOVA and the Kruskal-Wallis test")
        if name not in out:
            out.append(name)
    return out


def _methods(b: Book, planned: bool) -> list:
    """planned: a proposal, written as what will be done. Otherwise what was done, and only where the record shows it."""
    s, V = b.s, "will be" if planned else "was"
    were = "will be" if planned else "were"
    out = [("h2", "Study design")]
    kinds = {"survey": "a survey", "experiment": "an experimental design", "secondary": "existing data (secondary data analysis)", "qualitative": "a qualitative design with interviews or focus groups",
             "mixed": "a mixed design, with a survey and interviews", "review": "a review of published studies"}
    out.append(("record", f"The study {'will use' if planned else 'used'} {kinds[s['design']]}.") if s["design"] else ("gap", "Choose the type of study in Study design."))
    if s["location"]:
        out += [("h2", "Study area"), ("record", f"The study {'will take' if planned else 'took'} place in {s['location']}."), ("gap", "Describe the place: where it is, its people, and why you chose it.")]
    if s["design"] != "review":
        out += [("h2", "Population and sample")]
        if s["population"]:
            out.append(("record", f"The study population is {_low(s['population'])}" + (f", numbering {s['population_size']:,}" if s["population_size"] else "") + "."))
        else:
            out.append(("gap", "Say who or what you studied."))
        if s["sample_size"]:
            t = f"A sample of {s['sample_size']:,} {V} {'used' if s['design'] == 'secondary' else 'planned' if not planned else 'taken'}."
            if s["population_size"] and spec.yamane(s["population_size"]) == s["sample_size"]:
                t += f" The size comes from Yamane’s formula, n = N / (1 + N(e)²), with N = {s['population_size']:,} and a 5% margin of error."
            else:
                out.append(("gap", "Explain how you arrived at this sample size."))
            out.append(("record", t))
            most = max((d["rows"] for d in b.used), default=0)
            if not planned and most and s["design"] != "secondary":
                out.append(("record", f"The dataset analysed has {most:,} rows."))
        out.append(("record", f"Participants {were} selected by {_low(s['sampling'])}.") if s["sampling"] else ("gap", "Say how you chose them."))
    out += [("h2", "Data collection" if s["design"] != "secondary" else "Source of data")]
    said = False
    for d in b.used if not planned else []:
        src = next((v["source"] for v in datasets.versions(d) if (v.get("source") or {}).get("kind") == "library"), None)
        if src:
            ref = next((x for x in b.src if src.get("doi") and x.get("doi") == src["doi"]), None) or (next((x for x in b.src if x["title"] == "World Development Indicators"), None) if src.get("repository") == "World Bank" else None)
            out.append(("record", f"The study used existing data, “{d['name']}”, obtained from {src.get('repository')}" + (f" {b.cite(ref)}" if ref else "") + ". The data was collected by others, not by the researcher." + (f" Its licence is {src['licence']}." if src.get("licence") else "")))
            said = True
        elif datasets.origin(d) == "existing":
            out.append(("record", f"The study used existing data, “{d['name']}”, from {_end(d.get('origin_note') or 'the source named by the researcher')}"))
            said = True
        elif datasets.was(d, "questionnaire"):
            out.append(("record", "Data was collected with an online questionnaire built in Omixa."))
            said = True
    if not said:
        out.append(("gap", "Describe the questionnaire, instrument or records you used, and when you collected the data."))
    out += _own(b, "methods_extra", heading=False)
    vs = [v for d in b.used for v in datasets.versions(d) if v.get("cleaning")] if not planned else []
    if vs:
        out += [("h2", "Data preparation"), ("record", "The data was checked and cleaned in Omixa before analysis. These changes were made:")]
        out.append(("list", [x for v in vs for x in v["cleaning"]["fixed"]][:20] or ["No changes were needed"]))
        left = [x for v in vs[-1:] for x in v["cleaning"]["left"]]
        if left:
            out += [("record", "These were noticed and left as they were:"), ("list", left[:12])]
    out += [("h2", "Data analysis")]
    if planned:
        t = spec.tests(s)
        out.append(("record", f"The data will be analysed with {_and(dict.fromkeys(x['test'][:1].lower() + x['test'][1:] if not x['test'].startswith('t-') else x['test'] for x in t))}. Results with p below .05 will be treated as statistically significant.")
                   if t else ("own", _end(s["methods"])) if s["methods"] else ("gap", "Say which tests you will use. Study design can suggest them once you say how each variable is recorded."))
    elif b.runs:
        e = b.runs[-1]["engine"]
        only = {r["tool"] for r in b.runs} <= {"frequencies", "reliability"}
        out.append(("record", f"Data was analysed with {_and(_tests(b))}." + ("" if only else " Results with p below .05 were treated as statistically significant.") + f" Calculations were done in Omixa (Python {e.get('python')}, SciPy {e.get('scipy')}, pandas {e.get('pandas')})."))
    else:
        out.append(("gap", "Run your analysis first. The tests you used are listed here."))
    if s["design"] != "review":
        out.append(("h2", "Ethical considerations"))
        out.append({"approved": ("record", "Ethics approval was obtained."), "not_needed": ("record", "Ethics approval was not required for this study."),
                    "applied": ("record", "An application for ethics approval has been submitted.")}.get(s["ethics"], ("gap", "Say whether ethics approval was needed, and how people agreed to take part.")))
        if s["ethics"] == "approved":
            out.append(("gap", "Add the name of the committee, the approval number and the date."))
    return out


def _results(b: Book) -> list:
    out = _own(b, "results_extra")
    if not b.runs:
        return out + [("gap", "No results yet. Run your analysis, and keep “Use in my write-up” ticked on the results you want here.")]
    order = [(f"Objective {i}: {o.rstrip('.')}", [r for r in b.runs if r.get("objective") == o]) for i, o in enumerate(b.s["objectives"], 1)]
    placed = [r["id"] for _, rs in order for r in rs]
    order.append(("Findings" if not placed else "Other findings", [r for r in b.runs if r["id"] not in placed]))
    for title, rs in order:
        if rs:
            out += [("h2", title)] + [("run", r) for r in rs]
    missing = [t for t, rs in order[:-1] if not rs]
    if missing and placed:
        out.append(("gap", "No result is linked to: " + "; ".join(missing) + "."))
    return out


def _trail(b: Book) -> list:
    """How anyone can check this: which data, which version, which tool."""
    rows = [[d["name"], str(datasets.versions(d)[-1]["n"]), f"{d['rows']:,}", {"collected": "Collected for this study", "existing": "Already existed"}.get(datasets.origin(d), "Not stated"), (datasets.versions(d)[-1].get("sha") or "")[:16]] for d in b.used]
    out = [("table", ("Data used", ["Dataset", "Version", "Rows", "Origin", "Fingerprint (SHA-256, first 16)"], rows))] if rows else []
    if b.runs:
        import time
        out.append(("table", ("Analyses", ["Analysis", "Choices", "Data version", "Run on"], [[(r["result"].get("test") or {}).get("name") or "Frequencies", "; ".join(f"{k}: {', '.join(v) if isinstance(v, list) else v}" for k, v in r["args"].items()), str(r["version"]),
                    time.strftime("%d %B %Y", time.gmtime(r["ran_at"]))] for r in b.runs])))
    return out


def build(b: Book, kind: str) -> list:
    intro = [("h1", "Introduction")] + _own(b, "background") + _own(b, "problem") + _aims(b) + _own(b, "significance") + _scope(b)
    lit = [("h1", "Literature Review")] + _literature(b)
    if kind == "proposal":
        out = intro + lit + [("h1", "Methodology")] + _methods(b, True)
    elif kind == "methodology":
        out = [("h1", "Methodology")] + _methods(b, False)
    elif kind == "results":
        out = [("h1", "Results")] + _results(b)
    else:
        out = [("h1", "Abstract")] + _own(b, "abstract", heading=False) + intro + lit + [("h1", "Methodology")] + _methods(b, False) + [("h1", "Results")] + _results(b) \
            + [("h1", "Discussion")] + _own(b, "discussion", heading=False) + _own(b, "limitations") + [("h1", "Conclusion and Recommendations")] + _own(b, "conclusion") + _own(b, "recommendations")
    if b.src and kind != "results":
        out += [("refs", None)]
    if kind in ("results", "full") and (b.runs or b.used):
        out += [("h1", "Appendix: Record of Data and Analysis")] + _trail(b)
    return out


# ---------------------------------------------------------------- looking it over before it's a Word file

FROM = {"Objectives of the study": "details", "Research questions": "details", "Hypotheses": "details", "Scope of the study": "details", "Study design": "details", "Study area": "details",
        "Population and sample": "details", "Ethical considerations": "details", "Data collection": "data", "Source of data": "data", "Data preparation": "data", "Data analysis": "analyse"}


def parts(blocks: list) -> list[dict]:
    """The document cut into its headed parts, each with an id a person can choose to leave out."""
    out, chapter = [], ""
    for t, v in blocks:
        if t == "h1":
            chapter = v
            out.append({"id": v, "chapter": v, "title": "", "blocks": []})
        elif t == "refs":
            out.append({"id": "References", "chapter": "References", "title": "", "blocks": [(t, v)]})
        elif t == "h2":
            out.append({"id": f"{chapter}/{v}", "chapter": chapter, "title": v, "blocks": []})
        else:
            out[-1]["blocks"].append((t, v))
    return out


def without(blocks: list, leave) -> list:
    leave = {str(x) for x in leave or []}
    if not leave:
        return blocks
    out = []
    kept = {x["chapter"] for x in parts(blocks) if x["id"] not in leave and (x["blocks"] or x["title"])}
    for x in parts(blocks):
        if x["chapter"] == "References":
            out += x["blocks"] if x["id"] not in leave else []
            continue
        if not x["title"] and x["chapter"] in kept:
            out.append(("h1", x["chapter"]))
        if x["id"] not in leave:
            out += ([("h2", x["title"])] if x["title"] else []) + x["blocks"]
    return out


def preview(uid: str, pid: str, kind: str, style: str) -> dict:
    """What the Word file will say, and where each piece comes from. Nothing is saved."""
    if kind not in KINDS:
        raise ProjectError("Not found.", 404)
    b = Book(uid, pid, style)
    out = []
    for x in parts(build(b, kind)):
        blocks = []
        for t, v in x["blocks"]:
            src = "sources" if x["chapter"] == "Literature Review" else FROM.get(x["title"])
            if t == "run":
                r = v["result"]
                blocks.append({"type": "result", "title": r["title"], "columns": r["columns"], "rows": [{"cells": row} for row in r["rows"]], "text": r["reading"],
                               "from": "analyse", "data": f"{v['dataset_name']}, version {v['version']}"})
            elif t == "table":
                blocks.append({"type": "result", "title": v[0], "columns": v[1], "rows": [{"cells": row} for row in v[2]], "text": "", "from": "data"})
            elif t == "refs":
                blocks += [{"type": "text", "text": "".join(w for w, _ in r["parts"]), "from": "sources"} for r in b.refs.values()]
            elif t in ("list", "numbers"):
                blocks.append({"type": t, "items": list(v), "from": src})
            else:
                blocks.append({"type": {"record": "text", "own": "own", "gap": "gap"}[t], "text": v, "from": "writeup" if t == "own" and src != "sources" and not FROM.get(x["title"]) else src})
        if blocks:
            out.append({"id": x["id"], "chapter": x["chapter"], "title": x["title"], "blocks": blocks})
    return {"kind": kind, "title": KINDS[kind], "parts": out}


def view(uid: str, pid: str) -> dict:
    b = Book(uid, pid, "apa")
    r = record(pid)
    gaps = {k: sum(1 for t, _ in build(b, k) if t == "gap") for k in KINDS}
    return {"role": b.role, "revision": r["revision"], "sections": [{"key": k, "title": t, "hint": h, "text": r["text"][k]} for k, (t, h) in OWN.items()],
            "kinds": [{"key": k, "title": t, "gaps": gaps[k], "pro": k in PRO} for k, t in KINDS.items()], "results": len(b.runs), "sources": len(b.src),
            "noted": sum(1 for s in b.src if s.get("findings") or s.get("method")), "practice_only": bool(b.p.get("datasets")) and not b.real, "styles": list(cite.STYLES.items())}


# ---------------------------------------------------------------- Word

def cell(v, column="") -> str:
    if v is None:
        return ""
    if column == "p" and isinstance(v, (int, float)):
        return "< .001" if v < 0.001 else f"{v:.3f}".replace("0.", ".", 1)
    return f"{v:,}" if isinstance(v, int) else f"{v:g}" if isinstance(v, float) else str(v)


def to_docx(uid: str, pid: str, kind: str, style: str, leave=()) -> tuple[bytes, dict]:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX, WD_LINE_SPACING
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Inches, Pt, RGBColor
    if kind not in KINDS:
        raise ProjectError("Not found.", 404)
    b = Book(uid, pid, style)
    blocks = without(build(b, kind), leave)
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = Cm(2.54)
    for name, size in (("Normal", 12), ("Heading 1", 14), ("Heading 2", 12), ("Title", 16)):
        st = doc.styles[name]
        st.font.name, st.font.size, st.font.color.rgb = "Times New Roman", Pt(size), RGBColor(0, 0, 0)
        rf = st.element.get_or_add_rPr().get_or_add_rFonts()
        for a in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            rf.set(qn(a), "Times New Roman")
        for a in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            if rf.get(qn(a)) is not None:
                del rf.attrib[qn(a)]
        if name != "Normal":
            st.font.bold = True
    for line in doc.styles["Title"].element.iter(qn("w:pBdr")):       # Word's default blue rule under a title
        line.getparent().remove(line)
        break
    normal = doc.styles["Normal"].paragraph_format
    normal.line_spacing_rule, normal.space_after = WD_LINE_SPACING.ONE_POINT_FIVE, Pt(8)
    p = doc.add_paragraph(style="Title")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run(b.p["title"])
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run(f"{KINDS[kind]}. {LEVELS.get(b.p.get('level'), '')}".strip(" ."))

    def grid(columns, rows, small=10):
        t = doc.add_table(rows=1, cols=len(columns))
        t.style = "Table Grid"
        repeat = OxmlElement("w:tblHeader")
        t.rows[0]._tr.get_or_add_trPr().append(repeat)
        for i, c in enumerate(columns):
            t.rows[0].cells[i].paragraphs[0].add_run(str(c)).bold = True
        for r in rows:
            cells = t.add_row().cells
            for i, v in enumerate(r):
                q = cells[i].paragraphs[0]
                q.add_run(cell(v, columns[i]))
                if isinstance(v, (int, float)):
                    q.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        for row in t.rows:
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for c in row.cells:
                for q in c.paragraphs:
                    q.paragraph_format.space_after, q.paragraph_format.line_spacing_rule = Pt(1), WD_LINE_SPACING.SINGLE
                    for run in q.runs:
                        run.font.size = Pt(small)
        if len(columns) > 2:
            t.autofit = False
            head = 5.2 if len(columns) < 9 else 3.6
            for i in range(len(columns)):
                w = Cm(head if i == 0 else (15.9 - head) / (len(columns) - 1))
                t.columns[i].width = w
                for c in t.columns[i].cells:
                    c.width = w
        doc.add_paragraph().paragraph_format.space_after = Pt(0)

    def caption(words, keep):
        q = doc.add_paragraph()
        q.add_run(words).bold = True
        q.paragraph_format.keep_with_next, q.paragraph_format.space_after = keep, Pt(4 if keep else 10)
    # chapters are numbered by where they sit in a five-chapter project
    chapter = {"Introduction": 1, "Literature Review": 2, "Methodology": 3, "Results": 4, "Discussion": 5, "Conclusion and Recommendations": 6}
    tables = figures = 0
    first = True
    for t, v in blocks:
        if t == "h1":
            h = doc.add_heading(f"Chapter {chapter[v]}: {v}" if v in chapter else v, 1)
            h.paragraph_format.page_break_before = not first
            first = False
        elif t == "h2":
            doc.add_heading(v, 2)
        elif t in ("own", "record"):
            for line in v.split("\n"):
                doc.add_paragraph(line)
        elif t == "gap":
            doc.add_paragraph().add_run(f"[To write: {v}]").font.highlight_color = WD_COLOR_INDEX.YELLOW
        elif t in ("list", "numbers"):
            for i, x in enumerate(v, 1):
                q = doc.add_paragraph(style=None if t == "numbers" else "List Bullet")
                if t == "numbers":          # typed numbers: Word's own numbering would run on between lists
                    q.paragraph_format.left_indent, q.paragraph_format.first_line_indent = Cm(1.27), Cm(-0.75)
                    q.add_run(f"{i}.  ")
                q.add_run(x)
                q.paragraph_format.space_after = Pt(3)
        elif t == "table":
            caption(v[0], True)
            grid(v[1], v[2], 9)
        elif t == "run":
            r = v["result"]
            tables += 1
            caption(f"Table 4.{tables}: {r['title']}", True)
            grid(r["columns"], r["rows"], 9 if len(r["columns"]) > 6 else 10)
            if r.get("extra"):
                tables += 1
                caption(f"Table 4.{tables}: {r['extra']['title']}, {r['title']}", True)
                grid(r["extra"]["columns"], r["extra"]["rows"])
            if r.get("chart"):
                figures += 1
                doc.add_picture(io.BytesIO(charts.png(r["chart"])), width=Inches(5.6))
                doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
                doc.paragraphs[-1].paragraph_format.keep_with_next = True
                caption(f"Figure 4.{figures}: {r['title']}", False)
            doc.add_paragraph(r["reading"])
            bad = [c["text"] for c in r.get("checks") or [] if c["ok"] is False]
            if bad:
                doc.add_paragraph("Assumptions that did not hold: " + " ".join(bad) + (f" {r['use']}" if r.get("use") else ""))
            for w in r.get("warnings") or []:
                doc.add_paragraph("Note: " + w)
        elif t == "refs":
            h = doc.add_heading({"mla": "Works Cited"}.get(b.style, "References"), 1)
            h.paragraph_format.page_break_before = True
            for x in b.refs.values():
                q = doc.add_paragraph()
                q.paragraph_format.left_indent, q.paragraph_format.first_line_indent = Cm(1.27), Cm(-1.27)
                if b.style == "vancouver":
                    q.add_run(f"{x['number']}. ")
                for words, it in x["parts"]:
                    q.add_run(words).italic = it
                if x["missing"]:
                    q.add_run(f" [Still missing: {', '.join(x['missing'])}]").font.highlight_color = WD_COLOR_INDEX.YELLOW
    foot = sec.footer.paragraphs[0]
    foot.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for typ, words in (("begin", None), (None, "PAGE"), ("end", None)):
        run = foot.add_run()
        el = OxmlElement("w:fldChar" if typ else "w:instrText")
        if typ:
            el.set(qn("w:fldCharType"), typ)
        else:
            el.text = words
        run._r.append(el)
    doc.core_properties.title, doc.core_properties.author = b.p["title"][:250], ""
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), b.p
