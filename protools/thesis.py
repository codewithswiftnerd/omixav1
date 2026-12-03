"""Thesis pack (Omixa Pro): the descriptive "Chapter 4" tables and charts a student builds by hand, from a cleaned file.

Output: a Word document with
  - Table 4.1  Demographic characteristics of respondents (frequency and percent)
  - one frequency table (and bar chart) per question
  - a Likert summary table with mean, standard deviation and decision (midpoint rule, stated in the file)
  - descriptive statistics for number columns
  - a missing-answers table
and a one-sentence plain note under each table, written from the exact numbers (nothing is generated or guessed).

Descriptive statistics only: no hypothesis tests, so it never claims to "do the analysis" for anyone.
"""
from __future__ import annotations

import datetime as _dt
import io

import pandas as pd

from protools import describe as D

BRAND = "#381593"
BRAND_2 = "#a554f7"


# ------------------------------------------------------------------ the tables, as data (preview + Word share this)
def build_tables(df: pd.DataFrame) -> list[dict]:
    vars_ = D.describe(df)
    who = D.respondent_word(df)
    tables = []
    # 4.1 demographics
    demo_rows = []
    for v in vars_:
        if not v.demographic:
            continue
        rows = v.freq
        if v.kind == "numeric" and D._name_has(v.name, ("age",)):
            rows = D.age_bands(v, df[v.name])
        elif v.kind not in ("categorical", "likert"):
            continue
        for i, (val, c, p) in enumerate(rows):
            demo_rows.append([v.name if i == 0 else "", val, c, p])
    if demo_rows:
        tables.append({"key": "demographics", "title": f"Demographic characteristics of {who}",
                       "columns": ["Variable", "Category", "Frequency", "Percent (%)"], "rows": demo_rows,
                       "note": _demo_note(vars_, df, who), "chart": None})
    # one frequency table per question
    for v in vars_:
        if v.demographic or v.kind not in ("categorical", "likert"):
            continue
        rows = [[val, c, p] for val, c, p in v.freq] + [["Total", v.valid, 100.0]]
        tables.append({"key": f"freq:{v.name}", "title": f"Responses to “{v.name}”",
                       "columns": ["Response", "Frequency", "Percent (%)"], "rows": rows,
                       "note": _cat_note(v, who), "chart": [(val, c) for val, c, _ in v.freq[:10]]})
    # Likert summary
    lik = [v for v in vars_ if v.kind == "likert"]
    if lik:
        scale = max((v.scale for v in lik), key=len)
        short = ["".join(w[0] for w in lab.split()).upper() for lab in scale]
        cols = ["Item"] + short + ["Mean", "Std. dev", "Decision"]
        rows = []
        for v in lik:
            counts = {lab: c for lab, c, _ in v.freq}
            rows.append([v.name] + [counts.get(s, 0) for s in scale] +
                        [v.stats.get("mean"), v.stats.get("sd"), D.likert_decision(v.stats.get("mean", 0), len(v.scale))])
        tables.append({"key": "likert", "title": "Summary of responses on the rating-scale items",
                       "columns": cols, "rows": rows, "chart": None,
                       "legend": ", ".join(f"{a} = {b}" for a, b in zip(short, scale)),
                       "note": f"Decision rule: an item is “Agreed” when its mean is at least the midpoint of the scale "
                               f"({(len(scale) + 1) / 2:.1f} on a {len(scale)}-point scale)." + _lik_note(lik)})
    # numeric descriptives
    nums = [v for v in vars_ if v.kind == "numeric"]
    if nums:
        rows = [[v.name, v.stats["n"], v.stats["mean"], v.stats["sd"], v.stats["min"], v.stats["median"], v.stats["max"]] for v in nums]
        tables.append({"key": "numeric", "title": "Descriptive statistics of number variables",
                       "columns": ["Variable", "N", "Mean", "Std. dev", "Min", "Median", "Max"], "rows": rows, "chart": None,
                       "note": " ".join(f"The average {v.name} was {v.stats['mean']} (SD {v.stats['sd']})." for v in nums[:3])})
    # missing answers
    miss = [v for v in vars_ if v.kind != "identifier"]
    if miss:
        rows = [[v.name, v.valid, v.missing, v.missing_pct] for v in miss]
        worst = max(miss, key=lambda v: v.missing)
        tables.append({"key": "missing", "title": "Answered and skipped questions", "chart": None,
                       "columns": ["Question / column", "Answered", "Skipped", "Skipped (%)"], "rows": rows,
                       "note": ("Every question was answered by everyone." if worst.missing == 0 else
                                f"“{worst.name}” was skipped most often ({worst.missing} of {worst.n}, {worst.missing_pct}%).")})
    for i, t in enumerate(tables, 1):
        t["number"] = f"4.{i}"
    return tables


def _demo_note(vars_, df, who) -> str:
    parts = []
    for v in vars_:
        if v.demographic and v.kind in ("categorical",) and v.freq:
            val, c, p = v.freq[0]
            parts.append(f"The largest group by {v.name.lower()} was “{val}” ({c} {who}, {p}%).")
        if len(parts) >= 3:
            break
    return " ".join(parts)


def _cat_note(v, who) -> str:
    if not v.freq:
        return ""
    ranked = sorted(v.freq, key=lambda x: -x[1])
    val, c, p = ranked[0]
    note = f"The most common response was “{val}” ({c} {who}, {p}%)."
    if v.kind == "likert":
        agree = sum(pc for lab, _, pc in v.freq if "agree" in lab.lower() and "disagree" not in lab.lower())
        if agree:
            note += f" In total, {round(agree, 1)}% agreed (Agree or Strongly Agree)."
    elif len(ranked) > 1:
        val2, c2, p2 = ranked[-1]
        note += f" The least common was “{val2}” ({p2}%)."
    return note


def _lik_note(lik) -> str:
    top = max(lik, key=lambda v: v.stats.get("mean", 0))
    low = min(lik, key=lambda v: v.stats.get("mean", 0))
    if top is low:
        return f" “{top.name}” had a mean of {top.stats.get('mean')}."
    return (f" The highest-rated item was “{top.name}” (mean {top.stats.get('mean')}); the lowest was "
            f"“{low.name}” (mean {low.stats.get('mean')}).")


def preview(df: pd.DataFrame) -> dict:
    """Free preview: the FIRST table in full, the rest by title only (shown blurred in the app)."""
    tables = build_tables(df)
    if not tables:
        return {"available": False, "reason": "This file has no answer-style columns to summarise."}
    first = tables[0]
    return {"available": True, "rows": len(df), "first": first,
            "locked": [{"number": t["number"], "title": t["title"]} for t in tables[1:]],
            "charts": sum(1 for t in tables if t.get("chart")), "tables": len(tables)}


# ------------------------------------------------------------------ Word document
def _chart_png(pairs) -> bytes:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [str(a)[:22] for a, _ in pairs]
    values = [b for _, b in pairs]
    fig, ax = plt.subplots(figsize=(6.2, 2.9), dpi=150)
    bars = ax.barh(labels[::-1], values[::-1], color=BRAND)
    ax.bar_label(bars, padding=3, fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.tick_params(labelsize=8)
    ax.set_xlabel("Number of respondents", fontsize=8)
    ax.xaxis.get_major_locator().set_params(integer=True)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def build_docx(df: pd.DataFrame, dataset_name: str) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor, Inches

    tables = build_tables(df)
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11)
    h = doc.add_heading("Data summary pack", level=0)
    p = doc.add_paragraph()
    p.add_run(f"Dataset: {dataset_name}\n").bold = True
    p.add_run(f"{len(df)} {D.respondent_word(df)} · {len(df.columns)} columns · prepared by Omixa on "
              f"{_dt.date.today():%d %B %Y}")
    doc.add_paragraph("All figures are counted from the cleaned data. Percentages are of those who answered each "
                      "question. This pack gives descriptive statistics only (frequencies, percentages, means); it does "
                      "not test hypotheses.").italic = True
    for t in tables:
        doc.add_paragraph()
        cap = doc.add_paragraph()
        r = cap.add_run(f"Table {t['number']}: {t['title']}")
        r.bold = True
        r.font.color.rgb = RGBColor(0x38, 0x15, 0x93)
        table = doc.add_table(rows=1, cols=len(t["columns"]))
        table.style = "Table Grid"
        for i, c in enumerate(t["columns"]):
            cell = table.rows[0].cells[i]
            cell.text = str(c)
            for run in cell.paragraphs[0].runs:
                run.bold = True
        for row in t["rows"]:
            cells = table.add_row().cells
            for i, val in enumerate(row):
                cells[i].text = "" if val is None else str(val)
                if isinstance(val, (int, float)):
                    cells[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        if len(t["columns"]) > 5:
            table.autofit = False
            rest = len(t["columns"]) - 1
            widths = ([Inches(2.2)] + [Inches(0.5)] * (rest - 3) + [Inches(0.6), Inches(0.7), Inches(0.85)]) if t["key"] == "likert" \
                else [Inches(2.2)] + [Inches(4.3 / rest)] * rest
            for i, w in enumerate(widths[:len(t["columns"])]):
                table.columns[i].width = w
                for cell in table.columns[i].cells:
                    cell.width = w
        src = doc.add_paragraph((f"Key: {t['legend']}. " if t.get("legend") else "") +
                                f"Source: field survey data, cleaned with Omixa ({_dt.date.today().year}).")
        src.runs[0].italic = True
        src.runs[0].font.size = Pt(9)
        if t.get("note"):
            doc.add_paragraph(t["note"])
        if t.get("chart"):
            doc.add_picture(io.BytesIO(_chart_png(t["chart"])), width=Inches(6))
            fig = doc.add_paragraph(f"Figure {t['number']}: {t['title']}")
            fig.runs[0].italic = True
            fig.runs[0].font.size = Pt(9)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
