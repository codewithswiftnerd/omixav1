"""
Who is Pro, decided ONLY from the server-side subscription record (never from anything the
browser sends). States: free, pending, active, cancelled (paid up, will not renew), expired.
"""

from __future__ import annotations

import functools
import time

from flask import jsonify

from config import Config

FREE, PRO_MONTHLY, PRO_ANNUAL, PRO_TEAM = "free", "pro_monthly", "pro_annual", "pro_team"
PRO_PILOT = "pro_pilot"
PRO_INSTITUTION = "pro_institution"
PRO_PASS = "pro_pass"
PLAN_DAYS = {PRO_MONTHLY: 31, PRO_ANNUAL: 366, PRO_TEAM: 31}


def effective(user: dict | None, now: float | None = None) -> dict:
    """Plan state as of `now`. Access is time-based, so an expired subscription loses Pro
    on the very next request with no background job needed."""
    now = now or time.time()
    user = user or {}
    plan = user.get("plan") or FREE
    status = user.get("subscription_status") or FREE
    expires = user.get("subscription_expires")
    is_pro = plan in PLAN_DAYS and status in ("active", "cancelled") and bool(expires) and expires > now
    if plan in PLAN_DAYS and status in ("active", "cancelled") and not is_pro:
        status = "expired"
    if not is_pro and status not in ("pending", "expired"):
        status = FREE if plan == FREE else status
    # Team members: Pro while the team owner's Team plan is paid up (accounts/teams.py keeps team_until in step).
    team_member = bool(not is_pro and user.get("team_owner") and (user.get("team_until") or 0) > now)
    if team_member:
        return {"plan": "pro_team_member", "billing_plan": plan, "status": "active", "is_pro": True,
                "start": user.get("team_joined_at"), "expires": user.get("team_until"), "renews": False,
                "payment_failed": False, "team_owner": user.get("team_owner")}
    # Project pass: Pro for one project season, paid once (accounts/passes.py). Never renews.
    if not is_pro and (user.get("pass_until") or 0) > now:
        return {"plan": PRO_PASS, "billing_plan": plan, "status": "active", "is_pro": True,
                "start": user.get("pass_bought_at"), "expires": user.get("pass_until"), "renews": False,
                "payment_failed": False}
    # Institution seats (Omixa Institutions): Pro while the university's pilot or paid period runs.
    if not is_pro and (user.get("inst_seat_until") or 0) > now:
        return {"plan": PRO_INSTITUTION, "billing_plan": plan, "status": "active", "is_pro": True,
                "start": None, "expires": user.get("inst_seat_until"), "renews": False,
                "payment_failed": False, "institution": user.get("institution")}
    # Pilot seats (e.g. a university pilot): Pro until an end date set by Omixa staff in the admin dashboard.
    if not is_pro and (user.get("pilot_until") or 0) > now:
        return {"plan": PRO_PILOT, "billing_plan": plan, "status": "active", "is_pro": True,
                "start": user.get("pilot_granted_at"), "expires": user.get("pilot_until"), "renews": False,
                "payment_failed": False, "pilot_note": user.get("pilot_note") or ""}
    return {
        "plan": plan if is_pro else FREE,
        "billing_plan": plan,
        "status": status,
        "is_pro": is_pro,
        "start": user.get("subscription_start"),
        "expires": expires,
        "renews": bool(is_pro and status == "active"),
        "payment_failed": bool(user.get("last_payment_failed_at") and user.get("last_payment_failed_at") > (user.get("last_payment_at") or 0)),
    }


def max_upload_bytes(is_pro: bool, user: dict | None = None) -> int:
    """Per-plan file size (admin-configurable, never above the server's OMIXA_MAX_UPLOAD_MB cap)."""
    from accounts import features
    mb = features.tier_limit("data.file_mb", "pro" if is_pro else "free", user)
    return min(mb * 1024 * 1024, Config.MAX_CONTENT_LENGTH)


def pro_required(view):
    """Server-side gate. 401 = sign in, 402 = needs Pro, 503 = accounts not available."""
    from accounts.auth import current_user_record

    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        user, err = current_user_record()
        if err:
            return err
        if not effective(user)["is_pro"]:
            return jsonify({"error": "This feature is available with Omixa Pro.", "upgrade_required": True}), 402
        return view(*args, **kwargs)
    return wrapped
