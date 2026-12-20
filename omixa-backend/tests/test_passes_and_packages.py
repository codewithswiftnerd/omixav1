"""Naira one-off passes (Pro for a set time, never renews), fixed-price expert-help packages, the auto-renew switch,
and the admin price list."""
import time

import pytest

from accounts import entitlements, passes, prices
from research import services
from tests.test_research import env, _c, _project, _hook  # noqa: F401  (fixture and helpers)


@pytest.fixture(autouse=True)
def _fresh_prices():
    prices.clear_cache()
    yield
    prices.clear_cache()


def _pay_hook(c, ref, amount):
    return _hook(c, {"event": "charge.success", "data": {"status": "success", "reference": ref, "amount": amount,
                                                         "currency": "NGN", "metadata": {"kind": "pass", "uid": "ada"}}})


def test_project_pass_paid_once_gives_pro_and_never_renews(env):
    app, store, pay = env
    ada = _c(app, "ada")
    r = ada.post("/api/billing/pass", json={"pass": "project"})
    assert r.status_code == 200, r.get_json()
    ref = r.get_json()["reference"]
    assert pay.calls[-1]["amount_kobo"] == 15000 * 100 and pay.calls[-1]["metadata"]["kind"] == "pass"
    assert "plan" not in pay.calls[-1]                                     # one-off charge, not a subscription
    assert "does not match" in _pay_hook(ada, ref, 100).get_json()["outcome"]
    assert not entitlements.effective(store.get_user("ada"))["is_pro"]
    assert _pay_hook(ada, ref, 1_500_000).get_json()["outcome"] == "pass active"
    assert _pay_hook(ada, ref, 1_500_000).get_json()["outcome"] == "duplicate"
    eff = entitlements.effective(store.get_user("ada"))
    assert eff["is_pro"] and eff["plan"] == entitlements.PRO_PASS and eff["renews"] is False
    assert 179 * 86400 < eff["expires"] - time.time() <= 180 * 86400
    # buying again adds the time on top
    ref2 = ada.post("/api/billing/pass", json={"pass": "month"}).get_json()["reference"]
    assert pay.calls[-1]["amount_kobo"] == 3000 * 100
    _pay_hook(ada, ref2, 300_000)
    assert store.get_user("ada")["pass_until"] - time.time() > 209 * 86400
    # and it ends by itself
    store.upsert_user("ada", {"pass_until": time.time() - 5})
    assert not entitlements.effective(store.get_user("ada"))["is_pro"]


def test_pass_options_and_refusals(env):
    app, store, pay = env
    ada = _c(app, "ada")
    assert ada.post("/api/billing/pass", json={"pass": "forever"}).status_code == 400
    admin = "operator"
    prices.update(admin, {"pass_month.price": 0})                        # month pass switched off
    assert ada.post("/api/billing/pass", json={"pass": "month"}).status_code == 400
    assert [p["key"] for p in prices.passes()] == ["project", "year"]
    # someone whose Pro renews by itself isn't charged twice
    store.upsert_user("ada", {"plan": "pro_monthly", "subscription_status": "active", "subscription_expires": time.time() + 9 * 86400})
    assert ada.post("/api/billing/pass", json={"pass": "project"}).status_code == 409
    assert _c(app, "eve").post("/api/billing/pass", json={}).status_code == 200   # default is the project pass


def test_auto_renew_off_by_default(env):
    app, store, pay = env
    ada = _c(app, "ada")
    r = ada.post("/api/billing/checkout", json={"plan": "pro_monthly"})
    assert r.status_code == 409 and r.get_json()["use_pass"]
    prices.update("operator", {"subscriptions.on": 1})
    assert ada.post("/api/billing/checkout", json={"plan": "pro_monthly"}).status_code != 409


def test_price_validation():
    import accounts.store as store_mod
    store_mod.set_store_for_tests(store_mod.MemoryStore())
    with pytest.raises(prices.PriceError):
        prices.update("op", {"pass.price": 0})
    with pytest.raises(prices.PriceError):
        prices.update("op", {"pkg.chapter4.price": 100})
    with pytest.raises(prices.PriceError):
        prices.update("op", {"nope": 1})
    with pytest.raises(prices.PriceError):
        prices.update("op", {"subscriptions.on": 2})
    ch = prices.update("op", {"pkg.chapter4.price": 40000})
    assert ch == [{"price": "pkg.chapter4.price", "from": 35000, "to": 40000}] and prices.get("pkg.chapter4.price") == 40000


def test_fixed_price_package_goes_straight_to_payment(env):
    app, store, pay = env
    ada = _c(app, "ada")
    store.upsert_user("ada", {"email": "ada@example.com"})
    pid, did = _project(ada)
    view = ada.get(f"/api/research/{pid}").get_json()["project"]
    assert [p["key"] for p in view["packages"]] == ["methodology_check", "chapter4", "results_explained", "full_review"]
    r = ada.post(f"/api/research/{pid}/requests", json={"package": "chapter4", "details": "Chapter 4 for my survey of 60 students.",
                                                        "share_datasets": [did]})
    assert r.status_code == 201, r.get_json()
    req = r.get_json()["request"]
    assert req["status"] == "quoted" and req["service"] == "analysis" and req["quote"]["amount"] == 35000
    assert req["quote"]["days"] == 7
    pr = ada.post(f"/api/research/requests/{req['id']}/pay")
    assert pr.status_code == 200 and pay.calls[-1]["amount_kobo"] == 3_500_000
    # a package switched off can't be bought, but a quote still can
    prices.update("operator", {"pkg.full_review.price": 0})
    assert "full_review" not in [p["key"] for p in services.packages()]
    assert ada.post(f"/api/research/{pid}/requests", json={"package": "full_review", "details": "Whole project please."}).status_code == 400
    q = ada.post(f"/api/research/{pid}/requests", json={"service": "thesis_review", "details": "Whole project please, all five chapters."})
    assert q.status_code == 201 and q.get_json()["request"]["status"] == "submitted"


def test_admin_prices_api(env):
    app, store, pay = env
    c = app.test_client()
    assert c.get("/admin/api/prices").status_code == 401
    assert _c(app, "ada").get("/admin/api/prices").status_code in (401, 403)


def test_pricing_page_is_in_naira(env):
    app, store, pay = env
    html = app.test_client().get("/pricing").get_data(as_text=True)
    assert "₦15,000" in html and "₦3,000" in html and "₦25,000" in html
    assert "$" not in html.split('<div class="pricing-grid')[1].split('<section class="spotlight"')[0]
    assert 'data-plan="pro_monthly"' not in html                         # auto-renew hidden until switched on


def test_one_off_payments_need_only_the_secret_key(env, monkeypatch):
    """Passes, expert help and courses work with PAYSTACK_SECRET_KEY alone; plan codes are only for auto-renew."""
    from config import Config
    app, store, pay = env
    monkeypatch.setattr(Config, "PAYSTACK_PLAN_MONTHLY", "")
    monkeypatch.setattr(Config, "PAYSTACK_PLAN_ANNUAL", "")
    ada = _c(app, "ada")
    assert ada.post("/api/billing/pass", json={"pass": "project"}).status_code == 200
    store.upsert_user("ada", {"email": "ada@example.com"})
    pid, did = _project(ada)
    rid = ada.post(f"/api/research/{pid}/requests", json={"package": "chapter4", "details": "Chapter 4 for my survey of 60 students."}).get_json()["request"]["id"]
    assert ada.post(f"/api/research/requests/{rid}/pay").status_code == 200
    html = app.test_client().get("/pricing").get_data(as_text=True)
    assert "being set up" not in html and 'data-plan="pro_monthly"' not in html
    monkeypatch.setattr(Config, "PAYSTACK_SECRET_KEY", "")
    assert ada.post("/api/billing/pass", json={"pass": "project"}).status_code == 503
