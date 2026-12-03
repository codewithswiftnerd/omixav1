"""
Data preview for the cleaning workspace (read-only: nothing here edits, deletes or converts a value).

GET /api/preview/<job_id>?has_header=true&limit=200
    -> {
      "job_id", "row_count", "column_count", "has_header",
      "columns": [{"name", "type", "counts": {"missing": n, "invalid": n, ...}}],
      "totals": {"missing": n, "invalid": n, "suspicious": n, "unclear": n, "inconsistent": n, "duplicate": n},
      "rows": [{"n": sheet_row, "v": [cell, ...], "f": {"<col index>": [kind, reason]}, "dup": sheet_row|null}],
      "shown": {"first": n, "flagged": n, "flagged_total": n}
    }

Every flag comes from the same classifier the report and /api/validate use (cleaning/validation.py), so the
highlighted cells always agree with the counts on screen. Duplicate rows use pandas' exact-row comparison, the
same rule the "Remove duplicates" step applies. The rows returned are the first `limit` rows plus rows with a
problem further down (up to MAX_FLAGGED), so "show only rows with problems" covers the whole file for normal sizes.
"""
import logging

import pandas as pd
from flask import Blueprint, jsonify, request

from config import Config
from processing.pipeline import DatasetTooLargeError, read_source
from utils.file_handler import find_source_file, job_owner_hash, is_valid_job_id, maybe_sweep
from utils.session import owns
from cleaning import validation as V

preview_bp = Blueprint("preview", __name__)

INLINE_MAX_CELLS = 500_000
MAX_FIRST = 500
MAX_FLAGGED = 1500
CELL_CHARS = 120
KINDS = ("missing", "invalid", "suspicious", "unclear", "inconsistent", "duplicate")
_NOT_FOUND = {"error": "Unknown or expired job_id, or no uploaded file found"}


def _kind(category, code):
    if code in ("inconsistent_label", "label_variant"):
        return "inconsistent"
    return {V.MISSING: "missing", V.INVALID: "invalid", V.SUSPICIOUS: "suspicious", V.UNRESOLVED: "unclear"}.get(category)


def _cell(v):
    if V._is_blank(v):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v)
    return s if len(s) <= CELL_CHARS else s[:CELL_CHARS] + "…"


def build_preview(df: pd.DataFrame, *, has_header: bool = True, limit: int = 200) -> dict:
    header_offset = 2 if has_header else 1
    n = len(df)
    cols = list(df.columns)
    flags = {}            # position -> {col index: [kind, reason]}
    columns = []
    totals = {k: 0 for k in KINDS}
    for ci, name in enumerate(cols):
        res = V.classify_column(str(name), df[name])
        try:
            res = V.apply_row_countries(df, name, res)
        except Exception:   # the row-country check is a refinement; the preview never fails because of it
            pass
        bad = {}
        for value, (cat, code, why) in res["by_value"].items():
            kind = _kind(cat, code)
            if kind:
                bad[value] = (kind, why)
        counts = {}
        if bad:
            series = df[name].astype(object)
            for pos, v in enumerate(series.tolist()):
                key = None if V._is_blank(v) else v
                try:
                    hit = bad.get(key)
                except TypeError:
                    hit = None
                if hit:
                    flags.setdefault(pos, {})[str(ci)] = [hit[0], hit[1]]
                    counts[hit[0]] = counts.get(hit[0], 0) + 1
        for k, c in counts.items():
            totals[k] += c
        columns.append({"name": str(name), "type": res["type_info"].get("type"), "counts": counts})

    # exact repeated rows: every later copy points at the first one
    dup_of = {}
    try:
        keyed = df.astype(str)
        dmask = keyed.duplicated(keep="first")
        if dmask.any():
            first = {}
            for pos, row in enumerate(keyed.itertuples(index=False, name=None)):
                if row in first:
                    dup_of[pos] = first[row] + header_offset
                else:
                    first[row] = pos
    except Exception:
        logging.getLogger("omixa.preview").exception("duplicate scan failed")
    totals["duplicate"] = len(dup_of)

    limit = max(1, min(int(limit), MAX_FIRST))
    first_rows = list(range(min(limit, n)))
    flagged_after = [p for p in sorted(set(flags) | set(dup_of)) if p >= limit]
    flagged_total = len(set(flags) | set(dup_of))
    order = first_rows + flagged_after[:MAX_FLAGGED]
    values = df.astype(object)
    rows = []
    for pos in order:
        rec = values.iloc[pos].tolist()
        rows.append({"n": pos + header_offset, "v": [_cell(v) for v in rec], "f": flags.get(pos, {}), "dup": dup_of.get(pos)})
    return {
        "row_count": n, "column_count": len(cols), "has_header": has_header,
        "columns": columns, "totals": totals, "rows": rows,
        "shown": {"first": len(first_rows), "flagged": len(flagged_after[:MAX_FLAGGED]), "flagged_total": flagged_total},
    }


@preview_bp.get("/<job_id>")
def preview(job_id):
    maybe_sweep()
    if not is_valid_job_id(job_id):
        return jsonify(_NOT_FOUND), 404
    source_path = find_source_file(job_id)
    if not source_path or not owns(job_owner_hash(job_id)):
        return jsonify(_NOT_FOUND), 404
    has_header = request.args.get("has_header", "true").strip().lower() != "false"
    try:
        limit = int(request.args.get("limit", 200))
    except ValueError:
        return jsonify({"error": "'limit' must be a number"}), 400
    cap = INLINE_MAX_CELLS if Config.PROCESSING_MODE == "queue" else int(getattr(Config, "MAX_CELLS", 0) or 0)
    try:
        df = read_source(source_path, has_header=has_header, max_cells=cap)
    except DatasetTooLargeError:
        return jsonify({"error": "This file is too large to preview here. Its checks are still in the report.",
                        "too_large": True}), 422
    except Exception:
        logging.exception("Could not read source file for preview of job %s", job_id)
        return jsonify({"error": "Could not read this file to preview it."}), 422
    out = build_preview(df, has_header=has_header, limit=limit)
    out["job_id"] = job_id
    return jsonify(out), 200
