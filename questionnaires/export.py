"""Responses -> rows for CSV / Excel. One column per question (one per statement for Likert grids).
Headers are the question titles or the variable names (Q1, Q2, ...). Text that a spreadsheet would treat as a
formula is prefixed with ' so opening an export can never run anything."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from questionnaires import model

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _safe(v):
    if isinstance(v, str) and v.startswith(FORMULA_START):
        return "'" + v
    return v


def columns(questions: list[dict], use_vars: bool = False) -> list[tuple[str, dict, str | None]]:
    """[(header, question, likert_row_id_or_None)]"""
    out = []
    for q in questions:
        if q["type"] in model.NO_ANSWER:
            continue
        base = q["var"] if use_vars else (q["title"] or q["var"])
        if q["type"] == "likert":
            for i, r in enumerate(q.get("rows") or [], 1):
                out.append((f"{q['var']}_{i}" if use_vars else f"{base}: {r['label']}", q, r["id"]))
        else:
            out.append((base, q, None))
    seen, final = {}, []
    for h, q, r in out:                       # keep headers unique
        n = seen.get(h, 0)
        seen[h] = n + 1
        final.append((h if not n else f"{h} ({n + 1})", q, r))
    return final


def _cell(q, row_id, answers):
    v = answers.get(q["id"])
    if v is None:
        return ""
    if row_id is not None:
        labels = {o["id"]: o["label"] for o in q.get("options") or []}
        return labels.get(v.get(row_id), "") if isinstance(v, dict) else ""
    if q["type"] in ("number", "linear_scale", "rating"):
        return v
    return model.answer_label(q, v)


def rows(doc: dict, responses: list[dict], use_vars: bool = False, meta: bool = True):
    cols = columns(doc["questions"], use_vars)
    head = ["Response", "Submitted (UTC)", "Time taken (seconds)", "Device"] if meta else []
    yield head + [c[0] for c in cols]
    for n, r in enumerate(responses, 1):
        ans = r.get("answers") or {}
        front = []
        if meta:
            ts = datetime.fromtimestamp(r.get("submitted_at") or 0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            front = [n, ts, r.get("duration_s") if r.get("duration_s") is not None else "", r.get("device") or ""]
        yield front + [_safe(_cell(q, row_id, ans)) for _, q, row_id in cols]


def to_csv(doc, responses, use_vars=False, meta=True, bom=True) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    for row in rows(doc, responses, use_vars, meta):
        w.writerow(row)
    return (("\ufeff" if bom else "") + buf.getvalue()).encode("utf-8")      # BOM so Excel reads accents and naira signs


def to_xlsx(doc, responses, use_vars=False) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Responses"
    for row in rows(doc, responses, use_vars):
        ws.append(row)
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"
    for col in ws.columns:
        width = max((len(str(c.value or "")) for c in list(col)[:200]), default=8)
        ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 50)
    book = wb.create_sheet("Questions")      # a simple codebook: variable, question, type, answer codes
    book.append(["Variable", "Question", "Type", "Required", "Answer codes"])
    for c in book[1]:
        c.font = Font(bold=True)
    for q in doc["questions"]:
        if q["type"] in model.NO_ANSWER:
            continue
        codes = "; ".join(f"{o['code']} = {o['label']}" for o in q.get("options") or [])
        if q["type"] == "yes_no":
            codes = "1 = Yes; 0 = No"
        if q.get("other") and q["type"] == "single_choice":
            codes += f"; {max([99] + [o['code'] + 1 for o in q.get('options') or []])} = Other (typed answer in {q['var']}_other)"
        if q["type"] == "multi_choice":
            codes = "One column per option (" + ", ".join(f"{q['var']}_{o['code']} = {o['label']}" for o in q.get("options") or []) + "): 1 = picked, 0 = not picked"
        if q["type"] == "likert":
            codes = "Rows: " + "; ".join(f"{q['var']}_{i} = {r['label']}" for i, r in enumerate(q.get("rows") or [], 1)) + ". Answers: " + codes
        book.append([q["var"], _safe(q["title"]), model.TYPES[q["type"]], "Yes" if q["required"] else "No", _safe(codes)])
    for letter, w in zip("ABCDE", (12, 60, 18, 10, 70)):
        book.column_dimensions[letter].width = w
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def summary(doc: dict, responses: list[dict]) -> list[dict]:
    """Per-question counts for the Summary view (no charts library needed on the page)."""
    out = []
    for q in doc["questions"]:
        if q["type"] in model.NO_ANSWER:
            continue
        vals = [r.get("answers", {}).get(q["id"]) for r in responses]
        vals = [v for v in vals if v is not None]
        item = {"id": q["id"], "title": q["title"], "type": q["type"], "answered": len(vals)}
        t = q["type"]
        if t in ("single_choice", "dropdown", "multi_choice", "yes_no"):
            opts = [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}] if t == "yes_no" else (q.get("options") or [])
            counts = {o["id"]: 0 for o in opts}
            other = 0
            for v in vals:
                picked = v.get("selected", []) if isinstance(v, dict) and t == "multi_choice" else ([] if isinstance(v, dict) else [v])
                for p in picked:
                    if p in counts:
                        counts[p] += 1
                if isinstance(v, dict) and v.get("other"):
                    other += 1
            item["counts"] = [{"label": o["label"], "count": counts[o["id"]]} for o in opts]
            if q.get("other"):
                item["counts"].append({"label": "Other", "count": other})
        elif t in ("linear_scale", "rating", "number"):
            nums = [v for v in vals if isinstance(v, (int, float))]
            item["average"] = round(sum(nums) / len(nums), 2) if nums else None
            if t != "number":
                lo = q.get("min", 1) if t == "linear_scale" else 1
                item["counts"] = [{"label": str(i), "count": sum(1 for v in nums if v == i)} for i in range(lo, q["max"] + 1)]
            else:
                item["min"], item["max"] = (min(nums), max(nums)) if nums else (None, None)
        elif t == "likert":
            labels = q.get("options") or []
            item["rows"] = [{"label": r["label"], "counts": [sum(1 for v in vals if isinstance(v, dict) and v.get(r["id"]) == o["id"]) for o in labels]}
                            for r in q.get("rows") or []]
            item["columns"] = [o["label"] for o in labels]
        elif t == "ranking":
            labels = {o["id"]: o["label"] for o in q.get("options") or []}
            scores = {k: [] for k in labels}
            for v in vals:
                for pos, k in enumerate(v, 1):
                    if k in scores:
                        scores[k].append(pos)
            item["ranks"] = sorted(({"label": labels[k], "average_position": round(sum(p) / len(p), 2) if p else None}
                                    for k, p in scores.items()), key=lambda x: x["average_position"] or 999)
        else:
            item["recent"] = [str(v)[:300] for v in vals[-5:]][::-1]
        out.append(item)
    return out


def overview(responses: list[dict], tz_offset_min: int = 0, days: int = 30, now: float | None = None) -> dict:
    """Totals, the last 7 days, typical time to complete, devices, and responses per day (respondent-free numbers)."""
    import statistics
    from datetime import timedelta
    now = now or datetime.now(timezone.utc).timestamp()
    shift = -tz_offset_min * 60          # JS getTimezoneOffset(): minutes to ADD to local to get UTC
    durations = [r["duration_s"] for r in responses if isinstance(r.get("duration_s"), (int, float)) and r["duration_s"] > 0]
    devices = {}
    for r in responses:
        devices[r.get("device") or "unknown"] = devices.get(r.get("device") or "unknown", 0) + 1
    today = datetime.fromtimestamp(now + shift, tz=timezone.utc).date()
    first = today - timedelta(days=days - 1)
    per_day = {first + timedelta(days=i): 0 for i in range(days)}
    for r in responses:
        d = datetime.fromtimestamp((r.get("submitted_at") or 0) + shift, tz=timezone.utc).date()
        if d in per_day:
            per_day[d] += 1
    return {
        "total": len(responses),
        "last_7_days": sum(1 for r in responses if (r.get("submitted_at") or 0) >= now - 7 * 86400),
        "median_seconds": int(statistics.median(durations)) if durations else None,
        "devices": devices,
        "per_day": [{"date": d.isoformat(), "count": n} for d, n in per_day.items()],
    }


def filter_responses(doc: dict, responses: list[dict], qid: str | None, value: str | None) -> tuple[list[dict], str | None]:
    """Keep responses whose answer to one choice / yes-no question matches. -> (responses, readable description)."""
    if not qid or value is None:
        return responses, None
    q = next((x for x in doc["questions"] if x["id"] == qid), None)
    if not q or q["type"] not in ("single_choice", "dropdown", "multi_choice", "yes_no"):
        return responses, None
    rule = {"q": qid, "op": "includes" if q["type"] == "multi_choice" else "is", "value": value}
    kept = [r for r in responses if model._rule_true(rule, r.get("answers") or {})]
    if q["type"] == "yes_no":
        label = "Yes" if value == "yes" else "No"
    elif value == model.OTHER:
        label = "Other"
    else:
        label = next((o["label"] for o in q.get("options") or [] if o["id"] == value), value)
    return kept, f"{q['title'] or q['var']}: {label}"
