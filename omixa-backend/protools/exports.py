"""Codebook (data dictionary) and statistics-software exports. SPSS (.sav and the syntax bundle) is free;
Stata and the full codebook come with Omixa Pro (accounts/features.py).

  codebook_rows / codebook_xlsx  every column: short variable name, original question, type, codes and labels,
                                 range, answered / skipped
  stata_dta                      Stata .dta (also opens in SPSS: File > Open > Data, type Stata) with variable and
                                 value labels, answers coded 1..n
  spss_bundle                    a .zip with data.csv (coded) + import.sps: open the .sps in SPSS and press Run to
                                 get a ready dataset with variable labels and value labels
"""
from __future__ import annotations

import io
import re
import zipfile

import pandas as pd

from protools import describe as D


def short_name(label: str, used: set) -> str:
    """"How satisfied are you with X?" -> "how_satisfied_are_you" (Stata/SPSS-safe, unique, <= 30 chars)."""
    base = re.sub(r"[^A-Za-z0-9]+", "_", str(label)).strip("_").lower() or "var"
    if base[0].isdigit():
        base = "v_" + base
    base = base[:30].rstrip("_")
    name, i = base, 2
    while name in used:
        suffix = f"_{i}"
        name = base[:30 - len(suffix)] + suffix
        i += 1
    used.add(name)
    return name


def plan(df: pd.DataFrame) -> list[dict]:
    used: set = set()
    out = []
    for v in D.describe(df):
        item = {"var": short_name(v.name, used), "label": v.name, "kind": v.kind, "answered": v.valid,
                "skipped": v.missing, "skipped_pct": v.missing_pct, "codes": {}, "range": "", "values": ""}
        if v.kind in ("categorical", "likert") and v.codes:
            item["codes"] = dict(sorted(v.codes.items(), key=lambda kv: kv[1]))
            item["values"] = "; ".join(f"{c} = {lab}" for lab, c in item["codes"].items())
        if v.stats:
            item["range"] = f"{v.stats.get('min')} to {v.stats.get('max')}"
        out.append(item)
    return out


KIND_WORDS = {"categorical": "Category (coded)", "likert": "Rating scale (coded, ordered)", "numeric": "Number",
              "date": "Date", "text": "Free text", "identifier": "ID / contact (not analysed)"}


def codebook_rows(df: pd.DataFrame) -> list[list]:
    return [[p["var"], p["label"], KIND_WORDS.get(p["kind"], p["kind"]), p["values"] or p["range"] or "—",
             p["answered"], p["skipped"], p["skipped_pct"]] for p in plan(df)]


CODEBOOK_COLUMNS = ["Variable", "Question / column", "Type", "Codes or range", "Answered", "Skipped", "Skipped (%)"]


def codebook_xlsx(df: pd.DataFrame, dataset_name: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Codebook"
    ws.append([f"Codebook for {dataset_name} ({len(df)} rows), made by Omixa"])
    ws["A1"].font = Font(bold=True, size=13, color="381593")
    ws.append([])
    ws.append(CODEBOOK_COLUMNS)
    for c in ws[3]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="381593")
    for row in codebook_rows(df):
        ws.append(row)
    for col, w in zip("ABCDEFG", (24, 44, 26, 60, 11, 10, 12)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=4):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A4"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def coded_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    p = plan(df)
    out = pd.DataFrame(index=df.index)
    for item, col in zip(p, df.columns):
        series = df[col]
        if item["kind"] in ("categorical", "likert") and item["codes"]:
            lookup = {k.lower(): v for k, v in item["codes"].items()}
            alias = {a: b for a, b in D.LIKERT_ALIASES.items()}

            def code(x, lookup=lookup, alias=alias):
                if D._blank(x):
                    return None
                s = str(x).strip()
                return lookup.get(s.lower(), lookup.get(alias.get(s.lower(), "").lower()))
            out[item["var"]] = pd.to_numeric(series.map(code), errors="coerce")
        elif item["kind"] == "numeric":
            out[item["var"]] = pd.to_numeric(series.map(D._num), errors="coerce")
        else:
            out[item["var"]] = series.map(lambda x: "" if D._blank(x) else str(x)[:244])
    return out, p


def stata_dta(df: pd.DataFrame) -> bytes:
    coded, p = coded_frame(df)
    value_labels = {it["var"]: {int(c): str(lab)[:80] for lab, c in it["codes"].items()} for it in p if it["codes"]}
    var_labels = {it["var"]: str(it["label"])[:80] for it in p}
    buf = io.BytesIO()
    coded.to_stata(buf, write_index=False, variable_labels=var_labels, value_labels=value_labels, version=118)
    return buf.getvalue()


def spss_sav(df: pd.DataFrame, dataset_name: str) -> bytes:
    """A real SPSS .sav file (free): coded answers with value labels, question text as variable labels,
    measurement levels set. Uses the same writer as Omixa Forms (questionnaires/spss.py)."""
    from questionnaires import spss
    coded, p = coded_frame(df)
    rows = coded.astype(object).where(coded.notna(), None).to_dict("records")
    vs = []
    for it in p:
        var = it["var"]
        get = (lambda var: lambda r: r.get(var))(var)
        if it["kind"] in ("categorical", "likert") and it["codes"]:
            vs.append(spss.Var(var, it["label"], fmt=(spss.FMT_F, 3, 0), labels={int(c): str(lab) for lab, c in it["codes"].items()},
                               measure=spss.ORDINAL if it["kind"] == "likert" else spss.NOMINAL, value=get))
        elif it["kind"] == "numeric":
            vs.append(spss.Var(var, it["label"], fmt=(spss.FMT_F, 12, 2), measure=spss.SCALE, value=get))
        else:
            vs.append(spss.Var(var, it["label"], width=spss.MAX_STR, value=lambda r, get=get: get(r) or None))
    return spss.write_variables(dataset_name, vs, rows)


def _sps_quote(s: str) -> str:
    return "'" + str(s).replace("'", "''")[:250] + "'"


def spss_syntax(p: list[dict], csv_name: str = "data.csv") -> str:
    fmt = []
    for it in p:
        if it["kind"] in ("categorical", "likert", "numeric"):
            fmt.append(f"  {it['var']} F8.2")
        else:
            fmt.append(f"  {it['var']} A255")
    lines = [
        "* Omixa: open this file in SPSS and press Run > All.",
        "* Keep data.csv in the same folder as this file, or change the path below.",
        "GET DATA /TYPE=TXT",
        f"  /FILE='{csv_name}'",
        "  /ENCODING='UTF8'",
        "  /DELIMITERS=','",
        "  /QUALIFIER='\"'",
        "  /ARRANGEMENT=DELIMITED",
        "  /FIRSTCASE=2",
        "  /VARIABLES=",
        *fmt,
        ".",
        "VARIABLE LABELS",
        *[f"  {it['var']} {_sps_quote(it['label'])}" for it in p],
        ".",
    ]
    vl = [it for it in p if it["codes"]]
    if vl:
        lines.append("VALUE LABELS")
        for i, it in enumerate(vl):
            pairs = " ".join(f"{c} {_sps_quote(lab)}" for lab, c in it["codes"].items())
            lines.append(f"  {'/' if i else ''}{it['var']} {pairs}")
        lines.append(".")
    lik = [it["var"] for it in p if it["kind"] == "likert"]
    if lik:
        lines.append("VARIABLE LEVEL " + " ".join(lik) + " (ORDINAL).")
    lines += ["EXECUTE.", "* Save it as an SPSS file:", "* SAVE OUTFILE='omixa_data.sav'."]
    return "\n".join(lines) + "\n"


def spss_bundle(df: pd.DataFrame, dataset_name: str) -> bytes:
    coded, p = coded_frame(df)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data.csv", coded.to_csv(index=False))
        z.writestr("import.sps", spss_syntax(p))
        z.writestr("codebook.xlsx", codebook_xlsx(df, dataset_name))
        z.writestr("README.txt", "Omixa export for SPSS\n\n1. Unzip this folder.\n2. Open import.sps in SPSS.\n"
                                 "3. Run > All. Your data opens with question labels and answer labels.\n"
                                 "4. To keep it as an SPSS file, run the SAVE line at the bottom.\n\n"
                                 "Stata users: download the .dta file from Omixa instead (SPSS can open it too).\n")
    return buf.getvalue()
