"""Project pass: everything in Omixa Pro for one project season, paid once through Paystack, never renews.

  users/<uid>.pass_until     Pro until this time (accounts/entitlements reads it)
  payments/<ref>             kind "pass", amount_kobo, days, uid (checked against Paystack before anything is given)

Buying again adds the days on top of what is left, so nobody loses time. Someone whose Pro subscription renews
is told they already have Pro, so they aren't charged twice for the same thing.
"""
from __future__ import annotations

import time
import uuid

from accounts import prices

DAY = 86400


class PassError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


def start(user: dict, client, callback_url: str, option: str = "project") -> dict:
    from accounts.entitlements import effective
    from accounts.store import get_store
    eff = effective(user)
    if eff["is_pro"] and eff.get("renews"):
        raise PassError("You already have Pro and it renews by itself.", 409)
    opt = next((p for p in prices.passes() if p["key"] == option), None)
    if not opt:
        raise PassError("That pass isn’t on sale right now.")
    price, days = opt["price"], opt["days"]
    reference = "omxp_" + uuid.uuid4().hex
    kobo = int(price) * 100
    data = client.initialize_payment(email=user["email"], amount_kobo=kobo, reference=reference, callback_url=callback_url,
                                     metadata={"uid": user["uid"], "kind": "pass", "pass": option, "days": days, "omixa": True})
    get_store().put_payment(reference, {"uid": user["uid"], "kind": "pass", "pass": option, "amount_kobo": kobo, "days": days,
                                        "currency": "NGN", "status": "initiated"})
    return {"authorization_url": data["authorization_url"], "reference": reference, "price": price, "days": days, "pass": option}


def apply_payment(store, data: dict, now: float | None = None) -> str:
    """A verified successful Paystack charge with metadata.kind == 'pass'. Idempotent; the amount must match."""
    now = now or time.time()
    ref = data.get("reference")
    rec = store.get_payment(ref) if ref else None
    if not rec or rec.get("kind") != "pass":
        return "ignored: unknown pass payment"
    if rec.get("processed"):
        return "duplicate"
    if int(data.get("amount") or 0) != int(rec["amount_kobo"]) or str(data.get("currency") or "NGN").upper() != "NGN":
        store.put_payment(ref, {"status": "amount_mismatch", "seen_amount": data.get("amount")})
        _audit("paystack", "payment.pass_mismatch", rec.get("uid"), reference=ref)
        return "ignored: amount does not match the price"
    if not store.claim_payment(ref):
        return "duplicate"
    user = store.get_user(rec["uid"]) or {"uid": rec["uid"]}
    start_at = max(now, user.get("pass_until") or 0, user.get("subscription_expires") or 0 if user.get("subscription_status") in ("active", "cancelled") else 0)
    until = start_at + int(rec["days"]) * DAY
    store.upsert_user(rec["uid"], {"pass_until": until, "pass_bought_at": now, "last_payment_at": now})
    store.put_payment(ref, {"status": "success", "paid_at": now, "amount": rec["amount_kobo"] / 100, "plan": "pro_pass"})
    store.save_doc("notifications", rec["uid"], f"pass_{ref[-8:]}", {
        "kind": "pass", "title": "Your Pro pass is active",
        "message": f"You have everything in Omixa Pro until {time.strftime('%d %B %Y', time.gmtime(until))}. It won’t renew or charge you again.",
        "link": "/dashboard", "read_at": None})
    _audit("paystack", "payment.pass_granted", rec["uid"], reference=ref, days=rec["days"], amount=rec["amount_kobo"] / 100)
    try:
        from accounts import emails
        name = prices.PASSES.get(rec.get("pass") or "project", ("", "Pro pass"))[1]
        emails.send_pass_receipt({**user, "uid": rec["uid"]}, name, rec["amount_kobo"], until)
    except Exception:
        pass
    return "pass active"


def _audit(actor, action, target, **meta):
    try:
        import db as metadata_db
        metadata_db.audit(actor, action, target, meta=meta or None)
    except Exception:
        pass


# ------------------------------------------------------------------ "your pass ends soon" reminders
REMIND_DAYS = (5, 1)     # a notice (and an email, when email is set up) 5 days before and 1 day before


def send_ending_reminders(store, now: float | None = None, email: bool = True) -> dict:
    """In-app notice always; email too when SMTP is configured. Each reminder goes once per pass end date and
    stage; buying again moves pass_until, which re-arms them. A failed email is retried on the next run."""
    import math
    from accounts import emails
    now = now or time.time()
    counts = {"notices": 0, "emails": 0, "email_failed": 0}
    for user in store.users_pass_ending_between(now, now + max(REMIND_DAYS) * DAY):
        until = user.get("pass_until") or 0
        if max(user.get("inst_seat_until") or 0, user.get("pilot_until") or 0, user.get("team_until") or 0) > until:
            continue                       # Pro carries on another way, so the pass ending changes nothing
        days_left = max(1, math.ceil((until - now) / DAY))
        stage = 1 if days_left <= 1 else 5
        key = f"{int(until)}:{stage}"
        when = "tomorrow" if days_left <= 1 else f"in {days_left} days"
        if user.get("pass_notice_for") != key:
            store.save_doc("notifications", user["uid"], f"passend_{int(until)}_{stage}", {
                "kind": "pass_ending", "title": f"Your Pro pass ends {when}",
                "message": "Buy another pass to keep Pro; the new time is added on top. If you don't, you go back to Free "
                           "and keep everything you made.",
                "link": "/pricing#pass-project", "read_at": None, "created_at": now})
            store.upsert_user(user["uid"], {"pass_notice_for": key})
            counts["notices"] += 1
        if email and user.get("pass_email_for") != key:
            result = emails.send_pass_ending(user, until, days_left)
            if result.ok:
                store.upsert_user(user["uid"], {"pass_email_for": key})
                counts["emails"] += 1
            else:
                counts["email_failed"] += 1
                if result.code in ("not_configured", "auth_failed"):
                    email = False          # every other send would fail the same way
    return counts
