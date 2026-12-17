"""
Admin dashboard routes.

Everything under /admin except the login page/post requires a
server-verified admin session (admin_required() below, see
utils/session.attempt_admin_login()) — enforced here, not in the
frontend. Every state-changing POST requires a matching CSRF token
(utils/session.verify_csrf_request()). Only operational metadata is
ever shown (db.py) — never dataset contents.
"""

from __future__ import annotations

import functools
import logging

from flask import Blueprint, Response, g, jsonify, redirect, render_template, request, session, url_for

from utils.security import check_admin_rate_limit, check_login_rate_limit
from utils.session import (
    attempt_admin_login, client_ip, csrf_token, hash_value,
    is_admin, logout_admin, verify_csrf_request,
)
from utils.file_handler import sweep_expired_jobs
import db as metadata_db
from accounts import admin_users, staff
from accounts.admin_users import AdminError

admin_bp = Blueprint("admin", __name__)
logger = logging.getLogger("omixa.admin")


def admin_required(view=None, *, perm: str | None = None):
    """Server-side gate for every admin page and API. `perm` is a permission from accounts/staff.PERMISSIONS;
    without one, any staff role may enter. Works as @admin_required or @admin_required(perm="users.view")."""
    def decorate(fn):
        @functools.wraps(fn)
        def wrapped(*args, **kwargs):
            admin = staff.current_admin()
            api = request.path.startswith("/admin/api/")
            if not admin:
                if api:
                    return jsonify({"error": "Admin sign-in required"}), 401
                return redirect(url_for("admin.login"))
            if perm and not staff.role_has(admin["role"], perm):
                if api:
                    return jsonify({"error": "Your role doesn't allow this.", "forbidden": True}), 403
                return redirect(url_for("admin.dashboard"))
            limited = check_admin_rate_limit()
            if limited:
                return limited
            g.admin = admin
            return fn(*args, **kwargs)
        return wrapped
    return decorate(view) if view is not None else decorate


def csrf_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if not verify_csrf_request():
            return jsonify({"error": "Invalid or missing CSRF token"}), 403
        return view(*args, **kwargs)
    return wrapped


# --------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------

@admin_bp.get("/login")
def login():
    if staff.current_admin():
        return redirect(url_for("admin.dashboard"))
    note = None
    if session.get("uid"):
        note = "The Omixa account you're signed in with doesn't have admin access. Ask a Super Admin to give you a role."
    return render_template("admin/login.html", csrf_token=csrf_token(), error=None, note=note)


@admin_bp.post("/login")
def login_submit():
    limited = check_login_rate_limit()
    if limited:
        return limited

    if not verify_csrf_request():
        return render_template("admin/login.html", csrf_token=csrf_token(), error="Session expired, please try again.", note=None), 400

    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    ip_hash = hash_value(client_ip())

    ok = attempt_admin_login(username, password)
    metadata_db.record_login_attempt(ip_hash, ok)

    if not ok:
        logger.warning("Failed admin login attempt")
        return render_template("admin/login.html", csrf_token=csrf_token(), error="Invalid username or password.", note=None), 401

    metadata_db.audit("operator:" + username, "admin.login", None, meta={"method": "operator"})
    return redirect(url_for("admin.dashboard"))


@admin_bp.post("/logout")
@admin_required
@csrf_required
def logout():
    """Operator: ends the admin session. Staff: signs out of their Omixa account too (same as the site's sign out)."""
    if g.admin["kind"] == "operator":
        logout_admin()
    else:
        from accounts import auth
        auth.sign_out()
    return redirect(url_for("admin.login"))


# --------------------------------------------------------------------
# Dashboard page (server-rendered shell; live figures via /admin/api/*)
# --------------------------------------------------------------------

@admin_bp.get("/")
@admin_required
def dashboard():
    return render_template("admin/dashboard.html", csrf_token=csrf_token(), me=staff.describe(g.admin))


# --------------------------------------------------------------------
# JSON data for the dashboard
# --------------------------------------------------------------------

@admin_bp.get("/api/users")
@admin_required(perm="overview.view")
def api_users():
    """Account counts only (no emails or names). Needs Firebase configured."""
    from accounts.store import get_store
    store = get_store()
    if store is None:
        return jsonify({"available": False}), 200
    try:
        return jsonify({"available": True, **store.user_stats()}), 200
    except Exception:
        return jsonify({"available": False}), 200


@admin_bp.get("/api/stats")
@admin_required(perm="jobs.view")
def api_stats():
    window = request.args.get("window", "all")
    window_seconds = {"24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}.get(window)
    stats = metadata_db.stats_summary(window_seconds=window_seconds)
    return jsonify(stats), 200


@admin_bp.get("/api/jobs")
@admin_required(perm="jobs.view")
def api_jobs():
    status = request.args.get("status") or None
    fmt = request.args.get("format") or None
    q = request.args.get("q") or None
    try:
        limit = min(max(int(request.args.get("limit", 25)), 1), 100)
        offset = max(int(request.args.get("offset", 0)), 0)
    except ValueError:
        return jsonify({"error": "'limit' and 'offset' must be integers"}), 400

    jobs, total = metadata_db.list_jobs(status=status, fmt=fmt, q=q, limit=limit, offset=offset)
    # session_hash is an internal fingerprint, not something the UI needs to show.
    for j in jobs:
        j.pop("session_hash", None)
    return jsonify({"jobs": jobs, "total": total, "limit": limit, "offset": offset}), 200


@admin_bp.get("/api/errors")
@admin_required(perm="system.view")
def api_errors():
    return jsonify({"errors": metadata_db.recent_errors(limit=30)}), 200


@admin_bp.get("/api/feedback")
@admin_required(perm="feedback.view")
def api_feedback():
    """Visitor feedback (newest first) plus rating totals. Optional ?rating=1..5 filter."""
    try:
        limit = min(max(int(request.args.get("limit", 25)), 1), 100)
        offset = max(int(request.args.get("offset", 0)), 0)
        rating = int(request.args["rating"]) if request.args.get("rating") else None
    except ValueError:
        return jsonify({"error": "'limit', 'offset' and 'rating' must be integers"}), 400
    if rating is not None and not 1 <= rating <= 5:
        return jsonify({"error": "'rating' must be between 1 and 5"}), 400
    items, total = metadata_db.list_feedback(rating=rating, limit=limit, offset=offset)
    return jsonify({"items": items, "total": total, "limit": limit, "offset": offset,
                    "summary": metadata_db.feedback_summary()}), 200


@admin_bp.get("/api/logins")
@admin_required(perm="system.view")
def api_logins():
    return jsonify({"attempts": metadata_db.recent_login_attempts(limit=30)}), 200


@admin_bp.post("/api/jobs/purge")
@admin_required(perm="jobs.purge")
@csrf_required
def api_purge():
    """Manually triggers the same expired-job sweep that already runs
    opportunistically on API traffic (utils/file_handler.
    sweep_expired_jobs), for an operator who wants it to happen now
    rather than waiting for the next upload/process/download call."""
    sweep_expired_jobs()
    metadata_db.audit(g.admin["actor"], "jobs.purged", None)
    return jsonify({"status": "ok"}), 200


# --------------------------------------------------------------------
# Staff dashboard v2: overview, users, staff, audit (accounts/admin_users.py)
# --------------------------------------------------------------------

def _err(exc: AdminError):
    return jsonify({"error": str(exc)}), exc.status


def _int_arg(name, default, lo, hi):
    try:
        return min(max(int(request.args.get(name, default)), lo), hi)
    except (TypeError, ValueError):
        return default


def _date_arg(name):
    """'YYYY-MM-DD' (viewer's day start, via tz) -> unix seconds, or None."""
    v = request.args.get(name) or ""
    if not v:
        return None
    try:
        since, until, _ = admin_users.resolve_range("custom", v, v, _int_arg("tz", 0, -840, 840))
    except AdminError:
        return None
    return until if name.endswith("_to") else since


@admin_bp.get("/api/me")
@admin_required
def api_me():
    return jsonify(staff.describe(g.admin)), 200


@admin_bp.get("/api/overview")
@admin_required(perm="overview.view")
def api_overview():
    rng = request.args.get("range", "30d")
    if rng not in admin_users.RANGES:
        rng = "30d"
    try:
        return jsonify(admin_users.overview(g.admin, rng, request.args.get("start", ""), request.args.get("end", ""),
                                            _int_arg("tz", 0, -840, 840))), 200
    except AdminError as exc:
        return _err(exc)


def _user_filters():
    return dict(q=(request.args.get("q") or "")[:120], plan=request.args.get("plan", ""),
                status=request.args.get("status", ""), joined_from=_date_arg("joined_from"),
                joined_to=_date_arg("joined_to"), sort=request.args.get("sort", "newest"))


@admin_bp.get("/api/users/list")
@admin_required(perm="users.view")
def api_users_list():
    try:
        return jsonify(admin_users.list_users(**_user_filters(), limit=_int_arg("limit", 25, 1, 100),
                                              offset=_int_arg("offset", 0, 0, 10**7))), 200
    except AdminError as exc:
        return _err(exc)


@admin_bp.get("/api/users/export.csv")
@admin_required(perm="users.export")
def api_users_export():
    try:
        data = admin_users.list_users(**_user_filters(), limit=10**7, offset=0)
    except AdminError as exc:
        return _err(exc)
    metadata_db.audit(g.admin["actor"], "users.exported", None, meta={"count": data["total"], **{
        k: v for k, v in _user_filters().items() if v}})
    return Response(admin_users.export_csv(data["users"]), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=omixa-users.csv", "Cache-Control": "no-store"})


@admin_bp.get("/api/users/<uid>")
@admin_required(perm="users.view")
def api_user_profile(uid):
    try:
        prof = admin_users.profile(uid[:128], staff.role_has(g.admin["role"], "users.payments"))
    except AdminError as exc:
        return _err(exc)
    metadata_db.audit(g.admin["actor"], "user.viewed", uid[:128])
    return jsonify(prof), 200


@admin_bp.post("/api/users/<uid>/status")
@admin_required(perm="users.view")
@csrf_required
def api_user_status(uid):
    body = request.get_json(silent=True) or {}
    status = body.get("status")
    try:
        current = admin_users.get_user(uid[:128]).get("account_status") or "active"
    except AdminError as exc:
        return _err(exc)
    needed = "users.ban" if "banned" in (status, current) else "users.suspend"
    if not staff.role_has(g.admin["role"], needed):
        return jsonify({"error": "Your role doesn't allow this.", "forbidden": True}), 403
    try:
        return jsonify(admin_users.set_status(g.admin, uid[:128], status, str(body.get("reason") or ""))), 200
    except AdminError as exc:
        return _err(exc)


@admin_bp.post("/api/users/<uid>/delete")
@admin_required(perm="users.delete")
@csrf_required
def api_user_delete(uid):
    body = request.get_json(silent=True) or {}
    try:
        admin_users.delete_user(g.admin, uid[:128], str(body.get("confirm_email") or ""), bool(body.get("acknowledge_paid")))
    except AdminError as exc:
        return _err(exc)
    return jsonify({"status": "deleted"}), 200


@admin_bp.get("/api/staff")
@admin_required(perm="staff.view")
def api_staff():
    try:
        return jsonify({"staff": admin_users.list_staff(), "roles": staff.ROLES,
                        "can_manage": staff.role_has(g.admin["role"], "staff.manage")}), 200
    except AdminError as exc:
        return _err(exc)


@admin_bp.post("/api/staff")
@admin_required(perm="staff.manage")
@csrf_required
def api_staff_set():
    body = request.get_json(silent=True) or {}
    role = body.get("role") or None
    try:
        return jsonify(admin_users.set_role(g.admin, str(body.get("email") or ""), role)), 200
    except AdminError as exc:
        return _err(exc)


@admin_bp.get("/api/audit")
@admin_required(perm="audit.view")
def api_audit():
    rows, total = metadata_db.list_audit(limit=_int_arg("limit", 50, 1, 200), offset=_int_arg("offset", 0, 0, 10**7),
                                         action=(request.args.get("action") or None),
                                         target=(request.args.get("target") or None))
    return jsonify({"items": admin_users.label_audit(rows), "total": total}), 200
