"""Nigeria-first cleaning (Omixa Pro): the 36 states and the FCT written one way, and naira amounts as plain numbers.

Conservative like the rest of Omixa: a value is only changed when it matches a known spelling exactly (case, spaces,
dots, hyphens and the word "State" ignored) or one of the listed common misspellings. Anything else is left alone.
Phone numbers already become +234 format when the user picks Nigeria (cleaning/phone_formats).
"""
from __future__ import annotations

import re

import pandas as pd

STATES = [
    "Abia", "Adamawa", "Akwa Ibom", "Anambra", "Bauchi", "Bayelsa", "Benue", "Borno", "Cross River", "Delta",
    "Ebonyi", "Edo", "Ekiti", "Enugu", "Gombe", "Imo", "Jigawa", "Kaduna", "Kano", "Katsina", "Kebbi", "Kogi",
    "Kwara", "Lagos", "Nasarawa", "Niger", "Ogun", "Ondo", "Osun", "Oyo", "Plateau", "Rivers", "Sokoto", "Taraba",
    "Yobe", "Zamfara", "FCT",
]
# common spellings, abbreviations and slips seen in survey data
ALIASES = {
    "akwaibom": "Akwa Ibom", "akwa": "Akwa Ibom", "aks": "Akwa Ibom",
    "crossriver": "Cross River", "crs": "Cross River", "c river": "Cross River",
    "nassarawa": "Nasarawa", "nasarrawa": "Nasarawa",
    "abuja": "FCT", "fctabuja": "FCT", "abujafct": "FCT", "federalcapitalterritory": "FCT", "fct": "FCT",
    "lag": "Lagos", "lagos state": "Lagos", "lasgidi": "Lagos", "eko": "Lagos",
    "ph": "Rivers", "portharcourt": "Rivers", "river": "Rivers", "riverstate": "Rivers",
    "anambara": "Anambra", "anamra": "Anambra",
    "enugwu": "Enugu", "imostate": "Imo",
    "oyo state": "Oyo", "ibadan": "Oyo",
    "kadun": "Kaduna", "zamfra": "Zamfara", "kastina": "Katsina", "katisna": "Katsina",
    "adamwa": "Adamawa", "bornu": "Borno", "plataeu": "Plateau", "platue": "Plateau",
    "bayelsastate": "Bayelsa", "bayesla": "Bayelsa", "ebonyistate": "Ebonyi", "ebony": "Ebonyi",
    "ekitistate": "Ekiti", "gombestate": "Gombe", "jigawastate": "Jigawa",
    "kogistate": "Kogi", "kwarastate": "Kwara", "ogunstate": "Ogun", "ondostate": "Ondo", "osunstate": "Osun",
    "sokotostate": "Sokoto", "tarabastate": "Taraba", "yobestate": "Yobe", "benuestate": "Benue",
}


def _fold(v: str) -> str:
    s = str(v).strip().lower()
    s = re.sub(r"[.\-_/,']", " ", s)
    s = re.sub(r"\bstate\b", " ", s)
    return re.sub(r"\s+", "", s)


_INDEX = {_fold(s): s for s in STATES}
_INDEX.update({_fold(k): v for k, v in ALIASES.items()})


def standardize_state(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    key = _fold(value)
    return _INDEX.get(key) if key else None


def is_state_column(name: str) -> bool:
    n = str(name).lower()
    return bool(re.search(r"\b(state|state of origin|state of residence|soo|location state)\b", n)) or n.strip() in ("state", "states")


_NAIRA = re.compile(r"^\s*(?:₦|ngn|n|naira)?\s*(-?[\d,]+(?:\.\d+)?)\s*(k|m)?\s*(?:naira|ngn|₦)?\s*$", re.I)


def naira_to_number(value):
    """"₦5,000" / "N5000" / "5k naira" / "NGN 2.5m" -> "5000" / "5000" / "5000" / "2500000". Anything else: None."""
    if value is None:
        return None
    s = str(value).strip()
    if not s or not re.search(r"₦|ngn|naira|^n\s*\d", s, re.I) and not re.search(r"\d\s*[km]\s*$", s, re.I):
        return None
    m = _NAIRA.match(s)
    if not m:
        return None
    num = float(m.group(1).replace(",", ""))
    mult = {"k": 1_000, "m": 1_000_000}.get((m.group(2) or "").lower(), 1)
    num *= mult
    return str(int(num)) if num == int(num) else f"{num:.2f}"


def is_naira_column(name: str, series: pd.Series) -> bool:
    n = str(name).lower()
    if any(t in n for t in ("naira", "ngn", "amount", "price", "income", "salary", "cost", "fee", "allowance", "budget", "spend")):
        vals = series.dropna().astype(str).str.strip()
        vals = vals[vals != ""]
        if vals.empty:
            return False
        hits = vals.map(lambda v: naira_to_number(v) is not None or bool(re.fullmatch(r"-?[\d,]+(\.\d+)?", v))).mean()
        has_marker = vals.str.contains(r"₦|ngn|naira|^n\s*\d", case=False, regex=True).any()
        return bool(hits >= 0.8 and has_marker)
    return False


_LEVEL = re.compile(r"^\s*([1-7]00)\s*(?:l|lvl|lev|level)?\s*$", re.I)


def is_level_column(name: str) -> bool:
    return bool(re.search(r"\b(level|year of study|current level)\b", str(name).lower()))


def standardize_level(value):
    """University level: "200L", "200 level", "200" -> "200 Level" (only in a column named Level)."""
    m = _LEVEL.match(str(value)) if value is not None else None
    return f"{m.group(1)} Level" if m else None


_NG_MOBILE = re.compile(r"^0[789][01]\d{8}$")


def nigerian_e164(value):
    """"0803 412 7789" / "(0803) 412-7789" / "2348034127789" -> "+2348034127789"; anything else: None.
    Only the 11-digit 0[7-9][0-1] mobile shape (or an explicit 234), so foreign numbers are never touched."""
    if value is None:
        return None
    s = str(value).strip()
    d = re.sub(r"\D", "", s)
    if s.startswith("+") and d.startswith("234") and len(d) == 13 and d[3] in "789":
        return "+" + d
    if d.startswith("234") and len(d) == 13 and d[3] in "789" and not s.startswith("+"):
        return "+" + d
    if _NG_MOBILE.match(d):
        return "+234" + d[1:]
    return None


def is_phone_col(name: str) -> bool:
    return bool(re.search(r"phone|mobile|tel|gsm|whatsapp|contact number", str(name).lower()))


def handle_nigeria_pack(df: pd.DataFrame, details: dict) -> tuple[pd.DataFrame, int]:
    changed, per_column = 0, {}
    from cleaning.mapping.country import lookup
    country_col = next((c for c in df.columns if re.search(r"country|nationality", str(c).lower())), None)
    for col in [c for c in df.columns if is_phone_col(c)]:
        rows_ng = df[country_col].map(lambda v: (lookup(str(v))[1] in (None, "NG")) if v is not None and str(v).strip() else True) \
            if country_col is not None else pd.Series(True, index=df.index)
        mapped = df[col].map(lambda v: nigerian_e164(v) if isinstance(v, str) and v.strip() else None)
        mask = mapped.notna() & rows_ng & (mapped != df[col].astype(str).str.strip())
        n = int(mask.sum())
        if n:
            df.loc[mask, col] = mapped[mask]
            per_column[str(col)] = {"kind": "Nigerian phone numbers (+234)", "changed": n}
            changed += n
    for col in df.select_dtypes(include=["object", "string"]).columns:
        series = df[col]
        if is_phone_col(col):
            continue
        if is_level_column(col):
            mapped = series.map(lambda v: standardize_level(v) if isinstance(v, str) and v.strip() else None)
            mask = mapped.notna() & (mapped != series.astype(str).str.strip())
            n = int(mask.sum())
            if n:
                df.loc[mask, col] = mapped[mask]
                per_column[str(col)] = {"kind": "university levels", "changed": n}
                changed += n
        elif is_state_column(col):
            mapped = series.map(lambda v: standardize_state(v) if isinstance(v, str) and v.strip() else None)
            mask = mapped.notna() & (mapped != series.astype(str).str.strip())
            n = int(mask.sum())
            if n:
                df.loc[mask, col] = mapped[mask]
                per_column[str(col)] = {"kind": "Nigerian states", "changed": n}
                changed += n
        elif is_naira_column(col, series):
            mapped = series.map(lambda v: naira_to_number(v) if isinstance(v, str) else None)
            mask = mapped.notna() & (mapped != series.astype(str).str.strip())
            n = int(mask.sum())
            if n:
                df.loc[mask, col] = mapped[mask]
                per_column[str(col)] = {"kind": "naira amounts", "changed": n}
                changed += n
    details["nigeria_pack"] = {"per_column": per_column}
    return df, changed
