"""Plan limits and Free/Pro switches that Omixa staff can change in the admin dashboard.

Defaults come from config.py (and Railway variables). An admin change is stored as one record,
settings/plans, and overrides the default until it is reset. Values are cached for a few seconds so a
busy page doesn't read the database on every check; every Railway worker picks a change up within
CACHE_SECONDS.

Rules that protect users:
  * A Pro-only feature can be made free at once (more generous: no notice needed).
  * A free feature can NOT be switched to Pro here. That goes through a transition
    (accounts/transitions.py): at least 30 days' notice, email + in-app notices, grace for existing users.
  * A free limit can be raised at once. Lowering a free limit is also a reduction, so it is refused
    here too: schedule it as a transition.
"""
from __future__ import annotations

import time
from typing import Optional

from config import Config

COLL, DOC = "settings", "plans"
CACHE_SECONDS = 15

# name -> (label, unit, free default attr, pro default attr, lowest allowed, highest allowed)
LIMITS = {
    "forms.live": ("Forms open at the same time", "forms", "QNR_FREE_MAX_LIVE", "QNR_PRO_MAX_LIVE", 1, 100000),
    "forms.responses_per_month": ("Questionnaire responses a month", "responses", "QNR_FREE_RESPONSES_PER_MONTH",
                                  "QNR_PRO_RESPONSES_PER_MONTH", 10, 10_000_000),
    "forms.total": ("Questionnaires per account, drafts included", "questionnaires", "QNR_MAX_FORMS_TOTAL",
                    "QNR_MAX_FORMS_TOTAL", 1, 100000),
    "data.cleans_per_day": ("Cleans a day", "cleans", "CREDITS_FREE_PER_DAY", "CREDITS_PRO_FAIR_USE_PER_DAY", 1, 1_000_000),
    "data.file_mb": ("Largest file", "MB", "FREE_MAX_UPLOAD_MB", "PRO_MAX_UPLOAD_MB", 1, 500),
    "research.projects": ("Research projects", "projects", "RESEARCH_FREE_PROJECTS", "RESEARCH_PRO_PROJECTS", 1, 10000),
}

# The base Free/Pro matrix. Basic SPSS-ready files are free on purpose.
FEATURES = {
    "forms.logic": ("Skip logic and pages", True),
    "forms.spss": ("SPSS download of questionnaire responses", True),
    "forms.to_data": ("Send responses to Omixa Data", True),
    "forms.hide_branding": ("Hide “Made with Omixa” on forms", False),
    "data.spss": ("SPSS file and syntax for a cleaned file", True),
    "data.stata": ("Stata file", False),
    "data.codebook": ("Full codebook", False),
    "data.thesis_pack": ("Thesis pack (Chapter 4), research results chapter and full report", False),
    "data.certificate": ("Cleaning certificate", False),
    "research.basic_stats": ("Research: frequencies and cross-tabs with chi-square", True),
    "research.advanced_stats": ("Research: compare groups, correlation, regression and reliability", False),
}

# Getting your own data out is never a paid feature and can't be put behind a transition.
EXPORT_PROTECTED = {
    "forms.export": "Download your questionnaire responses (CSV and Excel)",
    "data.download": "Download your cleaned file",
    "account.export": "Export everything in your account",
}

_cache: dict = {"at": 0.0, "doc": None}


def _store():
    from accounts.store import get_store
    return get_store()


def _doc() -> dict:
    now = time.time()
    if _cache["doc"] is not None and now - _cache["at"] < CACHE_SECONDS:
        return _cache["doc"]
    try:
        doc = _store().rec_get(COLL, DOC) or {}
    except Exception:
        doc = _cache["doc"] or {}          # database hiccup: keep the last known values rather than fail a request
    _cache.update(at=now, doc=doc)
    return doc


def clear_cache() -> None:
    _cache.update(at=0.0, doc=None)


def default_limit(name: str, tier: str) -> int:
    meta = LIMITS[name]
    return int(getattr(Config, meta[2] if tier == "free" else meta[3]))


def limit(name: str, tier: str) -> int:
    """The configured limit, before any scheduled reduction takes effect (see features.limit)."""
    over = ((_doc().get("limits") or {}).get(name) or {}).get(tier)
    return int(over) if isinstance(over, int) and not isinstance(over, bool) else default_limit(name, tier)


def feature_free_base(name: str) -> bool:
    """Free before any transition is applied (admin 'make free' overrides the code default)."""
    over = (_doc().get("features") or {}).get(name)
    if isinstance(over, bool):
        return over
    return FEATURES[name][1]


def snapshot() -> dict:
    """What the admin page shows."""
    doc = _doc()
    return {
        "limits": [{"name": n, "label": m[0], "unit": m[1],
                    "free": limit(n, "free"), "pro": limit(n, "pro"),
                    "free_default": default_limit(n, "free"), "pro_default": default_limit(n, "pro"),
                    "changed": n in (doc.get("limits") or {})} for n, m in LIMITS.items()],
        "features": [{"name": n, "label": m[0], "free": feature_free_base(n), "default_free": m[1],
                      "changed": n in (doc.get("features") or {})} for n, m in FEATURES.items()],
        "protected": [{"name": n, "label": label} for n, label in EXPORT_PROTECTED.items()],
        "updated_at": doc.get("updated_at"), "updated_by": doc.get("updated_by"),
    }


def _due_free_limit(name: str, base: int) -> int:
    from accounts import transitions
    return transitions.free_limit_cap(name, base)


class SettingsError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


def update(actor: str, limits: Optional[dict] = None, features: Optional[dict] = None) -> dict:
    """Apply an admin change. Returns the list of changes made (for the audit log)."""
    store = _store()
    clear_cache()
    doc = store.rec_get(COLL, DOC) or {}
    cur_limits = dict(doc.get("limits") or {})
    cur_features = dict(doc.get("features") or {})
    changes = []
    for name, vals in (limits or {}).items():
        if name not in LIMITS:
            raise SettingsError(f"Unknown limit: {name}")
        lo, hi = LIMITS[name][4], LIMITS[name][5]
        if name == "data.file_mb":                   # the server refuses bigger requests outright
            hi = min(hi, Config.MAX_CONTENT_LENGTH // (1024 * 1024))
        row = dict(cur_limits.get(name) or {})
        for tier in ("free", "pro"):
            if tier not in (vals or {}):
                continue
            v = vals[tier]
            if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
                raise SettingsError(f"{LIMITS[name][0]}: use a whole number from {lo:,} to {hi:,}.")
            old = limit(name, tier)
            if tier == "free" and v < min(old, _due_free_limit(name, old)):
                raise SettingsError(f"{LIMITS[name][0]} for Free can't go down from here. Lowering a free limit "
                                    "takes 30 days' notice: schedule it under Plan changes.", 409)
            if tier == "pro" and v < limit(name, "free"):
                raise SettingsError(f"{LIMITS[name][0]}: Pro can't be lower than Free.")
            if v != old:
                changes.append({"limit": name, "tier": tier, "from": old, "to": v})
            row[tier] = v
        for tier in ("free", "pro"):
            if row.get(tier) == default_limit(name, tier):
                row.pop(tier)
        if row:
            cur_limits[name] = row
        else:
            cur_limits.pop(name, None)
    for name, free in (features or {}).items():
        if name in EXPORT_PROTECTED:
            raise SettingsError("Getting your own data out always stays free.")
        if name not in FEATURES or not isinstance(free, bool):
            raise SettingsError(f"Unknown feature: {name}")
        was = feature_free_base(name)
        if was and not free:
            raise SettingsError(f"“{FEATURES[name][0]}” is free now. Moving it to Pro takes 30 days' notice: "
                                "schedule it under Plan changes.", 409)
        if free != was:
            changes.append({"feature": name, "from": "Pro" if not was else "Free", "to": "Free" if free else "Pro"})
        if free == FEATURES[name][1]:
            cur_features.pop(name, None)
        else:
            cur_features[name] = free
    store.rec_put(COLL, DOC, {"limits": cur_limits, "features": cur_features, "updated_by": actor})
    clear_cache()
    return changes
