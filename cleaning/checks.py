"""
Quality checks (detectors).

Each check is a function `check(ctx) -> list[dict]` returning RAW findings:

    {"column": str | None, "issue": key, "affected": int, "population": int,
     "detail": str, "suggestion": str, ...optional extras}

They only *measure*. Severity, dimension, confidence, remediation class and the rest of
the finding model are attached afterwards from the rule registry (see
quality_report.enrich), so a check never decides how serious something is.

Nothing here mutates a dataframe.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from cleaning import casing, detectors, profiling
from cleaning import model as M

HIGH_MISSING_THRESHOLD = 70
CONSTANT_COLUMN_MAX_UNIQUE = 1
STALE_AFTER_DAYS = 365
_STALE_NAME_TOKENS = {"updated", "modified", "refreshed", "synced", "checked", "seen", "login", "activity"}


@dataclass
class CheckContext:
    df: pd.DataFrame
    profile: dict                       # profiling.profile_dataset(df)["columns"]
    now: pd.Timestamp
    provenance: dict = field(default_factory=dict)  # e.g. {"imputed": {"age": 3}}
    evaluated: set = field(default_factory=set)     # dimensions that had something to check
    # {column: bool numpy array}: cells a SAFE formatting fix would change (filled in by quality_report's dry runs)
    untidy: dict = field(default_factory=dict)
    _classified: dict = field(default_factory=dict, repr=False)
    _relations: Optional[dict] = field(default=None, repr=False)   # consistency.find_relationships, computed once

    @property
    def total_rows(self) -> int:
        return len(self.df)

    def classified(self, col) -> dict:
        """validation.classify_column for one column, computed once per report. The validity checks and the
        cell-level score all read the same classification, so they can never disagree about a cell."""
        key = str(col)
        if key not in self._classified:
            from cleaning import validation
            res = validation.classify_column(key, self.df[col], None)
            self._classified[key] = validation.apply_row_countries(self.df, col, res)
        return self._classified[key]

    def text_columns(self):
        return self.df.select_dtypes(include=["object", "string"]).columns

    def prof(self, col) -> profiling.ColumnProfile:
        return self.profile[str(col)]


def real_values(series: pd.Series) -> pd.Series:
    """Non-null values with placeholders ("N/A", "-", "Unknown") removed. A placeholder is a
    *missing* value (the completeness check reports it); counting it again as an invalid
    email / unrecognised gender / odd phone would double-penalise one defect."""
    values = series.dropna().astype(str)
    return values[~values.str.strip().str.lower().isin(detectors.missing_tokens())]


def _pct(n: int, d: int) -> float:
    return round((n / d) * 100, 2) if d else 0.0


# ------------------------------------------------------------------ completeness
def check_missing(ctx: CheckContext) -> list[dict]:
    out = []
    df, n = ctx.df, ctx.total_rows
    if len(df.columns):
        ctx.evaluated.add(M.COMPLETENESS)
    for col in df.columns:
        series = df[col]
        na = series.isna()
        placeholders = 0
        if not pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
            as_text = series.astype("string").str.strip().str.lower()
            placeholders = int((as_text.isin(detectors.missing_tokens()) & ~na).sum())
        missing = int(na.sum()) + placeholders
        if not missing:
            continue
        pct = _pct(missing, n)
        extra = f" ({placeholders} are placeholders such as 'N/A' or '-')" if placeholders else ""
        prof = ctx.prof(col)
        if pct > HIGH_MISSING_THRESHOLD:
            out.append({
                "column": col, "issue": "high_missingness", "affected": missing, "population": n,
                "detail": f"{pct}% missing ({missing} of {n} rows){extra}.",
                "suggestion": "Too sparse to fill reliably, this column is left untouched and "
                              "flagged for manual review rather than auto-filled.",
                "severity_floor": M.CRITICAL,
            })
        else:
            fill = "the column median" if pd.api.types.is_numeric_dtype(series) else '"Unknown"'
            held_back = profiling.never_impute(prof)
            out.append({
                "column": col, "issue": "missing_values", "affected": missing, "population": n,
                "detail": f"{pct}% missing ({missing} rows){extra}.",
                "suggestion": (
                    f"Leave blank: {prof.semantic_type} values cannot be guessed; source the real ones."
                    if held_back else f"The 'Fill gaps' rule would fill these with {fill}; that is "
                                      f"imputation, not recovery of the real value."
                ),
                "remediation_override": M.DO_NOT_MODIFY if held_back else None,
            })
    return out


# ------------------------------------------------------------------ uniqueness
def check_duplicate_rows(ctx: CheckContext) -> list[dict]:
    df, n = ctx.df, ctx.total_rows
    if n >= 2 and len(df.columns):
        ctx.evaluated.add(M.UNIQUENESS)
    dup = int(df.duplicated(keep="first").sum()) if n and len(df.columns) else 0
    if not dup:
        return []
    pct = _pct(dup, n)
    has_identifier = any(p.is_identifier for p in ctx.profile.values())
    # Identical rows are only *probably* the same record. With very few columns, or when
    # most of the file repeats, identical rows are often legitimate (two identical
    # purchases) so the decision moves to the user.
    confident_duplicates = (len(df.columns) >= 3 or has_identifier) and pct <= 50
    return [{
        "column": None, "issue": "duplicate_rows", "affected": dup, "population": n, "unit": "row",
        "detail": f"{dup} exact duplicate rows ({pct}% of the file).",
        "suggestion": "The 'Remove duplicates' rule drops these, keeping the first occurrence."
                      if confident_duplicates else
                      "Identical rows may be genuine repeats (few columns or a mostly repeated file); "
                      "confirm before removing.",
        "remediation_override": None if confident_duplicates else M.REQUIRES_REVIEW,
        "fix_confidence": 0.95 if confident_duplicates else 0.6,
    }]


def record_id_columns(profile: dict) -> list:
    """Columns the profiler is confident identify a record (customer_id, order no ...). Contact columns such as
    phone are NOT record ids here: they are the evidence that two rows are one person."""
    from cleaning import profiling
    return [c for c, p in profile.items() if p.semantic_type == profiling.IDENTIFIER and p.confidence >= 0.6]


def _repeats_under_new_id_finding(ctx: CheckContext) -> list[dict]:
    """Same record entered again under a new identifier (see duplicates.repeats_under_new_id). Review only."""
    from cleaning import duplicates
    ids = record_id_columns(ctx.profile)
    groups = duplicates.repeats_under_new_id(ctx.df, ids)
    if not groups:
        return []
    rows = sum(len(g) for g in groups)
    id_col = next((c for c in ids if c in ctx.df.columns), None)
    return [{
        "column": id_col, "issue": "possible_duplicate_records", "affected": rows, "population": ctx.total_rows,
        "unit": "row",
        "detail": f"{rows} row(s) in {len(groups)} group(s) repeat another row on every column except the record "
                  f"ID '{id_col}' (same e-mail/phone and details, different ID).",
        "suggestion": "Not auto-fixed: the IDs differ, so these may be one person entered twice. Review them, "
                      "then remove the repeats if you agree.",
    }]


def check_possible_duplicate_records(ctx: CheckContext) -> list[dict]:
    df, n = ctx.df, ctx.total_rows
    if n < 2 or len(df.columns) < 2 or len(df.columns) > 40 or n > 50000:
        return []
    exact = df.duplicated(keep=False)
    best_col, best = None, 0
    from cleaning import detectors
    for col in df.columns:
        if detectors.is_identifier_column(str(col), df[col]) or detectors.is_unique_record_key(df[col]):
            continue  # an identifier that differs means a different record, not a near-duplicate
        others = [c for c in df.columns if c != col]
        near = df.duplicated(subset=others, keep=False)
        cand = int((near & ~exact).sum())
        if cand > best:
            best_col, best = col, cand
    if not best:
        return _repeats_under_new_id_finding(ctx)
    return [{
        "column": best_col, "issue": "possible_duplicate_records", "affected": best, "population": n, "unit": "row",
        "detail": f"{best} row(s) match another row on every column except '{best_col}'.",
        "suggestion": "Not auto-fixed, these look like possible duplicate records; review "
                      "before deciding whether to merge or remove them.",
    }]


def check_duplicate_identifiers(ctx: CheckContext) -> list[dict]:
    """A column that is *supposed* to identify a record (id, uuid, ...) repeating while
    the rows differ means two different records are claiming the same identity."""
    out = []
    df, n = ctx.df, ctx.total_rows
    if n < 2:
        return out
    exact = df.duplicated(keep=False)
    for col in df.columns:
        tokens = set(profiling.name_tokens(col))
        if not (tokens & {"id", "uuid", "guid", "key"}) or tokens & {"phone", "zip", "postal"}:
            continue
        prof = ctx.prof(col)
        if not (prof.is_identifier and prof.confidence >= profiling.CONFIDENT):
            continue
        s = df[col]
        dup = s.notna() & s.duplicated(keep="first")
        # rows that merely repeat an identical row are the exact-duplicate rule's business
        conflicting = int((dup & ~exact).sum())
        if conflicting:
            out.append({
                "column": col, "issue": "duplicate_identifier_values", "affected": conflicting,
                "population": int(s.notna().sum()), "unit": "row",
                "detail": f"{conflicting} row(s) reuse an identifier already held by a different record.",
                "suggestion": "Not auto-fixed: decide which record is right, or whether the identifier "
                              "should be reissued.",
                "sample_values": [str(v) for v in s[dup & ~exact].astype(str).unique()[:5]],
            })
    # Identifiers the name-based test above does not recognise ("Emp No", "Invoice Ref", "SKU"): only columns whose
    # values also behave like an identifier (see duplicates.inferred_identifier_columns). A grouping key that is
    # meant to repeat is never reported.
    from cleaning import duplicates as _dup
    reported = {o["column"] for o in out}
    for col in _dup.inferred_identifier_columns(df):
        if col in reported:
            continue
        s = df[col]
        dup = s.notna() & s.duplicated(keep="first")
        conflicting = int((dup & ~exact).sum())
        if conflicting:
            out.append({
                "column": col, "issue": "duplicate_identifier_values", "affected": conflicting,
                "population": int(s.notna().sum()), "unit": "row",
                "detail": f"{conflicting} row(s) reuse a value of '{col}' that another, different record already "
                          f"has. Almost every other value in the column is unique, so it behaves as an identifier.",
                "suggestion": "Not auto-fixed: these may be one record entered twice with small differences, or two "
                              "different records that were given the same identifier. Review them.",
                "sample_values": [str(v) for v in s[dup & ~exact].astype(str).unique()[:5]],
            })
    return out


# ------------------------------------------------------------------ consistency
def check_whitespace(ctx: CheckContext) -> list[dict]:
    out = []
    n = ctx.total_rows
    cols = ctx.text_columns()
    if len(cols):
        ctx.evaluated.add(M.CONSISTENCY)
    for col in cols:
        original = ctx.df[col].astype("string")
        cleaned = original.str.strip().str.replace(r"\s+", " ", regex=True)
        diff = int(((original != cleaned) & original.notna()).sum())
        if diff:
            out.append({
                "column": col, "issue": "whitespace", "affected": diff, "population": n,
                "detail": f"{diff} values have extra or trailing whitespace.",
                "suggestion": "The 'Fix formatting' rule trims and collapses this automatically.",
            })
    return out


def check_inconsistent_categories(ctx: CheckContext) -> list[dict]:
    out = []
    n = ctx.total_rows
    for col in ctx.text_columns():
        prof = ctx.prof(col)
        if profiling.never_impute(prof) or prof.semantic_type in (profiling.FREE_TEXT, profiling.PERSON_NAME):
            continue
        values = ctx.df[col].dropna().astype(str)
        nunique = casing.distinct_labels(values.unique())   # labels, not spellings: keep in step with the fixer
        if nunique < 2 or nunique > 50 or nunique > n * 0.5:
            continue
        counts = values.value_counts()
        groups: dict[str, list[str]] = {}
        for v in counts.index:
            groups.setdefault(casing.variant_key(v), []).append(v)
        variants = [g for g in groups.values() if len(g) > 1]
        if not variants:
            continue
        affected = 0
        for g in variants:
            canonical = casing.canonical_variant(g, counts)
            affected += int(sum(counts[v] for v in g if v != canonical))
        examples = ", ".join(sorted(variants[0])[:3])
        out.append({
            "column": col, "issue": "inconsistent_categories", "affected": affected, "population": n,
            "detail": f"{len(variants)} value(s) appear under multiple spellings/casings, e.g. {examples}.",
            "suggestion": "The 'Standardize categories' rule merges case/spacing variants into the "
                          "spelling already used most often. Different labels for the same thing "
                          "(NY vs New York) are not merged.",
            "sample_values": sorted(variants[0])[:5],
        })
    return out


def check_mixed_types(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.text_columns():
        prof = ctx.prof(col)
        # codes like "123" next to "A45" are normal for identifiers/phones/emails/dates
        if prof.semantic_type in (profiling.IDENTIFIER, profiling.PHONE, profiling.EMAIL,
                                  profiling.DATE, profiling.DATETIME) and prof.confidence >= 0.6:
            continue
        values = real_values(ctx.df[col])
        if len(values) < 10:
            continue
        parses = values.map(detectors.strip_numeric_noise).map(detectors.try_parse_float).notna()
        ratio = parses.mean()
        if 0.05 < ratio < 0.95:
            numeric_n = int(parses.sum())
            minority = min(numeric_n, len(values) - numeric_n)
            out.append({
                "column": col, "issue": "mixed_data_types", "affected": minority, "population": len(values),
                "detail": f"{numeric_n} of {len(values)} non-empty values look numeric; the rest look like text.",
                "suggestion": "Not auto-fixed, confirm whether this column should be numeric before "
                              "relying on it for calculations.",
            })
    return out


# Codes the older, narrower detectors (invalid_email_format, impossible_date, ambiguous_date_format) already
# report, left out here so one bad value is never penalised twice.
_COVERED_ELSEWHERE = {"invalid_email_syntax", "impossible_date", "ambiguous_day_month",
                      # phone formats: covered by suspicious_phone_format
                      "unexpected_characters", "invalid_length", "invalid_length_ng", "invalid_ng_number",
                      "invalid_for_country", "needs_country"}


def _validation_findings(ctx: CheckContext, category: str, issue: str, what: str) -> list[dict]:
    from cleaning import validation
    out = []
    for col in ctx.df.columns:
        res = ctx.classified(col)
        hits, samples = 0, []
        for v, k in res["counts"].items():
            cat, code, _ = res["by_value"][v]
            if code == "negative_not_allowed" and res.get("default_age") and pd.api.types.is_numeric_dtype(ctx.df[col]):
                continue  # a negative age in a numeric column is reported once, by impossible_age
            if cat == category and code not in _COVERED_ELSEWHERE:
                hits += k
                if v is not None and len(samples) < 5:
                    samples.append(str(v))
        pop = sum(k for v, k in res["counts"].items() if v is not None)
        if hits and pop:
            info = res["type_info"]
            out.append({
                "column": col, "issue": issue, "affected": int(hits), "population": int(pop),
                "detail": f"{hits} value(s) {what} (column read as {info['type']}, {info['status'].replace('_', ' ')}).",
                "suggestion": "Not auto-fixed. Inspect the affected rows in the validation report, then correct, "
                              "replace, keep or remove each value yourself.",
                "sample_values": samples,
            })
    return out


def check_invalid_values(ctx: CheckContext) -> list[dict]:
    return _validation_findings(ctx, "invalid", "invalid_values", "break this column's data type or rules")


def check_unresolved_values(ctx: CheckContext) -> list[dict]:
    return _validation_findings(ctx, "unresolved", "unresolved_values",
                                "cannot be interpreted safely (e.g. 'free' in an amount, or a placeholder in notes)")


# validation "suspicious" codes reported elsewhere (casing/variants, e-mail typos, ids, amounts, years) are left out
_NOT_SUSPICIOUS_VALUES = {"label_variant", "inconsistent_label", "possible_misspelling", "padded_identifier",
                          "inconsistent_identifier_format",
                          "possible_domain_typo", "negative_amount", "implausible_year"}


def _codes_findings(ctx: CheckContext, codes, issue: str, what: str, suggestion, *, skip_numeric_age=False,
                    category=None) -> list[dict]:
    """Findings for cells whose validation CODE is in `codes` (the category alone is too broad)."""
    from cleaning import validation
    out = []
    for col in ctx.df.columns:
        res = ctx.classified(col)
        hits, samples, sugg = 0, [], {}
        for v, k in res["counts"].items():
            cat, code, why = res["by_value"][v]
            if (category and cat != category) or not codes(code):
                continue
            if skip_numeric_age and code == "implausible_age" and pd.api.types.is_numeric_dtype(ctx.df[col]):
                continue  # check_impossible_age already reports it for real numeric columns
            hits += k
            if v is not None and len(samples) < 5:
                samples.append(str(v))
                m = re.search(r"'([^']+)'", why or "")
                if m:
                    sugg[str(v)] = m.group(1)
        pop = sum(k for v, k in res["counts"].items() if v is not None)
        if hits and pop:
            out.append({"column": col, "issue": issue, "affected": int(hits), "population": int(pop),
                        "detail": f"{hits} value(s) {what}.", "suggestion": suggestion,
                        "sample_values": samples, "suggested_corrections": sugg})
    return out


def check_inconsistent_identifier_format(ctx: CheckContext) -> list[dict]:
    """Identifier columns that mix structures (ID-001, ID-002, 3, 6, 7). Report only: Omixa never invents a
    prefix or renumbers an identifier, so the finding recommends a column-specific rule instead."""
    out = _codes_findings(
        ctx, (lambda c: c == "inconsistent_identifier_format"), "inconsistent_identifier_format",
        "do not follow the column's most common identifier format",
        "Not changed. Agree one format for this column (for example ID-### with zero padding) and apply it as a "
        "column-specific rule; Omixa will not invent prefixes or renumber identifiers on its own.",
        category="suspicious")
    for f in out:
        shapes: dict = {}
        for v in ctx.df[f["column"]].dropna().astype(str):
            if v.strip() and not detectors.is_missing_token(v):
                shapes.setdefault(validation_identifier_shape(v), []).append(v)
        ranked = sorted(shapes.items(), key=lambda kv: -len(kv[1]))
        f["formats_found"] = [{"format": k, "count": len(v), "example": v[0]} for k, v in ranked[:6]]
    return out


def validation_identifier_shape(v) -> str:
    from cleaning import validation
    return validation.identifier_shape(v)


def check_suspicious_values(ctx: CheckContext) -> list[dict]:
    return _codes_findings(
        ctx, (lambda c: c not in _NOT_SUSPICIOUS_VALUES), "suspicious_values", "are well-formed but implausible for this column (warning, not an error)",
        "Not changed. Check the source; set allow_negative / allow_future_dates / a range for the column if the value is legitimate.",
        skip_numeric_age=True, category="suspicious")


def check_possible_misspellings(ctx: CheckContext) -> list[dict]:
    return _codes_findings(
        ctx, (lambda c: c == "possible_misspelling"), "possible_misspelling", "look like a misspelling of a more common value",
        "Suggested correction shown, never applied automatically. Approve it per value in the review step.")


# ------------------------------------------------------------------ validity
def check_outliers(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.df.select_dtypes(include="number").columns:
        prof = ctx.prof(col)
        if prof.semantic_type in (profiling.IDENTIFIER, profiling.PHONE) or prof.subtype == "age":
            continue  # identifiers have no 'typical range'; ages have their own hard-limit check
        s = ctx.df[col].dropna()
        if len(s) < 5 or s.nunique() <= 2:
            continue
        if len(s) < 10:
            # Too few rows for quartile fences (they would flag ordinary spread), but a GROSS outlier (900 beside
            # values near 70) is still visible: use the median absolute deviation with a deliberately high bar.
            med = s.median()
            mad = (s - med).abs().median()
            if mad == 0:
                continue
            spread = 10 * mad / 0.6745
            lo, hi = med - spread, med + spread
        else:
            q1, q3 = s.quantile(0.25), s.quantile(0.75)
            iqr = q3 - q1
            if iqr == 0:
                continue
            lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        outside = (s < lo) | (s > hi)
        n_total_out = int(outside.sum())
        if n_total_out:
            from cleaning import consistency
            explained = consistency.explained_cells(_relations(ctx)).get(str(col), set())
            if explained:
                outside = outside & ~s.index.isin(list(explained))
        n_out = int(outside.sum())
        if n_out:
            shared = n_total_out - n_out
            out.append({
                "column": col, "issue": "potential_outliers", "affected": n_out, "population": int(len(s)),
                "detail": f"{n_out} values fall outside the typical range ({round(lo, 2)} to {round(hi, 2)})."
                          + (f" {shared} more are reported once, under the related-columns finding that explains them."
                             if shared else ""),
                "suggestion": "Not auto-fixed, worth a manual look before trusting averages or totals "
                              "on this column. Unusual is not the same as wrong.",
            })
    return out


def check_constant_columns(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.df.columns:
        s = ctx.df[col].dropna()
        if len(s) and s.nunique() <= CONSTANT_COLUMN_MAX_UNIQUE:
            out.append({
                "column": col, "issue": "constant_column", "affected": int(len(s)), "population": ctx.total_rows,
                "detail": f'Every non-empty value is "{s.iloc[0]}".',
                "suggestion": "Not auto-fixed, this column may not be worth keeping.",
            })
    return out


def check_invalid_email(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.text_columns():
        if not detectors.is_email_column(str(col), ctx.df[col]):
            continue
        values = real_values(ctx.df[col])
        if values.empty:
            continue
        # Spaces around an otherwise valid address are a safe formatting fix (the whitespace finding), not a
        # malformed email: judge the trimmed value, and never offer a valid address for blanking.
        bad = values[~values.str.strip().str.match(detectors.EMAIL_RE)]
        if len(bad):
            out.append({
                "column": col, "issue": "invalid_email_format", "affected": int(len(bad)), "population": int(len(values)),
                "detail": f"{len(bad)} value(s) don't look like valid email addresses.",
                "suggestion": "Not auto-fixed, verify and correct these manually.",
                "sample_values": sorted(bad.unique().tolist())[:5],
            })
    return out


_E164_RE = re.compile(r"^\+\d{8,15}$")


_PLACEHOLDER_RUNS = ("1234567", "7654321", "0123456", "9876543")


def _placeholder_phone_mask(values: pd.Series) -> pd.Series:
    """True for numbers that look like filler rather than real lines: the same number appearing three or more
    times in one column, an obvious run (1234567), or a number made of one or two distinct digits. Judged on the
    digits alone, so 0801234567 and +234 801 234 567 count as the same number. A signal for review, never a fix."""
    digits = values.astype(str).str.replace(r"\D", "", regex=True)
    repeated = digits.map(digits.value_counts()) >= 3
    runs = digits.map(lambda d: any(r in d for r in _PLACEHOLDER_RUNS))
    flat = digits.map(lambda d: len(d) >= 7 and len(set(d)) <= 2)
    return (repeated | runs | flat) & (digits.str.len() > 0)


def check_suspicious_phone(ctx: CheckContext) -> list[dict]:
    """Offer the country-confirmed phone standardization for any phone column that is not
    already in international (+<digits>) form, not only for odd digit counts. The country is
    NEVER guessed: the resolution defaults to "Leave as is" and the user picks the region."""
    out = []
    for col in ctx.text_columns():
        if not detectors.is_phone_column(str(col)):
            continue
        values = real_values(ctx.df[col])
        if values.empty:
            continue
        digits = values.str.replace(r"\D", "", regex=True).str.len()
        odd_length = int(((digits < 7) | (digits > 15)).sum())
        not_intl = int((~values.astype(str).str.strip().str.match(_E164_RE)).sum())
        placeholders = int(_placeholder_phone_mask(values).sum())
        if placeholders and not not_intl:
            not_intl = placeholders
        if not_intl:
            detail = f"{not_intl} value(s) are not in international (+country code) format."
            if odd_length:
                detail += f" {odd_length} of them have an unusual number of digits for a phone number."
            if placeholders:
                detail += (f" {placeholders} look like placeholders (the same number repeated, or an obvious run "
                           "such as 1234567), not real phone numbers.")
            raw = {
                "column": col, "issue": "suspicious_phone_format",
                # Digit-count problems are scored exactly as before. A column whose numbers merely lack a
                # country code is an OFFER (advisory): it appears with its country picker but does not
                # change the quality score, because nothing is wrong with the numbers themselves.
                "affected": odd_length if odd_length else not_intl, "population": int(len(values)),
                "detail": detail,
                "suggestion": "Not auto-fixed: Omixa never guesses a country. Choose the country below to "
                              "standardize matching numbers to +country-code form; values that don't match "
                              "are kept exactly as they are and listed for review.",
            }
            if placeholders:
                # Only the filler-looking numbers are the defect. Numbers that merely lack a +country code are fine
                # (scoring v4: before, all of them were counted and a whole column read as "critical").
                raw["affected"] = odd_length + placeholders if odd_length else placeholders
                raw["level_cap"] = M.HIGH
                raw["suggestion"] += " Placeholder-looking numbers are never altered or guessed; find the real numbers in your source."
            elif not odd_length:
                raw["advisory"] = True
            out.append(raw)
    return out


def check_scientific_notation(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.text_columns():
        if not detectors.is_phone_column(str(col)):
            continue
        values = real_values(ctx.df[col])
        sci = values[values.map(detectors.is_scientific_notation)]
        lost = [v for v in sci if detectors.try_recover_scientific_phone(v) is None]
        if lost:
            out.append({
                "column": col, "issue": "unrecoverable_scientific_notation", "affected": len(lost),
                "population": int(len(values)),
                "detail": f"{len(lost)} value(s) were mangled into scientific notation (likely a "
                          f"spreadsheet auto-formatting a long number) and can't be safely reconstructed.",
                "suggestion": "Not auto-fixed, the original digits are lost; re-enter these from the source data.",
                "sample_values": sorted(set(lost))[:5],
                "severity_floor": M.CRITICAL,
            })
    return out


def check_unrecognized_gender(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.text_columns():
        if not detectors.is_gender_column(str(col)):
            continue
        values = real_values(ctx.df[col]).str.strip()
        bad = values[~values.str.lower().isin(detectors.GENDER_WORDS)]
        if len(bad):
            out.append({
                "column": col, "issue": "unrecognized_gender_value", "affected": int(len(bad)),
                "population": int(len(values)),
                "detail": f"{len(bad)} value(s) aren't recognized male/female variants.",
                "suggestion": "Not auto-fixed, Omixa never guesses gender; review these manually. "
                              "'Other' or 'non-binary' may be perfectly valid answers.",
                "sample_values": sorted(bad.unique().tolist())[:5],
            })
    return out


def check_unrecognized_country(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.text_columns():
        if not detectors.is_country_column(str(col)):
            continue
        values = real_values(ctx.df[col]).str.strip()
        bad = values[values.map(detectors.standardize_country_value).isna()]
        if len(bad):
            out.append({
                "column": col, "issue": "unrecognized_country_value", "affected": int(len(bad)),
                "population": int(len(values)),
                "detail": f"{len(bad)} value(s) don't match a known country code or name.",
                "suggestion": "Not auto-fixed, verify and correct these manually, or add the country to "
                              "cleaning/phone_formats.COUNTRIES if it's just missing from the reference list.",
                "sample_values": sorted(bad.unique().tolist())[:5],
            })
    return out


def check_ambiguous_dates(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.text_columns():
        s = ctx.df[col]
        if not detectors.is_probable_date_column(str(col), s):
            continue
        stats = detectors.date_parse_stats(s)
        ambiguous_col = detectors.unambiguous_date_parse(s) is None
        if not ambiguous_col and not stats["two_digit_year"]:
            continue
        affected = max(stats["ambiguous"], stats["two_digit_year"]) if not ambiguous_col else \
            max(stats["ambiguous"], 1) + (stats["two_digit_year"] if not stats["ambiguous"] else 0)
        reason = ("day-first and month-first readings disagree" if ambiguous_col
                  else f"{stats['two_digit_year']} value(s) use a 2-digit year, so the century is a guess")
        out.append({
            "column": col, "issue": "ambiguous_date_format", "affected": min(affected, stats["total"] or affected),
            "population": stats["total"],
            "detail": "Values look like dates, but it's not possible to tell day-first from "
                      "month-first formatting without guessing." if ambiguous_col else
                      f"Values look like dates, but {reason}.",
            "suggestion": "Not auto-fixed, confirm the intended format before standardizing.",
            "sample_values": s.dropna().astype(str).unique()[:3].tolist(),
        })
    return out


# ------------------------------------------------------------------ accuracy (objective only)
def check_impossible_age(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.df.columns:
        if not detectors.is_age_column(str(col)) or not pd.api.types.is_numeric_dtype(ctx.df[col]):
            continue
        ctx.evaluated.add(M.ACCURACY)
        v = ctx.df[col].dropna()
        negative, too_high = v[v < 0], v[v > 120]
        bad = v[(v < 0) | (v > 120)]
        if len(bad):
            # a negative age is definitively invalid; an age above 120 is merely suspicious (very rare, not impossible
            # to type correctly), so the two are reported separately inside one finding.
            parts = []
            if len(negative):
                parts.append(f"{len(negative)} negative (invalid)")
            if len(too_high):
                parts.append(f"{len(too_high)} above 120 (suspicious)")
            zeros = int((v == 0).sum())
            if zeros >= 3:
                parts.append(f"{zeros} are exactly 0 (often a placeholder for 'unknown', not a real age)")
            out.append({
                "column": col, "issue": "impossible_age", "affected": int(len(bad)), "population": int(len(v)),
                "invalid_count": int(len(negative)), "suspicious_count": int(len(too_high)),
                "detail": f"{len(bad)} value(s) fall outside a plausible human age range (0-120): " + ", ".join(parts) + ".",
                "suggestion": "Not auto-fixed and never replaced with a default. Negative ages are data-entry errors; "
                              "check the source for each, and confirm any age above 120.",
                "sample_values": sorted(set(bad.tolist()))[:5],
            })
    return out


def check_negative_amounts(ctx: CheckContext) -> list[dict]:
    """A money column (amount_paid, price, fee...) holding negative numbers. When ONE negative value
    repeats many times (-100 on 43 rows) it is almost certainly a placeholder for "unknown", not a
    real refund; either way the value cannot be fixed from the data alone, so it is reported."""
    out = []
    for col in ctx.df.columns:
        if not (set(profiling.name_tokens(str(col))) & detectors.MONEY_NAME_TOKENS):
            continue
        if not pd.api.types.is_numeric_dtype(ctx.df[col]):
            continue
        ctx.evaluated.add(M.ACCURACY)
        v = ctx.df[col].dropna()
        neg = v[v < 0]
        if not len(neg):
            continue
        top_value, top_count = neg.value_counts().index[0], int(neg.value_counts().iloc[0])
        placeholder = top_count >= 3 and top_count >= 0.6 * len(neg)
        detail = (f"{top_count} rows hold the same negative value ({top_value:g}); that is typically a placeholder "
                  f"for 'unknown', not a real amount." if placeholder
                  else f"{len(neg)} negative value(s) in a column that should not be negative.")
        out.append({
            "column": col, "issue": "negative_amount", "affected": int(len(neg)), "population": int(len(v)),
            "detail": detail,
            "suggestion": "Not auto-fixed: confirm whether these are refunds or placeholders, then blank or correct "
                          "them. Averages and totals of this column are wrong until you do.",
            "sample_values": sorted(set(neg.tolist()))[:5],
        })
    return out


def check_impossible_dates(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.text_columns():
        s = ctx.df[col]
        if not detectors.is_probable_date_column(str(col), s):
            continue
        parsed = detectors.unambiguous_date_parse(s)
        if parsed is None:
            continue
        ctx.evaluated.add(M.ACCURACY)
        p = parsed.dropna()
        too_old = p[p.dt.year < detectors.MIN_PLAUSIBLE_YEAR]
        future = p[p > ctx.now] if detectors.is_past_event_date_column(str(col)) else p.iloc[0:0]
        far = detectors.far_years(s, parsed).dropna()
        far_old, far_ahead = far[far < 1678], far[far > 2261] if detectors.is_past_event_date_column(str(col)) else far.iloc[0:0]
        too_old, future = pd.concat([too_old.astype(object), far_old.astype(object)]), pd.concat([future.astype(object), far_ahead.astype(object)])
        idx = too_old.index.union(future.index)
        if len(idx):
            reasons = []
            if len(too_old):
                reasons.append(f"{len(too_old)} before {detectors.MIN_PLAUSIBLE_YEAR}")
            if len(future):
                reasons.append(f"{len(future)} in the future")
            out.append({
                "column": col, "issue": "impossible_date", "affected": int(len(idx)), "population": int(len(p) + len(far)),
                "detail": f"{len(idx)} value(s) look impossible ({', '.join(reasons)}).",
                "suggestion": "Not auto-fixed, review manually, or choose to blank or remove these rows.",
                "sample_values": sorted(s.loc[idx].astype(str).unique().tolist())[:5],
            })
    return out


# ------------------------------------------------------------------ timeliness
def check_stale_data(ctx: CheckContext) -> list[dict]:
    out = []
    for col in ctx.text_columns():
        tokens = set(profiling.name_tokens(col))
        if not (tokens & _STALE_NAME_TOKENS):
            continue
        s = ctx.df[col]
        if not detectors.is_probable_date_column(str(col), s):
            continue
        parsed = detectors.unambiguous_date_parse(s)
        if parsed is None:
            continue
        p = parsed.dropna()
        if p.empty:
            continue
        ctx.evaluated.add(M.TIMELINESS)
        cutoff = ctx.now - pd.Timedelta(days=STALE_AFTER_DAYS)
        stale = int((p < cutoff).sum())
        if stale:
            newest = p.max().date().isoformat()
            out.append({
                "column": col, "issue": "stale_data", "affected": stale, "population": int(len(p)),
                "detail": f"{stale} of {len(p)} records in '{col}' are more than a year old "
                          f"(most recent: {newest}).",
                "suggestion": "Not auto-fixed: only the data owner can say whether old records are still current.",
            })
    return out


# ------------------------------------------------------------------ provenance
def check_unverified_imputation(ctx: CheckContext) -> list[dict]:
    """Values this tool filled in are complete but not *verified*; the cleaned file's
    accuracy must not be reported as if they were real observations."""
    out = []
    for col, count in (ctx.provenance.get("imputed") or {}).items():
        if col in ctx.df.columns and count:
            ctx.evaluated.add(M.ACCURACY)
            out.append({
                "column": col, "issue": "unverified_imputed_values", "affected": int(count),
                "population": ctx.total_rows,
                "detail": f"{count} value(s) in '{col}' were filled in by an imputation rule; they are "
                          f"estimates, not observations.",
                "suggestion": "Treat these as estimates in any analysis, or replace them with real values.",
            })
    return out


# ------------------------------------------------------------------ related columns (cross-column consistency)
def _relations(ctx: CheckContext) -> dict:
    if ctx._relations is None:
        from cleaning import consistency
        try:
            ctx._relations = consistency.find_relationships(ctx.df, ctx.profile)
        except Exception:      # an inference problem must never break a quality report
            ctx._relations = {"relations": [], "search": {}}
    return ctx._relations


def _relation_findings(ctx: CheckContext, kinds: tuple, issue: str, what: str, suggestion: str) -> list[dict]:
    from cleaning import consistency
    out = []
    for r in _relations(ctx)["relations"]:
        if r.kind not in kinds or not r.violation_count:
            continue
        shown = len(r.violations)
        more = f" (first {shown} shown)" if r.violation_count > shown else ""
        out.append({
            "column": r.target, "related_columns": list(r.terms), "relationship": r.summary, "issue": issue,
            "affected": r.violation_count, "population": r.comparable, "unit": "row",
            "detail": f"{what}: {r.summary}. It holds on {r.holding} of {r.comparable} rows that have every value "
                      f"filled in, but not on {r.violation_count} row(s){more}.",
            "suggestion": suggestion,
            "examples": consistency.relation_to_example_rows(r),
        })
    return out


def check_inconsistent_calculations(ctx: CheckContext) -> list[dict]:
    return _relation_findings(
        ctx, ("product", "sum"), "calculation_mismatch", "These columns behave as if one is calculated from the others",
        "Not auto-fixed and never recalculated: any of the values could be the wrong one (a quantity, a price or the "
        "total). Check each listed row against its source.")


def check_contradictory_ordering(ctx: CheckContext) -> list[dict]:
    return _relation_findings(
        ctx, ("date_order", "range_order"), "contradictory_ordering",
        "These columns have a natural order (one should not come after the other)",
        "Not auto-fixed: either value could be the typo, or the two columns could be swapped on that row. "
        "Check each listed row against its source.")


# Headers that say "percent" but where values outside 0-100 are normal (a change, a return, a margin)
_PERCENT_UNBOUNDED_TOKENS = {"change", "growth", "delta", "diff", "difference", "yoy", "mom", "return", "returns",
                             "margin", "variance", "increase", "decrease", "gain", "loss", "swing", "uplift",
                             "inflation", "deviation", "error", "cagr", "roi", "profit"}


def check_out_of_range_percentage(ctx: CheckContext) -> list[dict]:
    """A column that is clearly a percentage (the header says so, and most values sit inside 0-100) with values
    below 0 or above 100. A percentage of a whole cannot exceed 100, so these are entry slips or a different unit."""
    from cleaning import consistency
    out = []
    for col in ctx.df.columns:
        toks = profiling.name_tokens(str(col))
        is_pct_name = bool(set(toks) & {"pct", "percent", "percentage", "percentages"}) or "%" in str(col)
        if not is_pct_name or set(toks) & _PERCENT_UNBOUNDED_TOKENS:
            continue
        vals = consistency._to_float_series(ctx.df[col])
        if vals is None:
            continue
        v = vals.dropna()
        if len(v) < 4:
            continue
        inside = ((v >= 0) & (v <= 100)).mean()
        if inside < 0.8 or inside == 1.0:
            continue      # not a bounded percentage, or nothing out of range
        ctx.evaluated.add(M.ACCURACY)
        bad = v[(v < 0) | (v > 100)]
        out.append({
            "column": col, "issue": "out_of_range_percentage", "affected": int(len(bad)), "population": int(len(v)),
            "detail": f"{len(bad)} value(s) are outside 0-100 in a column that otherwise reads as a percentage "
                      f"({round(100 * inside)}% of its values are inside that range).",
            "suggestion": "Not auto-fixed. A percentage of a whole cannot be below 0 or above 100: look for a typo, "
                          "an extra digit, or a value recorded in a different unit.",
            "sample_values": sorted(set(bad.tolist()))[:5],
        })
    return out
