"""Switching between monthly and yearly without being billed twice, and admin free Pro with a reason."""
import json
import time

import pytest

import accounts.auth as auth_mod
import accounts.store as store_mod
from accounts import paystack
from accounts.entitlements import effective
from config import Config
from routes import billing as billing_mod
from app import create_app
from tests.test_pro_accounts import FakePaystack, _sign

DAY = 86400


class FakeSubs:
    def __init__(self, fail=False):
        self.fail, self.disabled = fail, []

    def fetch_subscription(self, code):
        if self.fail:
            raise RuntimeError("network")
        return {"email_token": "tok_" + code}

    def disable_subscription(self, code, token):
        self.disabled.append((code, token))
        return {}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(Config, "PAYSTACK_SECRET_KEY", "sk_test_secret")
    monkeypatch.setattr(Config, "PAYSTACK_PLAN_MONTHLY", "PLN_month")
    monkeypatch.setattr(Config, "PAYSTACK_PLAN_ANNUAL", "PLN_year")
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    fake = FakePaystack()
    billing_mod.set_client_for_tests(fake)
    subs = FakeSubs()
    paystack.set_switch_client_for_tests(subs)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title()})
    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()
    c.post("/api/auth/session", json={"idToken": "u1"})
    store.upsert_user("u1", {"plan": "pro_monthly", "subscription_status": "active", "subscription_start": time.time() - 5 * DAY,
                             "subscription_expires": time.time() + 25 * DAY, "paystack_subscription_code": "SUB_month",
                             "paystack_customer_code": "CUS_1"})
    yield c, store, subs
    paystack.set_switch_client_for_tests(None)


def _hook(c, event):
    body = json.dumps(event).encode()
    return c.post("/api/billing/webhook", data=body, headers={"x-paystack-signature": _sign(body)})


def test_same_plan_twice_is_refused(env):
    c, _, _ = env
    r = c.post("/api/billing/checkout", json={"plan": "pro_monthly"})
    assert r.status_code == 409 and r.get_json()["same_plan"]


def test_switch_to_yearly_keeps_paid_days_and_stops_the_old_plan(env):
    c, store, subs = env
    before = store.get_user("u1")["subscription_expires"]
    r = c.post("/api/billing/checkout", json={"plan": "pro_annual"})
    assert r.status_code == 200 and r.get_json()["switching"]
    ref = r.get_json()["reference"]
    assert store.get_user("u1")["subscription_status"] == "active"           # still Pro while paying
    ev = {"event": "charge.success", "data": {"status": "success", "reference": ref, "amount": 7500000, "currency": "NGN",
          "customer": {"customer_code": "CUS_1"}, "plan": {"plan_code": "PLN_year"}, "metadata": {"uid": "u1", "plan": "pro_annual"}}}
    assert _hook(c, ev).status_code == 200
    u = store.get_user("u1")
    assert u["plan"] == "pro_annual" and abs(u["subscription_expires"] - (before + 366 * DAY)) < 5
    assert subs.disabled == [("SUB_month", "tok_SUB_month")]
    # Paystack then reports the old subscription closed: that must not cancel the new plan
    assert "ignored" in _hook(c, {"event": "subscription.disable", "data": {"subscription_code": "SUB_month",
                                                                             "customer": {"customer_code": "CUS_1"}}}).get_json()["outcome"]
    _hook(c, {"event": "subscription.create", "data": {"subscription_code": "SUB_year", "customer": {"customer_code": "CUS_1"}}})
    u = store.get_user("u1")
    assert u["subscription_status"] == "active" and u["paystack_subscription_code"] == "SUB_year" and effective(u)["renews"]


def test_old_plan_is_retried_when_paystack_is_down(env):
    c, store, subs = env
    subs.fail = True
    ref = c.post("/api/billing/checkout", json={"plan": "pro_annual"}).get_json()["reference"]
    _hook(c, {"event": "charge.success", "data": {"status": "success", "reference": ref, "customer": {"customer_code": "CUS_1"},
                                                  "plan": {"plan_code": "PLN_year"}, "metadata": {"uid": "u1", "plan": "pro_annual"}}})
    assert store.get_user("u1")["pending_disable"] == "SUB_month" and subs.disabled == []
    subs.fail = False
    assert paystack.retire_pending(store) == 1
    assert subs.disabled == [("SUB_month", "tok_SUB_month")] and not store.get_user("u1")["pending_disable"]


def test_free_pro_needs_a_reason_and_leaves_paid_plans_alone(env):
    from accounts import admin_users
    c, store, _ = env
    c.application.test_client().post("/api/auth/session", json={"idToken": "kemi"})
    admin = {"actor": "operator", "role": "super_admin"}
    with c.application.app_context():
        with pytest.raises(admin_users.AdminError):
            admin_users.grant_pilot(admin, "kemi", time.time() + 30 * DAY, "", "make_good")
        with pytest.raises(admin_users.AdminError):
            admin_users.grant_pilot(admin, "kemi", time.time() + 30 * DAY, "outage", "bribe")
        s = admin_users.grant_pilot(admin, "kemi", time.time() + 30 * DAY, "Outage on 12 Dec", "make_good")
        assert s["plan"] == "pro_pilot" and s["pilot_kind"] == "make_good"
        paid_before = store.get_user("u1")["subscription_expires"]
        admin_users.grant_pilot(admin, "u1", time.time() + 30 * DAY, "Partner school", "partner")
        assert store.get_user("u1")["subscription_expires"] == paid_before and effective(store.get_user("u1"))["plan"] == "pro_monthly"
