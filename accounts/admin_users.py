"""
User management and overview figures for the admin dashboard (routes/admin.py). Server-side only.

Data sources, all real:
  accounts  -> the account store (Firestore in production): users/{uid}, payments/{ref}
  activity  -> the metadata database (db.py): jobs, batches, usage_daily, audit_log
Only account and operational metadata is ever shown. File contents are never read here.

The whole user list is read at once and cached briefly: Omixa's account count is small, and Firestore has no
text search, so filtering and sorting happen here in Python.
"""

from __future__ import annotations

import csv
import io
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import db as metadata_db
from accounts import staff
from accounts.entitlements import effective
from accounts.store import get_store

_CACHE_SECONDS = 45
_cache = {"at": 0.0, "users": None}
_cache_lock = threading.Lock()

STATUSES = ("active", "suspended", "banned")


class AdminError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _store():
    store = get_store()
    if store is None:
        raise AdminError("Accounts are not set up on this server yet (Firebase variables missing).", 503)
    return store


def all_users(fresh: bool = False) -> list[dict]:
    store = _store()
    with _cache_lock:
        if not fresh and _cache["users"] is not None and time.time() - _cache["at"] < _CACHE_SECONDS:
            return _cache["users"]
    users = store.list_users()
    with _cache_lock:
        _cache.update(at=time.time(), users=users)
    return users


def invalidate_cache() -> None:
    with _cache_lock:
        _cache.update(at=0.0, users=None)


def summary(user: dict, now: Optional[float] = None) -> dict:
    """The safe, list-sized view of an account (no payment identifiers, no tokens)."""
    eff = effective(user, now)
    return {
        "uid": user.get("uid"),
        "email": user.get("email"),
        "name": user.get("name"),
        "provider": user.get("provider"),
        "email_verified": bool(user.get("email_verified")),
        "created_at": user.get("created_at"),
        "last_seen": user.get("last_seen"),
        "plan": eff["plan"],
        "billing_plan": eff.get("billing_plan"),
        "is_pro": eff["is_pro"],
        "plan_status": eff["status"],
        "expires": eff["expires"],
        "status": user.get("account_status") or "active",
        "staff_role": staff.role_of_user(user),
        "team_owner": user.get("team_owner"),
        "pilot_until": user.get("pilot_until"),
        "pilot_note": user.get("pilot_note"),
        "pilot_kind": user.get("pilot_kind"),
        "grace": user.get("grace") or {},
    }


def _matches(s: dict, q: str) -> bool:
    q = q.lower()
    return any(q in (s.get(k) or "").lower() for k in ("email", "name", "uid"))


def list_users(q: str = "", plan: str = "", status: str = "", joined_from: Optional[float] = None,
               joined_to: Optional[float] = None, sort: str = "newest", limit: int = 25, offset: int = 0) -> dict:
    now = time.time()
    rows = [summary(u, now) for u in all_users()]
    total_all = len(rows)
    if q:
        rows = [r for r in rows if _matches(r, q.strip())]
    if plan == "pro":
        rows = [r for r in rows if r["is_pro"]]
    elif plan == "free":
        rows = [r for r in rows if not r["is_pro"]]
    elif plan == "staff":
        rows = [r for r in rows if r["staff_role"]]
    if status in STATUSES:
        rows = [r for r in rows if r["status"] == status]
    if joined_from is not None:
        rows = [r for r in rows if (r["created_at"] or 0) >= joined_from]
    if joined_to is not None:
        rows = [r for r in rows if (r["created_at"] or 0) < joined_to]
    keys = {
        "newest": (lambda r: -(r["created_at"] or 0)),
        "oldest": (lambda r: (r["created_at"] or 0)),
        "active": (lambda r: -(r["last_seen"] or 0)),
        "email": (lambda r: (r["email"] or "~").lower()),
    }
    rows.sort(key=keys.get(sort, keys["newest"]))
    total = len(rows)
    return {"users": rows[offset:offset + limit], "total": total, "total_all": total_all,
            "limit": limit, "offset": offset}


def get_user(uid: str) -> dict:
    user = _store().get_user(uid)
    if not user:
        raise AdminError("No account with that id.", 404)
    return user


def profile(uid: str, can_see_payments: bool) -> dict:
    user = get_user(uid)
    out = summary(user)
    out.update({
        "subscription_start": user.get("subscription_start"),
        "renews": effective(user)["renews"],
        "cancelled_at": user.get("cancelled_at"),
        "last_payment_at": user.get("last_payment_at"),
        "last_payment_failed_at": user.get("last_payment_failed_at"),
        "status_reason": user.get("status_reason"),
        "status_changed_at": user.get("status_changed_at"),
        "team_until": user.get("team_until"),
    })
    jobs, counts = metadata_db.jobs_for_owner(uid, limit=15)
    for j in jobs:
        j.pop("session_hash", None)
    usage = metadata_db.usage_totals(uid)
    try:
        profiles = _store().count_profiles(uid)
    except Exception:
        profiles = None
    activity, _ = metadata_db.list_audit(limit=30, target=uid)
    label_audit(activity)
    out["usage"] = {"jobs_by_status": counts, "recent_jobs": jobs, "quality_profiles": profiles,
                    "rows_processed": usage.get("rows_processed"), "bytes_uploaded": usage.get("bytes_uploaded"),
                    "jobs_counted": usage.get("jobs"), "last_active_day": usage.get("last_day")}
    out["admin_history"] = activity
    if can_see_payments:
        out["payments"] = [_payment_view(p) for p in _store().list_payments(uid=uid, limit=100)]
    return out


def _payment_view(p: dict) -> dict:
    amount = p.get("amount")
    return {"reference": p.get("reference"), "plan": p.get("plan"), "status": p.get("status") or (
        "paid" if p.get("processed") else "initiated"), "amount": (amount / 100) if isinstance(amount, (int, float)) else None,
            "currency": p.get("currency"), "paid_at": p.get("paid_at") or p.get("processed_at"), "uid": p.get("uid")}


def label_audit(rows: list[dict]) -> list[dict]:
    """Adds readable who/what labels (emails instead of raw account ids) to audit rows."""
    try:
        emails = {u.get("uid"): u.get("email") or u.get("name") for u in all_users()}
    except AdminError:
        emails = {}
    for r in rows:
        actor = r.get("actor") or ""
        if actor.startswith("staff:"):
            r["actor_label"] = emails.get(actor[6:]) or "A staff member (account removed)"
        elif actor.startswith("operator:"):
            r["actor_label"] = f"Operator login ({actor[9:]})"
        elif actor == "paystack":
            r["actor_label"] = "Paystack"
        else:
            r["actor_label"] = actor or "System"
        if r.get("target") in emails:
            r["target_label"] = emails[r["target"]]
        elif r.get("target"):
            r["target_label"] = (r.get("meta") or {}).get("email") or None
    return rows


# --------------------------------------------------------------------------------------------- account actions

def _guard_target(admin: dict, user: dict, action: str) -> None:
    if admin.get("uid") and admin["uid"] == user.get("uid"):
        raise AdminError("You can't do that to your own account.", 403)
    role = staff.role_of_user(user)
    if role == staff.SUPER_ADMIN and staff.is_owner_email(user.get("email")):
        raise AdminError("This is an owner account (set in OMIXA_SUPER_ADMIN_EMAILS). Remove it there first.", 403)
    if role and admin["role"] != staff.SUPER_ADMIN:
        raise AdminError("Only a Super Admin can do that to a staff account.", 403)


def set_status(admin: dict, uid: str, status: str, reason: str = "") -> dict:
    if status not in STATUSES:
        raise AdminError("Unknown status.")
    store = _store()
    user = get_user(uid)
    _guard_target(admin, user, status)
    before = user.get("account_status") or "active"
    if before == status:
        return summary(user)
    fields = {"account_status": status, "status_reason": (reason or "").strip()[:300] or None,
              "status_changed_at": time.time(), "status_changed_by": admin["actor"]}
    if status in ("suspended", "banned"):
        # Rotating the session epoch signs the person out everywhere at once (accounts/auth.current_user_record).
        import secrets
        fields["session_epoch"] = secrets.token_hex(8)
        if user.get("staff_role"):
            fields["staff_role"] = None
    store.upsert_user(uid, fields)
    store.set_sign_in_disabled(uid, status != "active")
    action = {"active": "user.restored", "suspended": "user.suspended", "banned": "user.banned"}[status]
    metadata_db.audit(admin["actor"], action, uid, meta={"from": before, "reason": fields["status_reason"],
                                                         "email": user.get("email")})
    invalidate_cache()
    return summary(store.get_user(uid))


GRANT_KINDS = {"pilot": "Pilot", "make_good": "Making up for a problem", "partner": "Partner", "staff": "Omixa staff"}


def grant_pilot(admin: dict, uid: str, until: float | None, note: str = "", kind: str = "pilot") -> dict:
    """Free Pro until a date, no payment (pilots such as UniPort, making up for an outage, partners, staff).
    until=None ends it now. A paid subscription is never touched: it carries on underneath."""
    if kind not in GRANT_KINDS:
        raise AdminError("Choose why you're giving free Pro.")
    store = _store()
    user = get_user(uid)
    if (user.get("account_status") or "active") != "active":
        raise AdminError("Restore this account before giving it pilot access.")
    now = time.time()
    if until is not None and not (now < until <= now + 400 * 86400):
        raise AdminError("Choose an end date in the next 13 months.")
    note = (note or "").strip()[:120]
    if until and len(note) < 3:
        raise AdminError("Add a short note saying why (it goes in the audit log).")
    fields = {"pilot_until": until, "pilot_note": note or None, "pilot_kind": kind if until else None,
              "pilot_granted_at": now if until else user.get("pilot_granted_at"), "pilot_granted_by": admin["actor"]}
    store.upsert_user(uid, fields)
    metadata_db.audit(admin["actor"], "user.pilot_granted" if until else "user.pilot_removed", uid,
                      meta={"until": time.strftime("%Y-%m-%d", time.gmtime(until)) if until else None, "why": GRANT_KINDS[kind],
                            "note": note or None, "email": user.get("email")})
    invalidate_cache()
    return summary(store.get_user(uid))


def delete_user(admin: dict, uid: str, confirm_email: str, acknowledge_paid: bool = False) -> None:
    store = _store()
    user = get_user(uid)
    _guard_target(admin, user, "delete")
    email = (user.get("email") or "").strip().lower()
    if not email or (confirm_email or "").strip().lower() != email:
        raise AdminError("Type the account's email address exactly to confirm.")
    eff = effective(user)
    if eff["is_pro"] and eff["plan"] not in ("pro_team_member", "pro_pilot", "pro_institution") and not acknowledge_paid:
        raise AdminError("This account has an active paid plan. Tick the box to confirm you still want to delete it.", 409)
    if user.get("team_owner") is None and any(u.get("team_owner") == uid for u in all_users(fresh=True)):
        raise AdminError("This account owns a Team with members. Remove its members first.", 409)
    from research import projects as research_projects
    research_projects.forget_user(uid)      # before the account goes: its projects, dataset files and history
    store.delete_user_everything(uid)
    metadata_db.forget_user_metadata(uid)
    metadata_db.audit(admin["actor"], "user.deleted", uid, meta={"email_domain": email.split("@")[-1],
                                                                 "had_paid_plan": bool(eff["is_pro"])})
    invalidate_cache()


def export_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["uid", "email", "name", "status", "plan", "is_pro", "plan_expires", "staff_role",
                "joined", "last_seen", "sign_in_method", "email_verified"])

    def iso(ts):
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M") if ts else ""
    for r in rows:
        w.writerow([r["uid"], r["email"] or "", _csv_safe(r["name"]), r["status"], r["plan"], "yes" if r["is_pro"] else "no",
                    iso(r["expires"]), r["staff_role"] or "", iso(r["created_at"]), iso(r["last_seen"]),
                    r["provider"] or "", "yes" if r["email_verified"] else "no"])
    return buf.getvalue()


def _csv_safe(value) -> str:
    """Stops spreadsheet formula injection when the CSV is opened in Excel (a name like '=HYPERLINK(...)')."""
    v = str(value or "")
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


# --------------------------------------------------------------------------------------------------- staff

def list_staff() -> list[dict]:
    return [summary(u) for u in all_users() if staff.role_of_user(u)]


def set_role(admin: dict, email: str, role: Optional[str]) -> dict:
    if admin["role"] != staff.SUPER_ADMIN:
        raise AdminError("Only a Super Admin can change staff roles.", 403)
    if role is not None and role not in staff.ROLES:
        raise AdminError("Unknown role.")
    store = _store()
    email = (email or "").strip().lower()
    user = next((u for u in all_users(fresh=True) if (u.get("email") or "").lower() == email), None)
    if not user:
        raise AdminError("No Omixa account uses that email. Ask them to sign in to Omixa once, then try again.", 404)
    if admin.get("uid") == user["uid"]:
        raise AdminError("You can't change your own role.", 403)
    if staff.is_owner_email(email):
        raise AdminError("Owner accounts are always Super Admin (set in OMIXA_SUPER_ADMIN_EMAILS).", 403)
    if (user.get("account_status") or "active") != "active":
        raise AdminError("Restore this account before giving it a role.", 409)
    before = user.get("staff_role")
    store.upsert_user(user["uid"], {"staff_role": role})
    metadata_db.audit(admin["actor"], "staff.role_changed", user["uid"], meta={"email": email, "from": before, "to": role})
    invalidate_cache()
    return summary(store.get_user(user["uid"]))


# ------------------------------------------------------------------------------------------------- overview

RANGES = ("today", "yesterday", "7d", "30d", "90d", "year", "all", "custom")


def resolve_range(name: str, start: str = "", end: str = "", tz_offset_min: int = 0) -> tuple[float, float, str]:
    """[since, until) in unix seconds for a named range, in the viewer's time zone (offset from the browser)."""
    tz = timezone(timedelta(minutes=-max(-840, min(840, tz_offset_min))))
    now = datetime.now(tz)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_now = now.timestamp() + 1
    if name == "today":
        return today.timestamp(), end_now, "Today"
    if name == "yesterday":
        return (today - timedelta(days=1)).timestamp(), today.timestamp(), "Yesterday"
    if name in ("7d", "30d", "90d"):
        days = int(name[:-1])
        return (today - timedelta(days=days - 1)).timestamp(), end_now, f"Last {days} days"
    if name == "year":
        return today.replace(month=1, day=1).timestamp(), end_now, "This year"
    if name == "custom":
        try:
            a = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=tz)
            b = datetime.strptime(end, "%Y-%m-%d").replace(tzinfo=tz) + timedelta(days=1)
        except ValueError:
            raise AdminError("Pick a start and end date.")
        if b <= a:
            raise AdminError("The end date must be on or after the start date.")
        if (b - a).days > 3660:
            raise AdminError("That range is too long.")
        return a.timestamp(), b.timestamp(), f"{start} to {end}"
    return 0.0, end_now, "All time"


def _buckets(since: float, until: float, tz: timezone) -> tuple[list[tuple[float, str]], str]:
    """Bucket starts and labels: daily up to 92 days, weekly up to ~2 years, then monthly."""
    start = datetime.fromtimestamp(since, tz)
    end = datetime.fromtimestamp(until, tz)
    span = (end - start).days
    out = []
    if span <= 92:
        d = start.replace(hour=0, minute=0, second=0, microsecond=0)
        while d < end:
            out.append((d.timestamp(), d.strftime("%d %b")))
            d += timedelta(days=1)
        return out, "day"
    if span <= 750:
        d = start.replace(hour=0, minute=0, second=0, microsecond=0)
        d -= timedelta(days=d.weekday())
        while d < end:
            out.append((d.timestamp(), d.strftime("%d %b")))
            d += timedelta(days=7)
        return out, "week"
    d = start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    while d < end:
        out.append((d.timestamp(), d.strftime("%b %Y")))
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out, "month"


def _bucketize(starts: list[float], values: list[tuple[float, float]]) -> list[float]:
    import bisect
    counts = [0.0] * len(starts)
    for ts, v in values:
        i = bisect.bisect_right(starts, ts) - 1
        if 0 <= i < len(counts):
            counts[i] += v
    return counts


def overview(admin: dict, range_name: str, start: str = "", end: str = "", tz_offset_min: int = 0) -> dict:
    since, until, label = resolve_range(range_name, start, end, tz_offset_min)
    tz = timezone(timedelta(minutes=-max(-840, min(840, tz_offset_min))))
    now = time.time()
    out: dict = {"range": {"name": range_name, "label": label, "since": since, "until": until}}

    # accounts
    accounts_ok = True
    try:
        users = all_users()
    except AdminError as exc:
        users, accounts_ok = [], False
        out["accounts_error"] = str(exc)
    if since == 0 and users:   # "all time" starts at the first account or job, not 1970
        first = min((u.get("created_at") or now) for u in users)
        since_for_series = min(first, now - 6 * 86400)
    else:
        since_for_series = since or now - 29 * 86400
    sums = [summary(u, now) for u in users]
    out["accounts"] = {
        "available": accounts_ok,
        "total": len(sums),
        "new": sum(1 for s in sums if since <= (s["created_at"] or 0) < until),
        "active": sum(1 for s in sums if since <= (s["last_seen"] or 0) < until),
        "pro_now": sum(1 for s in sums if s["is_pro"]),
        "free_now": sum(1 for s in sums if not s["is_pro"]),
        "suspended": sum(1 for s in sums if s["status"] != "active"),
        "staff": sum(1 for s in sums if s["staff_role"]),
    }

    # processing (metadata db)
    st = metadata_db.stats_summary(since=since, until=until)
    points = metadata_db.job_points(since_for_series if since == 0 else since, until)
    out["processing"] = {
        "jobs": st.get("total_jobs", 0),
        "succeeded": st.get("processing_success_count", 0),
        "failed": st.get("processing_failure_count", 0),
        "success_rate": st.get("processing_success_rate_pct"),
        "avg_ms": st.get("avg_processing_ms"),
        "avg_score_before": st.get("avg_quality_score_before"),
        "avg_score_after": st.get("avg_quality_score_after"),
        "rows": sum((p.get("rows_in") or 0) for p in points),
        "batches": metadata_db.batch_count(since, until),
        "errors": st.get("error_count", 0),
        "by_format": st.get("by_format", {}),
        "top_issues": st.get("top_issues", [])[:6],
    }

    # trend series
    series_since = since_for_series if since == 0 else since
    buckets, unit = _buckets(series_since, until, tz)
    starts = [b[0] for b in buckets]
    out["series"] = {
        "unit": unit, "labels": [b[1] for b in buckets],
        "signups": _bucketize(starts, [((s["created_at"] or 0), 1) for s in sums]),
        "jobs": _bucketize(starts, [(p["created_at"], 1) for p in points]),
        "failed": _bucketize(starts, [(p["created_at"], 1) for p in points if p["status"] == "failed"]),
    }

    # money (only for roles that may see it)
    if staff.role_has(admin["role"], "revenue.view") and accounts_ok:
        try:
            pays = [p for p in _store().list_payments(since=since, until=until) if p.get("processed")]
        except Exception:
            pays = []
        totals: dict[str, float] = {}
        for p in pays:
            if isinstance(p.get("amount"), (int, float)):
                cur = (p.get("currency") or "NGN").upper()
                totals[cur] = totals.get(cur, 0) + p["amount"] / 100
        main_cur = max(totals, key=totals.get) if totals else "NGN"
        out["revenue"] = {
            "payments": len(pays), "by_currency": {k: round(v, 2) for k, v in totals.items()}, "currency": main_cur,
            "series": _bucketize(starts, [((p.get("paid_at") or 0), (p.get("amount") or 0) / 100) for p in pays
                                          if (p.get("currency") or "NGN").upper() == main_cur]),
            "recent": [_payment_view(p) for p in pays[:6]],
        }
        emails = {u.get("uid"): u.get("email") for u in users}
        for r in out["revenue"]["recent"]:
            r["email"] = emails.get(r.get("uid"))

    out["recent_signups"] = sorted(sums, key=lambda s: -(s["created_at"] or 0))[:6]
    if staff.role_has(admin["role"], "audit.view"):
        rows = [r for r in metadata_db.list_audit(limit=60)[0] if r.get("action") != "user.viewed"][:8]
        out["recent_activity"] = label_audit(rows)
    return out
