import json

from flask import Blueprint, render_template

from config import Config

pages_bp = Blueprint("pages", __name__)


def _price(name: str) -> int:
    from accounts import prices
    return prices.get(name)


def _lim(name: str, tier: str) -> int:
    from accounts import features
    from config import Config as _C
    v = features.tier_limit(name, tier)
    return min(v, _C.MAX_CONTENT_LENGTH // (1024 * 1024)) if name == "data.file_mb" else v


def product_facts() -> dict:
    """ONE place the marketing pages read their numbers from, so FAQ/pricing/batch copy can never
    drift from what the backend enforces."""
    return {
        "free_mb": _lim("data.file_mb", "free"), "pro_mb": _lim("data.file_mb", "pro"),
        "ttl_minutes": max(1, Config.JOB_TTL_SECONDS // 60),
        "batch_hours": round(Config.BATCH_RETENTION_SECONDS / 3600, 1),
        "batch_files": Config.BATCH_MAX_FILES, "batch_total_mb": Config.BATCH_MAX_TOTAL_MB,
        "max_rows": f"{Config.MAX_ROWS:,}", "max_cells": f"{Config.MAX_CELLS:,}",
        "batch_enabled": Config.PROCESSING_MODE == "queue",
        "free_cleans": _lim("data.cleans_per_day", "free"),
        "qn_free_live": _lim("forms.live", "free"), "qn_pro_live": _lim("forms.live", "pro"),
        "pass_price": _price("pass.price"), "pass_months": max(1, round(_price("pass.days") / 30)),
        "qn_free_responses": f"{_lim('forms.responses_per_month', 'free'):,}",
        "qn_pro_responses": f"{_lim('forms.responses_per_month', 'pro'):,}",
    }


def _remember_invite():
    """?ref=CODE on any page: keep the invite code until the visitor creates an account (see accounts/auth.sign_in)."""
    from flask import request, session
    code = request.args.get("ref", "")
    if code and len(code) <= 20 and code.isalnum():
        session["ref"] = code


@pages_bp.get("/")
def landing():
    _remember_invite()
    return render_template("landing.html", **product_facts())


_STAND_IN = {"hero": "live-form", "results": "thesis", "forms": "review"}      # shown if a photo can't be fetched


@pages_bp.get("/photos/<name>.jpg")
def photo(name):
    from flask import abort, redirect, send_file, url_for
    from utils import photos
    if name not in photos.PHOTOS:
        abort(404)
    where = photos.path(name)
    if where is None:
        r = redirect(url_for("static", filename=f"img/showcase/{_STAND_IN[name]}.webp"))
        r.headers["Cache-Control"] = "no-store"
        return r
    r = send_file(where, mimetype="image/jpeg", conditional=True)
    r.headers["Cache-Control"] = "public, max-age=604800"
    return r


@pages_bp.get("/batch")
def batch():
    """Server-rendered: Free/anonymous visitors get the upgrade state and NO upload UI at all."""
    from accounts import auth
    from routes.batches import limits
    from routes.cleaning import server_side_is_pro
    facts = product_facts()
    if not auth.current_uid():
        state = "signed_out"
    elif not server_side_is_pro():
        state = "free"
    elif not facts["batch_enabled"]:
        state = "unavailable"
    else:
        state = "pro"
    from cleaning.phone_formats import COUNTRIES   # the one canonical list (all supported phone countries)
    countries = sorted(((code, c["name"]) for code, c in COUNTRIES.items()), key=lambda x: x[1])
    return render_template("batch.html", state=state, limits=limits(), countries=countries, **facts)


@pages_bp.get("/pricing")
def pricing():
    from accounts import paystack, prices
    from utils import fx
    m, a = Config.PRICE_USD_MONTHLY, Config.PRICE_USD_ANNUAL
    ngn = fx.ngn_prices()   # naira = dollar price x today's rate; falls back to the fixed OMIXA_PRICE_NGN_* values
    return render_template(
        "pricing.html", usd_monthly=m, usd_annual=a, saves=round(m * 12 - a, 2),
        months_free=round((m * 12 - a) / m, 1) if m else 0,
        ngn_monthly=ngn["monthly"], ngn_annual=ngn["annual"],
        ngn_is_live=ngn["source"] in (fx.LIVE, fx.CACHED), fx_credit=fx.attribution_required() and ngn["rate"] is not None,
        payments_available=paystack.payments_configured(), usd_team=Config.PRICE_USD_TEAM, team_seats=Config.TEAM_SEATS,
        ngn_team=ngn.get("team"), team_available=bool(Config.PAYSTACK_PLAN_TEAM), **product_facts(),
        passes=prices.passes(), team_price=prices.get("team.price"), subscriptions_on=prices.subscriptions_on() and paystack.configured(),
    )


@pages_bp.get("/login")
def login():
    _remember_invite()
    try:
        cfg = json.loads(Config.FIREBASE_WEB_CONFIG_JSON) if Config.FIREBASE_WEB_CONFIG_JSON else {}
    except ValueError:
        cfg = {}
    return render_template("login.html", firebase_config=cfg)


@pages_bp.get("/dashboard")
def dashboard():
    return render_template("dashboard.html", **product_facts())


@pages_bp.get("/profiles/new")
def profile_new():
    return render_template("profile_edit.html", pid="")


@pages_bp.get("/profiles/<pid>")
def profile_edit(pid):
    return render_template("profile_edit.html", pid=pid)


@pages_bp.get("/sessions/<sid>")
def session_view(sid):
    return render_template("session.html", sid=sid)
