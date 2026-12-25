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


# ------------------------------------------------------------------ plans, limits and plan changes
def _date_ts(value, end_of_day=True):
    from datetime import datetime, timezone
    d = datetime.strptime(str(value), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return d.timestamp() + (86399 if end_of_day else 0)


@admin_bp.get("/api/plans")
@admin_required(perm="plans.view")
def api_plans():
    from accounts import plan_settings, transitions
    return jsonify({"settings": plan_settings.snapshot(), "transitions": transitions.listing(),
                    "notice_days": transitions.NOTICE_DAYS,
                    "can_manage": staff.role_has(g.admin["role"], "plans.manage")}), 200


@admin_bp.post("/api/plans")
@admin_required(perm="plans.manage")
@csrf_required
def api_plans_update():
    from accounts import plan_settings
    body = request.get_json(silent=True) or {}
    try:
        changes = plan_settings.update(g.admin["actor"], body.get("limits") or {}, body.get("features") or {})
    except plan_settings.SettingsError as exc:
        return jsonify({"error": exc.message}), exc.status
    if changes:
        metadata_db.audit(g.admin["actor"], "plan.settings_changed", "plans", meta={"changes": changes[:20]})
    return jsonify({"settings": plan_settings.snapshot(), "changes": changes}), 200


@admin_bp.get("/api/prices")
@admin_required(perm="plans.view")
def api_prices():
    from accounts import prices
    return jsonify({"prices": prices.snapshot(), "can_manage": staff.role_has(g.admin["role"], "plans.manage")}), 200


@admin_bp.post("/api/prices")
@admin_required(perm="plans.manage")
@csrf_required
def api_prices_update():
    from accounts import prices
    try:
        changes = prices.update(g.admin["actor"], (request.get_json(silent=True) or {}).get("prices") or {})
    except prices.PriceError as exc:
        return jsonify({"error": exc.message}), exc.status
    return jsonify({"prices": prices.snapshot(), "changes": changes}), 200


def _transition_args(body):
    args = {"kind": body.get("kind"), "feature": body.get("feature") or None, "limit": body.get("limit") or None,
            "new_free_limit": body.get("new_free_limit")}
    args["effective_at"] = _date_ts(body["effective"], end_of_day=False) if body.get("effective") else None
    grace = body.get("grace", "same")
    args["grace_until"] = None if grace == "forever" else (_date_ts(body["grace_date"]) if grace == "date" and body.get("grace_date") else 0)
    return args


@admin_bp.post("/api/plans/transitions/preview")
@admin_required(perm="plans.manage")
@csrf_required
def api_transition_preview():
    from accounts import transitions
    try:
        return jsonify(transitions.preview(**_transition_args(request.get_json(silent=True) or {}))), 200
    except ValueError:
        return jsonify({"error": "Use dates like 2027-02-01."}), 400
    except transitions.TransitionError as exc:
        return jsonify({"error": exc.message}), exc.status


@admin_bp.post("/api/plans/transitions")
@admin_required(perm="plans.manage")
@csrf_required
def api_transition_create():
    from accounts import transitions
    body = request.get_json(silent=True) or {}
    try:
        t = transitions.create(g.admin["actor"], title=str(body.get("title") or ""), message=str(body.get("message") or ""),
                               **_transition_args(body))
    except ValueError:
        return jsonify({"error": "Use dates like 2027-02-01."}), 400
    except transitions.TransitionError as exc:
        return jsonify({"error": exc.message}), exc.status
    return jsonify({"transition": t}), 201


@admin_bp.post("/api/plans/transitions/<tid>/cancel")
@admin_required(perm="plans.manage")
@csrf_required
def api_transition_cancel(tid):
    from accounts import transitions
    try:
        return jsonify({"transition": transitions.cancel(g.admin["actor"], tid[:64])}), 200
    except transitions.TransitionError as exc:
        return jsonify({"error": exc.message}), exc.status


@admin_bp.get("/api/plans/transitions/<tid>/people")
@admin_required(perm="plans.view")
def api_transition_people(tid):
    from accounts import transitions
    keep = ("uid", "email", "grace_until", "emailed", "read_at", "created_at")
    rows = [{k: n.get(k) for k in keep} for n in transitions.notices(tid[:64])]
    return jsonify({"people": rows}), 200


@admin_bp.post("/api/users/<uid>/grace")
@admin_required(perm="plans.manage")
@csrf_required
def api_user_grace(uid):
    from accounts import transitions
    body = request.get_json(silent=True) or {}
    try:
        until = None if body.get("until") == "forever" else _date_ts(body.get("until"))
        return jsonify({"grace": transitions.extend_grace(g.admin["actor"], uid[:128], str(body.get("key") or ""), until)}), 200
    except (ValueError, TypeError):
        return jsonify({"error": "Use a date like 2027-06-30."}), 400
    except transitions.TransitionError as exc:
        return jsonify({"error": exc.message}), exc.status


# ------------------------------------------------------------------ institutions (Omixa staff)
def _inst_err(exc):
    return jsonify({"error": exc.message}), exc.status


@admin_bp.get("/api/institutions")
@admin_required(perm="institutions.view")
def api_institutions():
    from accounts import institutions as inst
    return jsonify({"institutions": inst.all_institutions(),
                    "can_manage": staff.role_has(g.admin["role"], "institutions.manage")}), 200


@admin_bp.post("/api/institutions")
@admin_required(perm="institutions.manage")
@csrf_required
def api_institution_create():
    from accounts import institutions as inst
    b = request.get_json(silent=True) or {}
    try:
        until = _date_ts(b["until"]) if b.get("until") else None
        doms = [d for d in str(b.get("domains") or "").replace(",", " ").split() if d]
        return jsonify({"institution": inst.create(g.admin["actor"], str(b.get("name") or ""), str(b.get("short_name") or ""),
                                                   doms, str(b.get("status") or "pilot"), int(b.get("seats") or 0), until,
                                                   str(b.get("contact") or ""))}), 201
    except (TypeError, ValueError):
        return jsonify({"error": "Check the seats and the date."}), 400
    except inst.InstError as exc:
        return _inst_err(exc)


@admin_bp.get("/api/institutions/<iid>")
@admin_required(perm="institutions.view")
def api_institution(iid):
    from accounts import institutions as inst
    try:
        i = inst.get(iid[:40])
    except inst.InstError as exc:
        return _inst_err(exc)
    admins = [m for m in inst._store().rec_find(inst.MEMBERS, {"institution": i["id"], "status": "active", "role": "inst_admin"})]
    return jsonify({"institution": i, "seats_used": inst.seats_used(i["id"]), "paid_up": inst.paid_up(i),
                    "members": len(inst._store().rec_find(inst.MEMBERS, {"institution": i["id"], "status": "active"}, limit=100000)),
                    "admins": [{"email": a.get("email"), "name": a.get("name")} for a in admins],
                    "units": len(inst.units(i["id"])), "payments": inst.payments(i["id"])}), 200


@admin_bp.post("/api/institutions/<iid>")
@admin_required(perm="institutions.manage")
@csrf_required
def api_institution_update(iid):
    from accounts import institutions as inst
    b = request.get_json(silent=True) or {}
    try:
        fields = {k: b[k] for k in ("status", "name", "contact") if k in b}
        if "seats" in b:
            fields["seats"] = int(b["seats"])
        if b.get("until"):
            fields["until"] = _date_ts(b["until"])
        return jsonify({"institution": inst.update(g.admin["actor"], iid[:40], **fields)}), 200
    except (TypeError, ValueError):
        return jsonify({"error": "Check the seats and the date."}), 400
    except inst.InstError as exc:
        return _inst_err(exc)


@admin_bp.post("/api/institutions/<iid>/admin")
@admin_required(perm="institutions.manage")
@csrf_required
def api_institution_admin(iid):
    from accounts import institutions as inst
    try:
        inst.add_admin(g.admin["actor"], iid[:40], str((request.get_json(silent=True) or {}).get("email") or ""))
        return jsonify({"ok": True}), 200
    except inst.InstError as exc:
        return _inst_err(exc)


@admin_bp.post("/api/institutions/<iid>/payments")
@admin_required(perm="institutions.manage")
@csrf_required
def api_institution_payment(iid):
    from accounts import institutions as inst
    b = request.get_json(silent=True) or {}
    try:
        return jsonify({"payment": inst.record_payment(g.admin["actor"], iid[:40], float(b.get("amount") or 0),
                                                       str(b.get("currency") or "NGN"), str(b.get("reference") or ""),
                                                       _date_ts(b.get("period_to")))}), 201
    except (TypeError, ValueError):
        return jsonify({"error": "Check the amount and the date."}), 400
    except inst.InstError as exc:
        return _inst_err(exc)


# ------------------------------------------------------------------ research help (staff and specialists)
def _research_gate():
    if not (staff.role_has(g.admin["role"], "research.view") or staff.role_has(g.admin["role"], "research.work")):
        return jsonify({"error": "Your role doesn't allow this.", "forbidden": True}), 403
    return None


def _svc_err(exc):
    return jsonify({"error": exc.message}), exc.status


@admin_bp.get("/api/research")
@admin_required
def api_research_list():
    from research import services
    gate = _research_gate()
    if gate:
        return gate
    status = request.args.get("status") or None
    specialists = []
    if staff.role_has(g.admin["role"], "research.manage"):
        specialists = [{"uid": s["uid"], "name": s.get("name"), "email": s.get("email")} for s in admin_users.list_staff()
                       if s.get("staff_role") in ("specialist", "admin", "super_admin")]
    return jsonify({"requests": services.staff_list(g.admin, status if status in services.STATUS_LABEL else None),
                    "statuses": services.STATUS_LABEL, "services": {k: v[0] for k, v in services.SERVICES.items()},
                    "can_manage": staff.role_has(g.admin["role"], "research.manage"), "me": g.admin.get("uid"),
                    "specialists": specialists}), 200


@admin_bp.get("/api/research/<rid>")
@admin_required
def api_research_get(rid):
    from research import projects, services
    gate = _research_gate()
    if gate:
        return gate
    try:
        r = services.staff_get(g.admin, rid[:40])
    except services.ServiceError as exc:
        return _svc_err(exc)
    p = projects._store().rec_get(projects.PROJECTS, r["project"]) or {}
    view = services.public_view(r, "staff")
    view["owner_email"] = r.get("owner_email")
    view["project"] = {k: p.get(k) for k in ("title", "level", "field", "stage", "summary")}
    view["datasets"] = [{"id": d["id"], "name": d["name"] + (" (simulated)" if d.get("origin") == "simulated" and "simulated" not in d["name"].lower() else ""), "rows": d["rows"], "columns": d["columns"][:60]}
                        for d in p.get("datasets") or [] if d["id"] in (r.get("share_datasets") or [])]
    view["history"] = r.get("history") or []
    return jsonify({"request": view}), 200


@admin_bp.post("/api/research/<rid>/<action>")
@admin_required
@csrf_required
def api_research_action(rid, action):
    from research import services
    gate = _research_gate()
    if gate:
        return gate
    b = request.get_json(silent=True) or {}
    manage = staff.role_has(g.admin["role"], "research.manage")
    try:
        if action in ("quote", "decline", "assign", "refund") and not manage:
            return jsonify({"error": "Your role doesn't allow this.", "forbidden": True}), 403
        if action == "quote":
            r = services.quote(g.admin, rid, float(b.get("amount") or 0), int(b.get("days") or 0), str(b.get("note") or ""))
        elif action == "decline":
            r = services.decline(g.admin, rid, str(b.get("reason") or ""))
        elif action == "assign":
            r = services.assign(g.admin, rid, str(b.get("specialist") or ""))
        elif action == "refund":
            r = services.record_refund(g.admin, rid, str(b.get("reference") or ""), float(b.get("amount") or 0))
        elif action == "start":
            r = services.start_work(g.admin, rid)
        elif action == "deliver":
            r = services.deliver(g.admin, rid, str(b.get("note") or ""))
        else:
            return jsonify({"error": "Unknown action."}), 404
    except (TypeError, ValueError):
        return jsonify({"error": "Check the numbers."}), 400
    except services.ServiceError as exc:
        return _svc_err(exc)
    return jsonify({"request": services.public_view(r, "staff")}), 200


@admin_bp.post("/api/research/<rid>/files")
@admin_required
@csrf_required
def api_research_upload(rid):
    from research import services
    gate = _research_gate()
    if gate:
        return gate
    try:
        r = services.staff_get(g.admin, rid[:40])
        if r.get("specialist") != g.admin.get("uid"):
            raise services.ServiceError("Only the assigned specialist can add deliverables.", 403)
        if r["status"] not in ("in_progress",):
            raise services.ServiceError("Start the work before adding deliverables.")
        f = request.files.get("file")
        if not f:
            raise services.ServiceError("Choose a file.")
        out = services.add_file(g.admin["actor"], r, "deliverable", f.filename or "deliverable", f.read(25 * 1024 * 1024 + 1))
    except services.ServiceError as exc:
        return _svc_err(exc)
    return jsonify({"file": {k: out[k] for k in ("id", "name", "kind", "size", "at")}}), 201


@admin_bp.get("/api/research/<rid>/files/<fid>")
@admin_required
def api_research_file(rid, fid):
    import io as _io
    from flask import send_file
    from research import services
    gate = _research_gate()
    if gate:
        return gate
    try:
        r = services.staff_get(g.admin, rid[:40])
        if not staff.role_has(g.admin["role"], "research.manage") and r.get("specialist") != g.admin.get("uid"):
            raise services.ServiceError("Not found.", 404)
        data, f = services.file_bytes(r, fid[:40])
    except services.ServiceError as exc:
        return _svc_err(exc)
    metadata_db.audit(g.admin["actor"], "research.file_opened", rid, meta={"file": f["name"]})
    return send_file(_io.BytesIO(data), as_attachment=True, download_name=f["name"])


@admin_bp.get("/api/research/<rid>/datasets/<did>")
@admin_required
def api_research_dataset(rid, did):
    """The assigned specialist downloads a dataset the client chose to share with this request (audited)."""
    import io as _io
    from flask import send_file
    from research import files, projects, services
    gate = _research_gate()
    if gate:
        return gate
    try:
        r = services.staff_get(g.admin, rid[:40])
        if r.get("specialist") != g.admin.get("uid"):
            raise services.ServiceError("Only the assigned specialist can open shared data.", 403)
        if did not in (r.get("share_datasets") or []) or r["status"] not in ("assigned", "in_progress", "revision", "delivered"):
            raise services.ServiceError("Not found.", 404)
        p = projects._store().rec_get(projects.PROJECTS, r["project"]) or {}
        d = next((d for d in p.get("datasets") or [] if d["id"] == did), None)
        if not d:
            raise services.ServiceError("Not found.", 404)
        data = files.get(p["id"], d["file"], d["ext"])
    except services.ServiceError as exc:
        return _svc_err(exc)
    metadata_db.audit(g.admin["actor"], "research.dataset_opened", rid, meta={"dataset": d["name"]})
    return send_file(_io.BytesIO(data), as_attachment=True, download_name=f"{d['name'][:80]}.{d['ext']}")


# ------------------------------------------------------------------ academy (Omixa staff)
def _ac_err(exc):
    return jsonify({"error": exc.message}), exc.status


@admin_bp.get("/api/academy")
@admin_required(perm="academy.view")
def api_academy():
    from academy import courses, learning
    store = courses._store()
    rows = []
    for c in sorted(courses.all_courses(), key=lambda c: -c.get("updated_at", 0)):
        en = store.rec_find(learning.ENROLL, {"course": c["id"]}, limit=100000)
        revenue = sum(((e.get("payment") or {}).get("amount") or 0) for e in en)
        rows.append({**courses.card(c), "review_note": c.get("review_note"), "learners": len(en),
                     "completed": sum(1 for e in en if e.get("completed_at")), "revenue": revenue,
                     "instructor_emails": [(store.get_user(u) or {}).get("email") for u in c.get("instructors") or []]})
    return jsonify({"courses": rows, "categories": courses.categories(), "instructors": courses.instructors(),
                    "can_manage": staff.role_has(g.admin["role"], "academy.manage")}), 200


@admin_bp.post("/api/academy/categories")
@admin_required(perm="academy.manage")
@csrf_required
def api_academy_category():
    from academy import courses
    b = request.get_json(silent=True) or {}
    try:
        if b.get("remove"):
            courses.remove_category(g.admin["actor"], str(b["remove"])[:40])
            return jsonify({"ok": True}), 200
        return jsonify({"category": courses.add_category(g.admin["actor"], b.get("name"))}), 201
    except courses.CourseError as exc:
        return _ac_err(exc)


@admin_bp.post("/api/academy/instructors")
@admin_required(perm="academy.manage")
@csrf_required
def api_academy_instructor():
    from academy import courses
    b = request.get_json(silent=True) or {}
    try:
        return jsonify({"instructor": courses.set_instructor(g.admin["actor"], b.get("email"), bool(b.get("on", True)))}), 200
    except courses.CourseError as exc:
        return _ac_err(exc)


@admin_bp.post("/api/academy/courses/<cid>/status")
@admin_required(perm="academy.manage")
@csrf_required
def api_academy_status(cid):
    from academy import courses
    b = request.get_json(silent=True) or {}
    try:
        return jsonify({"course": courses.card(courses.set_status(g.admin["actor"], cid[:40], str(b.get("status") or ""), b.get("note") or ""))}), 200
    except courses.CourseError as exc:
        return _ac_err(exc)


@admin_bp.post("/api/academy/courses/<cid>/enroll")
@admin_required(perm="academy.manage")
@csrf_required
def api_academy_enroll(cid):
    from academy import courses, learning
    try:
        learning.staff_enroll(g.admin["actor"], cid[:40], (request.get_json(silent=True) or {}).get("email"))
        return jsonify({"ok": True}), 201
    except (courses.CourseError, learning.LearnError) as exc:
        return _ac_err(exc)


# ------------------------------------------------------------------ file storage (Google Drive for lasting files)
@admin_bp.get("/api/storage")
@admin_required(perm="system.view")
def api_storage():
    from storage import gdrive
    import storage as storage_mod
    return jsonify({**gdrive.status(), "default_backend": storage_mod.get_storage().name,
                    "can_manage": g.admin["role"] == staff.SUPER_ADMIN}), 200


@admin_bp.get("/storage/google/start")
@admin_required
def storage_google_start():
    import secrets as _secrets
    from connectors import google
    if g.admin["role"] != staff.SUPER_ADMIN:
        return redirect(url_for("admin.dashboard"))
    if not google.configured():
        return redirect("/admin/?storage=no_google#system")
    state = "st_" + _secrets.token_urlsafe(24)
    session["storage_state"] = state
    return redirect(google.auth_url(state, request.host_url))


@admin_bp.post("/api/storage/disconnect")
@admin_required
@csrf_required
def api_storage_disconnect():
    from storage import gdrive
    if g.admin["role"] != staff.SUPER_ADMIN:
        return jsonify({"error": "Only a Super Admin can change file storage.", "forbidden": True}), 403
    gdrive.disconnect(g.admin["actor"])
    return jsonify({"ok": True}), 200


@admin_bp.post("/api/users/<uid>/pilot")
@admin_required(perm="users.grant")
@csrf_required
def api_user_pilot(uid):
    """Give or end pilot access: {"until": "YYYY-MM-DD" or null, "note": "UniPort pilot"}."""
    from datetime import datetime, timezone
    body = request.get_json(silent=True) or {}
    until = body.get("until")
    ts = None
    if until:
        try:
            ts = datetime.strptime(str(until), "%Y-%m-%d").replace(hour=23, minute=59, tzinfo=timezone.utc).timestamp()
        except ValueError:
            return jsonify({"error": "Use a date like 2027-04-30."}), 400
    try:
        return jsonify(admin_users.grant_pilot(g.admin, uid[:128], ts, str(body.get("note") or ""),
                                               str(body.get("kind") or "pilot"))), 200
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
