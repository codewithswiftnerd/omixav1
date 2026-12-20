"""
Paystack subscriptions. Secret key stays on the server. A user becomes Pro ONLY through:
  1. a webhook whose x-paystack-signature (HMAC-SHA512 of the raw body) checks out, or
  2. the redirect handler re-verifying the transaction with Paystack's API server-to-server.
Both end in apply_charge_success(), which is idempotent per transaction reference.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time

import requests
from urllib.parse import quote as urlquote

from accounts.entitlements import PLAN_DAYS, PRO_ANNUAL, PRO_MONTHLY, PRO_TEAM
from config import Config

logger = logging.getLogger("omixa.paystack")
API = "https://api.paystack.co"


def plan_codes() -> dict[str, str]:
    codes = {PRO_MONTHLY: Config.PAYSTACK_PLAN_MONTHLY, PRO_ANNUAL: Config.PAYSTACK_PLAN_ANNUAL}
    if Config.PAYSTACK_PLAN_TEAM:
        codes[PRO_TEAM] = Config.PAYSTACK_PLAN_TEAM
    return codes


def plan_for_code(code: str | None) -> str | None:
    for plan, c in plan_codes().items():
        if c and code and c == code:
            return plan
    return None


def configured() -> bool:
    """Monthly/yearly subscriptions: need the secret key and both Paystack plan codes."""
    return bool(Config.PAYSTACK_SECRET_KEY and Config.PAYSTACK_PLAN_MONTHLY and Config.PAYSTACK_PLAN_ANNUAL)


def payments_configured() -> bool:
    """One-off payments (passes, expert help, courses): only the secret key is needed, no plan codes."""
    return bool(Config.PAYSTACK_SECRET_KEY)


def verify_signature(raw_body: bytes, signature: str | None) -> bool:
    if not Config.PAYSTACK_SECRET_KEY or not signature:
        return False
    expected = hmac.new(Config.PAYSTACK_SECRET_KEY.encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


class PaystackClient:
    def __init__(self, http=requests):
        self.http = http

    def _headers(self):
        return {"Authorization": f"Bearer {Config.PAYSTACK_SECRET_KEY}", "Content-Type": "application/json"}

    def _call(self, method, path, **kw):
        resp = self.http.request(method, API + path, headers=self._headers(), timeout=15, **kw)
        body = resp.json()
        if resp.status_code >= 400 or not body.get("status"):
            raise RuntimeError(body.get("message") or f"Paystack error {resp.status_code}")
        return body["data"]

    def initialize(self, *, email, plan, uid, callback_url, reference=None):
        amount_ngn = Config.PRICE_NGN_MONTHLY if plan == PRO_MONTHLY else Config.PRICE_NGN_ANNUAL
        payload = {
            "email": email,
            "amount": int(amount_ngn) * 100,  # ignored by Paystack when a plan code is given; kept as a safeguard
            "currency": "NGN",
            "plan": plan_codes()[plan],
            "callback_url": callback_url,
            "metadata": {"uid": uid, "plan": plan, "omixa": True},
        }
        if reference:
            payload["reference"] = reference
        return self._call("POST", "/transaction/initialize", json=payload)

    def initialize_payment(self, *, email, amount_kobo, reference, callback_url, metadata):
        """A one-off payment (Omixa Research expert help), not a subscription."""
        return self._call("POST", "/transaction/initialize", json={
            "email": email, "amount": int(amount_kobo), "currency": "NGN", "reference": reference,
            "callback_url": callback_url, "metadata": metadata})

    def verify(self, reference):
        return self._call("GET", f"/transaction/verify/{urlquote(str(reference), safe='')}")

    def fetch_plan(self, plan_code):
        return self._call("GET", f"/plan/{plan_code}")

    def update_plan_amount(self, plan_code, amount_ngn):
        """Change the NGN amount of a plan for NEW subscriptions only: existing subscribers keep the amount they
        signed up at (update_existing_subscriptions=false; Paystack's default would re-price them). Kobo, not naira."""
        return self._call("PUT", f"/plan/{plan_code}",
                          json={"amount": int(amount_ngn) * 100, "update_existing_subscriptions": False})

    def manage_link(self, subscription_code):
        return self._call("GET", f"/subscription/{subscription_code}/manage/link")

    def fetch_subscription(self, subscription_code):
        return self._call("GET", f"/subscription/{urlquote(str(subscription_code), safe='')}")

    def disable_subscription(self, subscription_code, email_token):
        return self._call("POST", "/subscription/disable", json={"code": subscription_code, "token": email_token})


# --- Switching plan (monthly <-> yearly, or to Team) --------------------------------------------------------------
# The new plan is a new Paystack subscription. Once its first payment succeeds, the old subscription is switched off
# so nobody is billed twice. Paid time is never lost: the new period starts when the old one ends (see compute()).
# If Paystack can't be reached, the old code stays in users/<uid>.pending_disable and retire_pending() tries again
# (from the next webhook for this user and from the daily reminders job).
_switch_client = None


def _client_for_switch():
    global _switch_client
    if _switch_client is None:
        _switch_client = PaystackClient()
    return _switch_client


def set_switch_client_for_tests(client) -> None:
    global _switch_client
    _switch_client = client


def retire_subscription(store, uid: str, code: str) -> bool:
    """Switch off an old subscription after a plan switch. True when Paystack confirmed it."""
    user = store.get_user(uid) or {}
    retired = list(user.get("retired_subscription_codes") or [])
    if code not in retired:
        retired.append(code)
    try:
        client = _client_for_switch()
        token = (client.fetch_subscription(code) or {}).get("email_token")
        if not token:
            raise RuntimeError("no email token")
        client.disable_subscription(code, token)
    except Exception as exc:
        logger.warning("could not switch off old subscription %s: %s", code, type(exc).__name__)
        store.upsert_user(uid, {"retired_subscription_codes": retired[-10:], "pending_disable": code})
        try:
            import db as metadata_db
            metadata_db.audit("paystack", "payment.old_subscription_pending", uid, meta={"code": code})
        except Exception:
            pass
        return False
    store.upsert_user(uid, {"retired_subscription_codes": retired[-10:], "pending_disable": None})
    try:
        import db as metadata_db
        metadata_db.audit("paystack", "payment.old_subscription_closed", uid, meta={"code": code})
    except Exception:
        pass
    return True


def retire_pending(store) -> int:
    """Retry switching off old subscriptions that Paystack didn't confirm. Returns how many are now closed."""
    done = 0
    for u in store.list_users():
        code = u.get("pending_disable")
        if code and retire_subscription(store, u["uid"], code):
            done += 1
    return done


# --- Keep the naira amount Paystack charges in step with the live exchange rate -------------------------------------
# A Paystack plan has one fixed NGN amount. utils/fx.py works out what the dollar price is worth in naira today; at checkout
# we make sure the plan about to be charged is within OMIXA_PAYSTACK_AUTO_PRICE_TOLERANCE_PERCENT of that, and move it if not.
# Only new subscriptions see the change. It never blocks a payment: any failure is logged and checkout carries on with
# the plan as it stands.
PLAN_CHECK_SECONDS = 1800
_plan_amount_cache: dict[str, tuple[int, float]] = {}   # plan code -> (amount in kobo, when it was last confirmed)


def reset_plan_cache_for_tests() -> None:
    _plan_amount_cache.clear()


def ensure_plan_price(client, plan: str) -> str:
    """Returns a short outcome string ('unchanged', 'updated', or why nothing was done). Never raises."""
    try:
        from utils import fx
        if not Config.PAYSTACK_AUTO_PRICE or not configured():
            return "skipped: auto price off"
        if not hasattr(client, "fetch_plan") or not hasattr(client, "update_plan_amount"):
            return "skipped: client cannot manage plans"
        prices = fx.ngn_prices()
        if prices["source"] not in (fx.LIVE, fx.CACHED):   # only follow a real exchange rate, never a stale fixed number
            return "skipped: no live rate"
        code = plan_codes().get(plan)
        target = prices["monthly"] if plan == PRO_MONTHLY else prices["annual"] if plan == PRO_ANNUAL else prices.get("team")
        if not code or not target:
            return "skipped: no plan code or price"
        target_kobo = int(target) * 100
        now = time.time()
        cached = _plan_amount_cache.get(code)
        if cached and now - cached[1] < PLAN_CHECK_SECONDS:
            current = cached[0]
        else:
            current = int(client.fetch_plan(code).get("amount") or 0)
            _plan_amount_cache[code] = (current, now)
        drift = abs(current - target_kobo) * 100.0 / target_kobo
        if current and drift <= Config.PAYSTACK_AUTO_PRICE_TOLERANCE_PERCENT:
            return "unchanged"
        client.update_plan_amount(code, int(target))
        _plan_amount_cache[code] = (target_kobo, now)
        logger.info("Paystack plan %s re-priced from %s to %s NGN for new subscribers (rate %.2f)",
                    plan, current // 100, int(target), prices["rate"])
        try:
            import db as metadata_db
            metadata_db.audit("system", "plan.price_synced", plan,
                              meta={"from_ngn": current // 100, "to_ngn": int(target), "rate": prices["rate"]})
        except Exception:
            logger.exception("audit write failed for plan price sync")
        return "updated"
    except Exception:
        logger.exception("Could not sync the Paystack plan amount; continuing with the plan as it is")
        return "failed"


def _resolve_plan(data: dict, store=None) -> str | None:
    """Which Omixa plan a charge pays for.

    Trusted sources only: (1) the Paystack plan code, which maps to a plan we configured; (2) a checkout WE
    started: the reference must exist in our payments record, initiated for the same user and plan.
    Free-form `metadata` is never enough on its own: anyone holding the (public) Paystack key can create a
    transaction with arbitrary metadata and a tiny amount, and the genuine webhook for it would be signed.
    """
    plan_obj = data.get("plan_object") or data.get("plan") or {}
    code = plan_obj.get("plan_code") if isinstance(plan_obj, dict) else None
    plan = plan_for_code(code)
    if plan:
        return plan
    meta = data.get("metadata") or {}
    reference = data.get("reference")
    if store is None or not reference or not isinstance(meta, dict):
        return None
    if meta.get("omixa") and meta.get("plan") in PLAN_DAYS:
        record = store.get_payment(reference) or {}
        if record.get("status") == "initiated" and record.get("plan") == meta["plan"] \
                and record.get("uid") and record.get("uid") == meta.get("uid"):
            return meta["plan"]
    return None


def _resolve_user(store, data: dict):
    meta = data.get("metadata") or {}
    uid = meta.get("uid") if isinstance(meta, dict) else None
    if uid:
        user = store.get_user(uid)
        if user:
            return user
    customer = data.get("customer") or {}
    return store.find_user("paystack_customer_code", customer.get("customer_code"))


def apply_charge_success(store, data: dict, now: float | None = None) -> str:
    """Grants / extends Pro for a successful Paystack charge. Returns a short outcome string."""
    now = now or time.time()
    if data.get("status") != "success":
        return "ignored: not successful"
    reference = data.get("reference")
    plan = _resolve_plan(data, store)
    if not reference or not plan:
        return "ignored: not an Omixa subscription charge"
    user = _resolve_user(store, data)
    if not user:
        logger.warning("Paystack charge %s: no matching user", reference)
        return "ignored: unknown user"
    uid = user["uid"]
    customer = data.get("customer") or {}

    renewal = {"renewed": False}

    def compute(current: dict) -> dict:
        # Evaluated against the user record AS READ INSIDE the transaction, so concurrent charges
        # for the same user cannot both extend from a stale expiry.
        current_exp = current.get("subscription_expires") or 0
        still_active = current.get("subscription_status") in ("active", "cancelled") and current_exp > now
        base = max(now, current_exp) if still_active else now
        renewal["renewed"] = still_active      # re-set on every run: Firestore may re-run compute on contention
        fields = {
            "plan": plan,
            "subscription_status": "active",
            "subscription_expires": base + PLAN_DAYS[plan] * 86400,
            "last_payment_at": now,
            "paystack_customer_code": customer.get("customer_code") or current.get("paystack_customer_code"),
        }
        if not still_active or not current.get("subscription_start"):
            fields["subscription_start"] = now
        return fields

    try:
        replaces = (store.get_payment(reference) or {}).get("replaces")
    except Exception:
        replaces = None
    meta = {"uid": uid, "plan": plan, "amount": data.get("amount"), "currency": data.get("currency"), "paid_at": now}
    if hasattr(store, "grant_payment"):
        granted = store.grant_payment(reference, uid, compute, meta)
        if granted is None:
            return "duplicate"
    else:  # legacy stores without atomic grant (kept for test doubles)
        if not store.claim_payment(reference):
            return "duplicate"
        granted = compute(user)
        store.upsert_user(uid, granted)
        store.put_payment(reference, meta)
    try:  # append-only audit trail; never blocks the grant
        import db as metadata_db
        metadata_db.audit("paystack", "payment.granted", reference, meta={"plan": plan, "uid": uid})
    except Exception:
        logger.exception("audit write failed for payment %s", reference)
    if replaces:            # a plan switch: stop the old subscription so it can't bill again
        retire_subscription(store, uid, replaces)
    if plan == PRO_TEAM:   # members' access follows the owner's paid-up date
        try:
            from accounts import teams
            teams.refresh_members(store, uid)
        except Exception:
            logger.exception("team refresh failed after payment %s", reference)
    try:  # only reached for the ONE delivery that granted the payment, so retries never email twice
        from accounts import emails
        emails.send_pro_activated(user, plan, (granted or {}).get("subscription_expires"), renewal["renewed"],
                                  data.get("amount"), data.get("currency"))
    except Exception:
        logger.exception("activation email hook failed for payment %s", reference)
    return "activated"


FAILURE_EMAIL_COOLDOWN_SECONDS = 24 * 3600


def _notify(send) -> None:
    """Run an email hook; whatever happens, the webhook outcome is unaffected."""
    try:
        from accounts import emails
        send(emails)
    except Exception:
        logger.exception("billing email hook failed")


def handle_event(store, event: dict, now: float | None = None) -> str:
    now = now or time.time()
    kind, data = event.get("event"), event.get("data") or {}
    if kind == "charge.success" and (data.get("metadata") or {}).get("kind") in ("research", "academy", "pass"):
        if data.get("status") != "success":
            return "ignored: not successful"
        if data["metadata"]["kind"] == "pass":
            from accounts import passes
            return passes.apply_payment(store, data)
        if data["metadata"]["kind"] == "academy":
            from academy import learning
            return learning.apply_payment(store, data)
        from research import services
        return services.apply_payment(store, data)
    if kind == "charge.success":
        return apply_charge_success(store, data, now)

    user = _resolve_user(store, data) or store.find_user("paystack_subscription_code", data.get("subscription_code"))
    if not user:
        return f"ignored: {kind}"
    uid = user["uid"]
    if user.get("pending_disable") and user["pending_disable"] != data.get("subscription_code"):
        retire_subscription(store, uid, user["pending_disable"])
    if data.get("subscription_code") in (user.get("retired_subscription_codes") or []):
        return f"ignored: {kind} for a subscription closed by a plan switch"
    if kind == "subscription.create":
        store.upsert_user(uid, {"paystack_subscription_code": data.get("subscription_code"),
                                "paystack_customer_code": (data.get("customer") or {}).get("customer_code") or user.get("paystack_customer_code")})
        return "subscription recorded"
    if kind in ("subscription.disable", "subscription.not_renew"):
        if user.get("subscription_status") == "active":
            store.upsert_user(uid, {"subscription_status": "cancelled", "cancelled_at": now})
            # Paystack can send both disable and not_renew: only the first one (the real transition) emails.
            _notify(lambda e: e.send_subscription_cancelled(user, user.get("subscription_expires")))
        return "cancelled"
    if kind in ("invoice.payment_failed", "charge.failed"):
        previous = user.get("last_payment_failed_at") or 0
        store.upsert_user(uid, {"last_payment_failed_at": now})
        if now - previous > FAILURE_EMAIL_COOLDOWN_SECONDS:       # Paystack retries and re-sends failures
            expires = user.get("subscription_expires") or 0
            paid_up = user.get("subscription_status") in ("active", "cancelled") and expires > now
            _notify(lambda e: e.send_payment_failed(user, expires if paid_up else None))
        return "payment failure recorded"
    return f"ignored: {kind}"
