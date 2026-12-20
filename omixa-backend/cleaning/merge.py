"""Merge look-alike records (Omixa Pro): the same person entered twice, e.g. "Ada Obi" / "ada obi." with the same
e-mail, one row missing the phone.

Safe by design. Rows are grouped only by a STRONG identifier (e-mail or phone, compared case- and space-insensitively)
and merged only when, column by column, they agree after light normalisation or one of them is blank. The merged row
keeps the first row's spelling and fills its blanks from the others. Any real conflict (two different phone numbers
for one e-mail) means the group is NOT merged and is listed for review instead.
"""
from __future__ import annotations

import re

import pandas as pd

from cleaning import profiling

_STRONG = {"email", "mail", "phone", "mobile", "tel", "telephone", "gsm", "cell"}


def _norm(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    s = str(v).strip().lower()
    s = re.sub(r"[\s.,;:]+$", "", s)
    return re.sub(r"\s+", " ", s)


def _key(v, col) -> str:
    s = _norm(v)
    if any(t in str(col).lower() for t in ("phone", "mobile", "tel", "gsm", "cell")):
        d = re.sub(r"\D", "", s)
        return d[-10:] if len(d) >= 7 else ""
    return s


def handle_near_duplicate_merge(df: pd.DataFrame, details: dict) -> tuple[pd.DataFrame, int]:
    strong = [c for c in df.columns if set(profiling.name_tokens(str(c))) & _STRONG]
    merged_groups, conflicts, drop = [], [], set()
    for col in strong:
        keys = df[col].map(lambda v: _key(v, col))
        for k, idx in keys[keys != ""].groupby(keys[keys != ""]).groups.items():
            rows = [i for i in idx if i not in drop]
            if len(rows) < 2:
                continue
            base = rows[0]
            ok = True
            fill = {}
            for c in df.columns:
                vals = {_norm(df.at[i, c]) for i in rows} - {""}
                if c in strong and c == col:
                    continue
                if len(vals) > 1:
                    ok = False
                    break
                if vals and _norm(df.at[base, c]) == "":
                    fill[c] = next(df.at[i, c] for i in rows if _norm(df.at[i, c]) != "")
            if not ok:
                conflicts.append({"column": str(col), "rows": [int(i) + 2 for i in rows]})
                continue
            for c, v in fill.items():
                df.at[base, c] = v
            drop.update(rows[1:])
            merged_groups.append({"column": str(col), "kept_row": int(base) + 2, "merged_rows": [int(i) + 2 for i in rows[1:]],
                                  "filled": [str(c) for c in fill]})
    if drop:
        df = df.drop(index=sorted(drop))
    details["near_duplicate_merge"] = {"merged_groups": merged_groups, "rows_removed": len(drop),
                                       "not_merged_conflicts": conflicts[:50]}
    return df, len(drop)
