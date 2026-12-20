"""Naira prices for one-off purchases, set by a Super Admin in the dashboard (Plans and limits > Prices).

  pass.price / pass.days      Project pass: all of Pro for one project season, paid once, no renewal
  pkg.<key>.price / .days     Fixed-price expert-help packages (research/services.PACKAGES). Price 0 = not offered.

Stored in Firestore settings/prices; defaults below are placeholders to be set before launch. Subscriptions
(monthly, yearly, team) keep their dollar prices in config.py and Paystack.
"""
from __future__ import annotations

import time

COLL, DOC = "settings", "prices"
CACHE_SECONDS = 15

DEFAULTS = {
    "pass_month.price": 3000, "pass_month.days": 30,
    "pass.price": 15000, "pass.days": 180,
    "pass_year.price": 25000, "pass_year.days": 365,
    "team.price": 30000,
    "subscriptions.on": 0,
    "pkg.methodology_check.price": 15000, "pkg.methodology_check.days": 5,
    "pkg.chapter4.price": 35000, "pkg.chapter4.days": 7,
    "pkg.results_explained.price": 10000, "pkg.results_explained.days": 3,
    "pkg.full_review.price": 50000, "pkg.full_review.days": 14,
}
LABELS = {
    "pass_month.price": "1-month pass (₦, 0 = not offered)", "pass_month.days": "1-month pass length (days)",
    "pass.price": "Project pass (₦)", "pass.days": "Project pass length (days)",
    "pass_year.price": "1-year pass (₦, 0 = not offered)", "pass_year.days": "1-year pass length (days)",
    "team.price": "Team, per month (₦, shown on the pricing page; teams are arranged with you)",
    "subscriptions.on": "Also offer monthly/yearly auto-renew (1 = yes, 0 = no)",
    "pkg.methodology_check.price": "Methodology check (₦)", "pkg.methodology_check.days": "Methodology check: days to deliver",
    "pkg.chapter4.price": "Chapter 4 analysis (₦)", "pkg.chapter4.days": "Chapter 4 analysis: days to deliver",
    "pkg.results_explained.price": "Results explained (₦)", "pkg.results_explained.days": "Results explained: days to deliver",
    "pkg.full_review.price": "Full project review (₦)", "pkg.full_review.days": "Full project review: days to deliver",
}
_cache = {"at": 0.0, "doc": None}


class PriceError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


def _store():
    from accounts.store import get_store
    return get_store()


def _doc() -> dict:
    now = time.time()
    if _cache["doc"] is not None and now - _cache["at"] < CACHE_SECONDS:
        return _cache["doc"]
    try:
        doc = (_store().rec_get(COLL, DOC) or {}).get("values") or {}
    except Exception:
        doc = _cache["doc"] or {}
    _cache.update(at=now, doc=doc)
    return doc


def clear_cache() -> None:
    _cache.update(at=0.0, doc=None)


def _default(name: str) -> int:
    if name == "subscriptions.on":     # env OMIXA_SUBSCRIPTIONS_ON=1 turns auto-renew on before anyone edits prices
        from config import Config
        return 1 if getattr(Config, "SUBSCRIPTIONS_ON", False) else 0
    return DEFAULTS[name]


def get(name: str) -> int:
    v = _doc().get(name)
    return int(v) if isinstance(v, int) and not isinstance(v, bool) else _default(name)


# The passes, in the order the pricing page shows them. key -> (price/days prefix, name)
PASSES = {"month": ("pass_month", "1-month pass"), "project": ("pass", "Project pass"), "year": ("pass_year", "1-year pass")}


def passes() -> list[dict]:
    out = []
    for key, (pre, name) in PASSES.items():
        price = get(f"{pre}.price")
        if price:
            out.append({"key": key, "name": name, "price": price, "days": get(f"{pre}.days"),
                        "months": max(1, round(get(f"{pre}.days") / 30))})
    return out


def subscriptions_on() -> bool:
    return bool(get("subscriptions.on"))


def snapshot() -> list[dict]:
    d = _doc()
    return [{"name": k, "label": LABELS[k], "value": get(k), "default": _default(k), "changed": k in d} for k in DEFAULTS]


def update(actor: str, values: dict) -> list[dict]:
    changes, cur = [], dict(_doc())
    for k, v in (values or {}).items():
        if k not in DEFAULTS:
            raise PriceError(f"Unknown price: {k}")
        if not isinstance(v, int) or isinstance(v, bool):
            raise PriceError(f"{LABELS[k]}: use a whole number.")
        if k == "subscriptions.on" and v not in (0, 1):
            raise PriceError("Auto-renew: 1 (on) or 0 (off).")
        if k.endswith(".days") and not 1 <= v <= 730:
            raise PriceError(f"{LABELS[k]}: 1 to 730 days.")
        if k.endswith(".price") and v != 0 and not 500 <= v <= 5_000_000:
            raise PriceError(f"{LABELS[k]}: 0 (not offered) or ₦500 to ₦5,000,000.")
        if k == "pass.price" and v == 0:
            raise PriceError("Set a price for the project pass (it can't be free; use free Pro in Users for that).")
        if get(k) != v:
            changes.append({"price": k, "from": get(k), "to": v})
        cur[k] = v
    _store().rec_put(COLL, DOC, {"values": cur, "updated_by": actor})
    clear_cache()
    if changes:
        try:
            import db as metadata_db
            metadata_db.audit(actor, "plan.prices_changed", "prices", meta={"changes": changes[:20]})
        except Exception:
            pass
    return changes
