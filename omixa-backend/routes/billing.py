import json
import logging
import uuid

from flask import Blueprint, jsonify, redirect, request, url_for

from accounts import auth, paystack
from accounts.entitlements import PRO_ANNUAL, PRO_MONTHLY, effective
from accounts.store import get_store
from config import Config
from accounts.entitlements import max_upload_bytes

billing_bp = Blueprint("billing", __name__)
logger = logging.getLogger("omixa.billing")
_client = paystack.PaystackClient()


def set_client_for_tests(client):
    global _client
    _client = client


def _base_url():
    return Config.PUBLIC_BASE_URL or request.host_url.rstrip("/")


@billing_bp.get("/plans")
def plans():
    from utils import fx
    ngn = fx.ngn_prices()   # dollars are the price; naira follows the live rate (see utils/fx.py)
    return jsonify({
        "free": {"max_upload_mb": max_upload_bytes(False) // (1024 * 1024)},
        "pro_monthly": {"usd": Config.PRICE_USD_MONTHLY, "ngn": ngn["monthly"]},
        "pro_annual": {"usd": Config.PRICE_USD_ANNUAL, "ngn": ngn["annual"],
                       "saves_usd": round(Config.PRICE_USD_MONTHLY * 12 - Config.PRICE_USD_ANNUAL, 2)},
        "pro_team": {"usd": Config.PRICE_USD_TEAM, "ngn": ngn.get("team"), "seats": Config.TEAM_SEATS,
                     "available": bool(Config.PAYSTACK_PLAN_TEAM)},
        "ngn_rate": ngn["rate"],
        "payments_available": paystack.payments_configured(), "subscriptions_available": paystack.configured(),
    }), 200


@billing_bp.post("/checkout")
def checkout():
    user, err = auth.current_user_record()
    if err:
        return err
    if not paystack.configured():
        return jsonify({"error": "Payments are not available yet."}), 503
    plan = (request.get_json(silent=True) or {}).get("plan")
    from accounts import prices
    if plan in (PRO_MONTHLY, PRO_ANNUAL) and not prices.subscriptions_on():
        return jsonify({"error": "Auto-renew isn’t offered right now. Choose a pass instead: you pay once and it never renews.",
                        "use_pass": True}), 409
    if plan not in (PRO_MONTHLY, PRO_ANNUAL) and not (plan == "pro_team" and Config.PAYSTACK_PLAN_TEAM):
        return jsonify({"error": "Choose monthly, annual or team."}), 400
    if not user.get("email"):
        return jsonify({"error": "Your account needs an email address to subscribe."}), 400
    eff = effective(user)
    replaces = None
    if eff["is_pro"] and eff.get("renews") and user.get("paystack_subscription_code"):
        if eff["plan"] == plan:
            return jsonify({"error": "You're already on this plan and it renews by itself.", "same_plan": True}), 409
        replaces = user["paystack_subscription_code"]       # switched off once the new plan's first payment succeeds
    reference = "omx_" + uuid.uuid4().hex
    paystack.ensure_plan_price(_client, plan)   # keeps the charged naira amount in step with the dollar price; never raises
    try:
        data = _client.initialize(email=user["email"], plan=plan, uid=user["uid"], reference=reference,
                                  callback_url=_base_url() + url_for("billing.checkout_return"))
    except Exception:
        logger.exception("Paystack initialize failed")
        return jsonify({"error": "Could not start checkout. Please try again."}), 502
    store = get_store()
    store.put_payment(reference, {"uid": user["uid"], "plan": plan, "status": "initiated",
                                  **({"replaces": replaces} if replaces else {})})
    if not effective(user)["is_pro"]:
        store.upsert_user(user["uid"], {"subscription_status": "pending"})
    return jsonify({"authorization_url": data["authorization_url"], "reference": reference,
                    "switching": bool(replaces)}), 200


@billing_bp.get("/return")
def checkout_return():
    """Paystack sends the browser here after payment. We never trust the query string: the
    transaction is re-verified with Paystack and must belong to the signed-in user."""
    reference = (request.args.get("reference") or request.args.get("trxref") or "").strip()
    uid = auth.current_uid()
    if not reference or not uid:
        return redirect("/dashboard?payment=unknown")
    store = get_store()
    if store is None:
        return redirect("/dashboard?payment=unavailable")
    record = store.get_payment(reference)
    if not record or record.get("uid") != uid:
        return redirect("/dashboard?payment=unknown")
    try:
        data = _client.verify(reference)
    except Exception:
        logger.exception("Paystack verify failed")
        return redirect("/dashboard?payment=pending")
    if (data.get("metadata") or {}).get("uid") != uid:
        return redirect("/dashboard?payment=unknown")
    if data.get("status") == "success":
        paystack.apply_charge_success(store, data)
        return redirect("/dashboard?payment=success")
    if data.get("status") in ("failed", "abandoned"):
        store.upsert_user(uid, {"last_payment_failed_at": __import__("time").time()})
        user = store.get_user(uid) or {}
        if user.get("subscription_status") == "pending":
            store.upsert_user(uid, {"subscription_status": "free" if not user.get("subscription_expires") else "expired"})
        return redirect("/dashboard?payment=failed")
    return redirect("/dashboard?payment=pending")


@billing_bp.post("/webhook")
def webhook():
    raw = request.get_data()
    if not paystack.verify_signature(raw, request.headers.get("x-paystack-signature")):
        return jsonify({"error": "bad signature"}), 401
    store = get_store()
    if store is None:
        return jsonify({"error": "unavailable"}), 503  # Paystack will retry
    try:
        outcome = paystack.handle_event(store, json.loads(raw))
    except Exception:
        logger.exception("Webhook processing failed")
        return jsonify({"error": "processing failed"}), 500  # Paystack will retry
    return jsonify({"status": "ok", "outcome": outcome}), 200


@billing_bp.post("/pass")
def buy_pass():
    """Project pass: one Paystack payment, Pro for one project season, no renewal (accounts/passes.py)."""
    from accounts import passes
    user, err = auth.current_user_record()
    if err:
        return err
    if not paystack.payments_configured():
        return jsonify({"error": "Payments are not available yet."}), 503
    if not user.get("email"):
        return jsonify({"error": "Your account needs an email address to pay."}), 400
    try:
        option = str((request.get_json(silent=True) or {}).get("pass") or "project")
        return jsonify(passes.start(user, _client, _base_url() + url_for("billing.pass_return"), option)), 200
    except passes.PassError as exc:
        return jsonify({"error": exc.message}), exc.status
    except Exception:
        logger.exception("Paystack initialize failed for a project pass")
        return jsonify({"error": "Could not start checkout. Please try again."}), 502


@billing_bp.get("/pass/return")
def pass_return():
    from accounts import passes
    reference = (request.args.get("reference") or request.args.get("trxref") or "").strip()
    uid = auth.current_uid()
    store = get_store()
    rec = store.get_payment(reference) if reference and store else None
    if not uid or not rec or rec.get("uid") != uid or rec.get("kind") != "pass":
        return redirect("/dashboard?payment=unknown")
    try:
        data = _client.verify(reference)
    except Exception:
        return redirect("/dashboard?payment=pending")
    if (data.get("metadata") or {}).get("uid") != uid:
        return redirect("/dashboard?payment=unknown")
    if data.get("status") == "success":
        passes.apply_payment(store, data)
        return redirect("/dashboard?payment=success")
    return redirect("/dashboard?payment=failed")


@billing_bp.post("/manage")
def manage():
    user, err = auth.current_user_record()
    if err:
        return err
    code = user.get("paystack_subscription_code")
    if not code or not paystack.configured():
        return jsonify({"error": "No active subscription to manage."}), 404
    try:
        data = _client.manage_link(code)
    except Exception:
        return jsonify({"error": "Could not open subscription management."}), 502
    return jsonify({"url": data.get("link")}), 200
