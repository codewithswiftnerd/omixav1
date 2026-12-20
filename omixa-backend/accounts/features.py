"""One list of what each plan gets, read by every product (Forms, Data, Research, Academy).

Plans: "free" and "pro" (Pro, Team members, pilot and institution seats are all "pro" here; see
accounts/entitlements.effective). Every check goes through can() / limit(); pages only reflect what
plan_summary() returns.

Where the numbers come from, in order:
  1. accounts/plan_settings  defaults from config.py, overridden by an admin in the dashboard;
  2. accounts/transitions    a reduction to Free that has reached its effective date (30+ days after notice);
  3. the person's grace       people affected by that reduction keep the old terms until their grace date.
"""
from __future__ import annotations

import time

from accounts import plan_settings, transitions
from accounts.entitlements import effective

FREE, PRO = "free", "pro"
FEATURES = plan_settings.FEATURES


def tier(user: dict | None) -> str:
    return PRO if effective(user)["is_pro"] else FREE


def _free_has(user: dict | None, feature: str) -> bool:
    if not plan_settings.feature_free_base(feature):
        return False
    if transitions.feature_removed_from_free(feature):
        return transitions.grace_for(user, f"feature:{feature}") is not None
    return True


def can(user: dict | None, feature: str) -> bool:
    if feature in plan_settings.EXPORT_PROTECTED:
        return True                     # getting your own data out is never paid
    if feature not in FEATURES:
        return False
    return True if tier(user) == PRO else _free_has(user, feature)


def tier_limit(name: str, t: str, user: dict | None = None) -> int:
    if t == PRO:
        return plan_settings.limit(name, PRO)
    base = plan_settings.limit(name, FREE)
    cap = transitions.free_limit_cap(name, base)
    if cap < base and user:
        g = transitions.grace_for(user, f"limit:{name}")
        if g:
            return int(g.get("value") or base)
    return cap


def limit(user: dict | None, name: str) -> int:
    return tier_limit(name, tier(user), user)


def use(user: dict | None, feature: str) -> None:
    """Record that this account used a feature (decides who is grandfathered if it ever changes)."""
    transitions.record_use(user, feature)


def month_key(now: float | None = None) -> str:
    return time.strftime("%Y-%m", time.gmtime(now or time.time()))


def next_reset(now: float | None = None) -> float:
    t = time.gmtime(now or time.time())
    y, m = (t.tm_year + 1, 1) if t.tm_mon == 12 else (t.tm_year, t.tm_mon + 1)
    return time.mktime((y, m, 1, 0, 0, 0, 0, 0, 0)) - time.timezone


def plan_summary(user: dict | None) -> dict:
    t = tier(user)
    return {"tier": t, "is_pro": t == PRO,
            "features": {k: can(user, k) for k in FEATURES},
            "limits": {k: tier_limit(k, t, user) for k in plan_settings.LIMITS},
            "pro_limits": {k: plan_settings.limit(k, PRO) for k in plan_settings.LIMITS}}
