"""LOCAL DEMO ONLY: run Omixa with practice accounts and practice Google/Kobo connectors, no Firebase/Paystack.

    OMIXA_SECRET_KEY=dev FLASK_ENV=development python scripts/demo_server.py

Sign in by POSTing {"idToken": "<name>"} to /api/auth/session (any name works). "emmanuel" is seeded as a Pro user.
Never run this in production: anyone can sign in as anyone.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("OMIXA_DEMO_CONNECTORS", "1")
os.environ.setdefault("RATE_LIMIT_PER_MINUTE", "100000")
os.environ.setdefault("LOGIN_RATE_LIMIT_PER_MINUTE", "100000")
if os.environ.get("FLASK_ENV") != "development":
    raise SystemExit("demo_server is for local development only (set FLASK_ENV=development)")

from accounts import auth as auth_mod  # noqa: E402
from accounts import store as store_mod  # noqa: E402

store = store_mod.MemoryStore()
store_mod.set_store_for_tests(store)
NAMES = {"emmanuel": "Emmanuel Adebayo", "amaka": "Amaka Obi", "tunde": "Tunde Bello"}
auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@getomixa.demo", "name": NAMES.get(t, t.title()),
                                           "provider": "google.com", "email_verified": True})
store.upsert_user("emmanuel", {"email": "emmanuel@getomixa.demo", "name": NAMES["emmanuel"], "plan": "pro_monthly",
                               "subscription_status": "active", "subscription_start": time.time(),
                               "subscription_expires": time.time() + 26 * 86400, "created_at": time.time()})

store.upsert_user("amaka", {"email": "amaka@getomixa.demo", "name": NAMES["amaka"], "plan": "pro_team",
                            "subscription_status": "active", "subscription_start": time.time(),
                            "subscription_expires": time.time() + 30 * 86400, "created_at": time.time()})

# A few practice accounts so the admin dashboard has something to list (local demo only).
PRACTICE_PEOPLE = [("chidi", "Chidi Okafor", 2, "free"), ("zainab", "Zainab Musa", 5, "pro_annual"), ("lena", "Lena Hartmann", 9, "free"),
                   ("arjun", "Arjun Mehta", 14, "free"), ("grace", "Grace Eze", 21, "pro_monthly"), ("tunde", "Tunde Bello", 27, "free")]
for uid, name, days, plan in PRACTICE_PEOPLE:
    store.upsert_user(uid, {"email": f"{uid}@getomixa.demo", "name": name, "plan": plan, "provider": "google.com", "email_verified": True,
                            "subscription_status": "active" if plan != "free" else None,
                            "subscription_expires": time.time() + 200 * 86400 if plan != "free" else None,
                            "created_at": time.time() - days * 86400, "last_seen": time.time() - days * 3600})

from app import create_app  # noqa: E402

app = create_app()

# Practice Paystack for the demo: "paying" opens a local page that approves the payment at once. Demo only.
if os.environ.get("OMIXA_DEMO_PAYSTACK") == "1":
    from flask import redirect, request as _req
    from config import Config as _C
    from routes import billing as _billing
    _C.PAYSTACK_SECRET_KEY = "sk_demo_not_real"
    _C.PAYSTACK_PLAN_MONTHLY, _C.PAYSTACK_PLAN_ANNUAL = "PLN_demo_m", "PLN_demo_y"
    store.upsert_user("kunle", {"email": "kunle@getomixa.demo", "name": "Kunle Adeyemi", "staff_role": "specialist",
                                "email_verified": True, "created_at": time.time() - 40 * 86400})

    class _DemoPaystack:
        def initialize_payment(self, **kw):
            return {"authorization_url": f"/demo/pay?reference={kw['reference']}", "reference": kw["reference"]}

        def verify(self, reference):
            rec = store.get_payment(reference) or {}
            return {"status": "success", "reference": reference, "amount": rec.get("amount_kobo"), "currency": "NGN",
                    "metadata": {"uid": rec.get("uid"), "kind": rec.get("kind"), "request": rec.get("request"), "course": rec.get("course")}}

    _billing.set_client_for_tests(_DemoPaystack())
    def _demo_pay():
        ref = _req.args.get("reference", "")
        kind = (store.get_payment(ref) or {}).get("kind")
        if kind == "pass":
            return redirect(f"/api/billing/pass/return?reference={ref}")
        return redirect(f"/{'academy' if kind == 'academy' else 'research'}/pay/return?reference={ref}")
    app.add_url_rule("/demo/pay", "demo_pay", _demo_pay)

if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", "5055")))
