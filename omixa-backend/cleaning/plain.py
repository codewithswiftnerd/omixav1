"""Plain-English wording for people who are new to data cleaning.

Every finding gets a `plain_title` ("Some phone numbers look fake") and a `plain_text` (one sentence, no jargon),
the score gets a `status` ("Good to use" / "Almost there" / ...), and a cleaned file gets an `improvement` block that
separates WHAT OMIXA FIXED from WHAT IS LEFT FOR YOU. The technical fields stay in the API for older clients.
"""
from __future__ import annotations

# --------------------------------------------------------------------------- status instead of a school grade
STATUSES = (
    (85, "good", "Good to use", "Your data is in good shape for analysis."),
    (70, "almost", "Almost there", "A few things to tidy before you rely on it."),
    (50, "work", "Needs some work", "Some problems will affect your results until they are fixed."),
    (0, "poor", "Needs a lot of work", "Many cells are empty or wrong, so results would not be reliable yet."),
)


def status_for(score) -> dict:
    if score is None:
        return {"key": "unknown", "label": "Checking…", "text": ""}
    for floor, key, label, text in STATUSES:
        if score >= floor:
            return {"key": key, "label": label, "text": text}
    return {"key": "poor", "label": STATUSES[-1][2], "text": STATUSES[-1][3]}


def _plural(text: str, n) -> str:
    """"1 row(s) appear" -> "1 row appears"; "3 row(s) appear" -> "3 rows appear"."""
    import re
    one = n == 1
    text = re.sub(r"\(es\)", "" if one else "es", text)
    text = re.sub(r"\(s\)", "" if one else "s", text)
    if one:
        for a, b in ((" appear twice", " appears twice"), (" look ", " looks "), (" are ", " is "), (" were ", " was "),
                     (" belong ", " belongs "), (" have ", " has "), (" need ", " needs "), (" aren't ", " isn't ")):
            text = text.replace(a, b, 1)
    return text


# --------------------------------------------------------------------------- findings
# issue -> (title, sentence). "{n}" = how many, "{col}" = column name.
PLAIN = {
    "missing_values": ("Empty cells", "{n} cell(s) in {col} are blank."),
    "high_missingness": ("Column is mostly empty", "Most of {col} is blank, so it can't tell you much."),
    "duplicate_rows": ("Repeated rows", "{n} row(s) appear twice. They would be counted twice in your results."),
    "possible_duplicate_records": ("Possible repeated people or records", "{n} row(s) look like the same record written slightly differently."),
    "duplicate_identifier_values": ("Same ID used twice", "{n} ID(s) in {col} belong to more than one record."),
    "whitespace": ("Extra spaces", "{n} cell(s) in {col} have spaces at the start or end."),
    "inconsistent_categories": ("Same answer written differently", "{col} has the same answer spelled in different ways (for example \"Male\" and \"male\")."),
    "mixed_data_types": ("Words and numbers mixed", "{col} mixes words and numbers (for example \"Yes\" and \"1\")."),
    "inconsistent_identifier_format": ("IDs written in different styles", "IDs in {col} don't follow one pattern."),
    "invalid_email_format": ("Emails that won't work", "{n} email address(es) in {col} are incomplete or broken."),
    "suspicious_phone_format": ("Phone numbers to check", "{n} phone number(s) in {col} look made-up or have the wrong number of digits."),
    "unrecoverable_scientific_notation": ("Numbers cut short by Excel", "{n} long number(s) in {col} were shortened by Excel (like 2.34E+12) and lost digits."),
    "unrecognized_gender_value": ("Unclear gender answers", "{n} answer(s) in {col} aren't a gender Omixa recognises."),
    "unrecognized_country_value": ("Unknown countries", "{n} value(s) in {col} aren't a country Omixa recognises."),
    "invalid_values": ("Wrong values", "{n} cell(s) in {col} don't fit what the column should hold."),
    "unresolved_values": ("Values Omixa can't read safely", "{n} cell(s) in {col} could mean more than one thing."),
    "suspicious_values": ("Values worth a second look", "{n} cell(s) in {col} look unusual."),
    "possible_misspelling": ("Possible spelling mistakes", "{n} value(s) in {col} look like misspellings of another answer."),
    "ambiguous_date_format": ("Dates that could be read two ways", "{n} date(s) in {col} could be day/month or month/day."),
    "potential_outliers": ("Unusually high or low numbers", "{n} number(s) in {col} are far from the rest."),
    "constant_column": ("Column with one value", "Every row in {col} has the same value."),
    "impossible_age": ("Ages that can't be right", "{n} age(s) in {col} are negative or too high."),
    "negative_amount": ("Odd amounts", "{n} amount(s) in {col} are negative or look like placeholders."),
    "impossible_date": ("Dates that can't be right", "{n} date(s) in {col} are impossible (like 31 February) or in the future."),
    "unverified_imputed_values": ("Guessed values", "{n} cell(s) in {col} were filled in by estimate, not real answers."),
    "out_of_range_percentage": ("Percentages over 100", "{n} percentage(s) in {col} are below 0 or above 100."),
    "calculation_mismatch": ("Totals that don't add up", "{n} row(s) where related numbers don't agree (for example units × price ≠ total)."),
    "contradictory_ordering": ("Dates in the wrong order", "{n} row(s) where an end date comes before its start date."),
    "stale_data": ("Old records", "{n} record(s) in {col} haven't been updated in a long time."),
    # formatting issues Omixa fixes in one tap
    "inconsistent_date_format": ("Dates in different styles", "{col} mixes date styles (like \"March 3, 2024\" and \"03/03/2024\")."),
    "inconsistent_casing": ("Mixed capital letters", "{col} uses capital letters inconsistently."),
    "phone_formatting": ("Phone numbers in different styles", "Phone numbers in {col} use different spacing and brackets."),
    "boolean_variants": ("Yes/No written many ways", "{col} has Yes/No written as Yes, Y, 1, TRUE and so on."),
    "gender_variants": ("Gender written many ways", "{col} has gender written as M, Male, male and so on."),
    "country_variants": ("Countries written many ways", "{col} has countries written as NG, Nigeria, nigeria and so on."),
    "column_name_formatting": ("Messy column names", "Some column names have extra spaces or odd characters."),
    "email_formatting": ("Emails with capitals or spaces", "Some emails in {col} have capital letters or extra spaces."),
    "currency_formatting": ("Money written in different styles", "Amounts in {col} use different symbols or separators."),
    "number_formatting": ("Numbers stored as text", "Numbers in {col} are written with symbols or spaces."),
}

WHO = {
    "safe_auto_fix": ("omixa", "Omixa fixes this when you clean."),
    "requires_review": ("you", "You decide: Omixa won't guess."),
    "do_not_modify": ("source", "Fix this in your original source."),
}


def plain_finding(f: dict) -> dict:
    title, sentence = PLAIN.get(f.get("issue"), (f.get("title") or "Issue", "{n} cell(s) in {col} need attention."))
    col = f.get("column") or "the file"
    n = f.get("affected_count", 0)
    who_key, who_text = WHO.get(f.get("remediation"), ("you", "Check this yourself."))
    return {"plain_title": title, "plain_text": _plural(sentence.format(n=n, col=f"“{col}”" if f.get("column") else col), n),
            "who_fixes": who_key, "who_text": who_text}


def add_plain(report: dict) -> dict:
    """Adds plain wording in place (additive keys only) and returns the report."""
    for f in report.get("findings", []):
        f.update(plain_finding(f))
    report["status"] = status_for(report.get("score"))
    rd = report.get("readiness") or {}
    if rd:
        rd["plain"] = {"ready": "Ready to analyse", "caution": "Usable, with a few things to watch",
                       "not_ready": "Not ready to analyse yet"}.get(rd.get("verdict"), rd.get("title"))
    return report


# --------------------------------------------------------------------------- what Omixa fixed vs what is left
_COUNT_WORDS = {
    "duplicate_rows_removed": "repeated row(s) removed",
    "dates_standardized": "date(s) put in one style (YYYY-MM-DD)",
    "phone_numbers_normalized": "phone number(s) tidied",
    "boolean_values_normalized": "Yes/No answer(s) made consistent",
    "gender_values_normalized": "gender answer(s) made consistent",
    "country_values_normalized": "country name(s) spelled the same way",
    "currency_formatting_cleaned": "amount(s) put in one style",
    "percentage_values_normalized": "percentage(s) put in one style",
    "missing_values_standardized": "placeholder(s) like N/A cleared to a proper blank",
    "column_names_standardized": "column name(s) tidied",
    "values_mapped": "answer(s) spelled the same way",
}
# rule change counters (change_log["changes"]) not already covered by the summary counts above
_CHANGE_WORDS = {
    "nigeria_pack_changed": "Nigerian state, level or naira value(s) written one way",
    "near_duplicate_merge_changed": "look-alike record(s) merged",
    "categorical_standardization_changed": "answer(s) spelled the same way",
    "case_standardization_changed": "cell(s) with capital letters fixed",
    "email_cleaning_changed": "email(s) tidied",
    "numeric_text_cleaning_changed": "number(s) stored as text fixed",
    "formatting_changed": "cell(s) with extra spaces cleaned",
    "currency_label_standardization_changed": "currency label(s) made consistent",
}


def improvement(comparison: dict, counts: dict | None, cells_changed: int | None = None, changes: dict | None = None) -> dict:
    """The result screen's story in plain words: score before -> after, what Omixa fixed, what is left for you."""
    ov = (comparison or {}).get("overall") or {}
    fixed = []
    for key, words in _COUNT_WORDS.items():
        v = (counts or {}).get(key)
        if isinstance(v, (int, float)) and v > 0:
            fixed.append({"count": int(v), "text": _plural(f"{int(v)} {words}", int(v))})
    seen_words = {x["text"].split(" ", 1)[1] for x in fixed}
    for key, words in _CHANGE_WORDS.items():
        v = (changes or {}).get(key)
        if isinstance(v, (int, float)) and v > 0:
            text = _plural(f"{int(v)} {words}", int(v))
            if text.split(" ", 1)[1] not in seen_words:
                fixed.append({"count": int(v), "text": text})
    fixed.sort(key=lambda x: -x["count"])
    review = (comparison or {}).get("review") or {}
    left = []
    for it in review.get("items", []):
        if it.get("optional"):
            continue
        plain = PLAIN.get(_issue_from_title(it.get("title")), None)
        title = plain[0] if plain else it.get("title")
        col = it.get("column")
        left.append({"title": title, "column": col, "count": it.get("count"),
                     "text": _plural((plain[1] if plain else "{n} item(s) need your decision.").format(
                         n=it.get("count", 0), col=f"“{col}”" if col else "the file"), it.get("count", 0)),
                     "how": "Fix in your source" if it.get("remediation") == "do_not_modify" else "Review and decide"})
    before, after = ov.get("before"), ov.get("after")
    return {
        "before": before, "after": after,
        "gain": (after - before) if (before is not None and after is not None) else None,
        "status_before": status_for(before), "status_after": status_for(after),
        "same_status": status_for(before)["key"] == status_for(after)["key"],
        "fixed": fixed, "fixed_total": int(cells_changed) if cells_changed else sum(x["count"] for x in fixed),
        "left": left, "left_total": len(left),
        "headline": ("Omixa fixed everything it safely could. Your data is clean." if not left else
                     _plural(f"Omixa fixed what it safely could. {len(left)} thing(s) need you, because Omixa never guesses.", len(left))),
    }


_TITLE_TO_ISSUE = None


def _issue_from_title(title):
    global _TITLE_TO_ISSUE
    if _TITLE_TO_ISSUE is None:
        from cleaning.rule_registry import all_specs
        _TITLE_TO_ISSUE = {s.title: s.issue for s in all_specs()}
    return _TITLE_TO_ISSUE.get(title)
