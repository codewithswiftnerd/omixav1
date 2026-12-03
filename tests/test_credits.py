"""Daily cleaning credits and invite-a-friend bonuses (accounts/credits.py, routes/process.py, routes/credits.py)."""
import io
import time

import pytest

from config import Config
from accounts import auth as auth_mod
from accounts import credits
from accounts import store as store_mod
from app import create_app

CSV = b"Name,Email\nAda,ada@x.com\nKofi,kofi@x.com\n"


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(Config, "CREDITS_ANON_PER_DAY", 2)
    monkeypatch.setattr(Config, "CREDITS_FREE_PER_DAY", 2)
    monkeypatch.setattr(Config, "CREDITS_PRO_FAIR_USE_PER_DAY", 1000)
    monkeypatch.setattr(Config, "CREDITS_ANON_PER_IP_PER_DAY", 1000)
    monkeypatch.setattr(Config, "RATE_LIMIT_PER_MINUTE", 100000)
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title()})
    app = create_app()
    app.config["TESTING"] = True
    return app, store


def _upload(c):
    r = c.post("/api/upload/", data={"file": (io.BytesIO(CSV), "f.csv")}, content_type="multipart/form-data")
    assert r.status_code == 201, r.get_json()
    return r.get_json()["job_id"]


def _clean(c, job):
    return c.post(f"/api/process/{job}", json={})


def test_everyone_gets_two_free_cleans_then_is_told_to_upgrade(setup):
    app, _ = setup
    c = app.test_client()
    assert c.get("/api/credits/").get_json()["left"] == 2
    for _ in range(2):
        assert _clean(c, _upload(c)).status_code == 200
    job = _upload(c)                       # uploading and seeing the score stays free
    assert c.get(f"/api/report/{job}").status_code == 200
    r = _clean(c, job)
    assert r.status_code == 402
    body = r.get_json()
    assert body["out_of_credits"] and "Upgrade to Pro" in body["error"] and body["credits"]["left"] == 0


def test_cleaning_the_same_file_again_is_free(setup):
    app, _ = setup
    c = app.test_client()
    job = _upload(c)
    for _ in range(4):
        assert _clean(c, job).status_code == 200
    assert c.get("/api/credits/").get_json()["used"] == 1


def test_a_failed_clean_gives_the_credit_back(setup, monkeypatch):
    app, _ = setup
    c = app.test_client()
    job = _upload(c)
    import routes.process as proc
    monkeypatch.setattr(proc, "run_pipeline", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert _clean(c, job).status_code == 422
    assert c.get("/api/credits/").get_json()["used"] == 0


def test_signing_in_gives_no_extra_free_cleans_and_pro_is_unlimited(setup):
    app, store = setup
    c = app.test_client()
    c.post("/api/auth/session", json={"idToken": "u1"})
    st = c.get("/api/credits/").get_json()
    assert st["plan"] == "free" and st["limit"] == 2
    store.upsert_user("u1", {"plan": "pro_monthly", "subscription_status": "active",
                             "subscription_expires": time.time() + 86400, "subscription_start": time.time()})
    st = c.get("/api/credits/").get_json()
    assert st["plan"] == "pro" and st["unlimited"] and st["label"] == "Unlimited cleaning"


def test_invite_link_gives_both_people_bonus_cleans_once(setup):
    app, _ = setup
    inviter = app.test_client()
    inviter.post("/api/auth/session", json={"idToken": "alice"})
    link = inviter.get("/api/credits/").get_json()["invite"]
    friend = app.test_client()
    friend.get("/?ref=" + link["code"])
    friend.post("/api/auth/session", json={"idToken": "bob"})
    assert friend.get("/api/credits/").get_json()["bonus"] == Config.CREDITS_REFERRAL_BONUS
    assert inviter.get("/api/credits/").get_json()["bonus"] == Config.CREDITS_REFERRAL_BONUS
    assert inviter.get("/api/credits/").get_json()["invite"]["joined"] == 1
    # signing in again (not a new account) never pays out twice
    friend.post("/api/auth/session", json={"idToken": "bob"})
    assert inviter.get("/api/credits/").get_json()["bonus"] == Config.CREDITS_REFERRAL_BONUS


def test_bonus_cleans_are_used_after_the_daily_ones(setup):
    app, _ = setup
    c = app.test_client()
    c.post("/api/auth/session", json={"idToken": "u9"})
    credits.add_bonus("u9", 1)
    for _ in range(2):
        assert _clean(c, _upload(c)).status_code == 200
    assert _clean(c, _upload(c)).status_code == 200     # the bonus clean
    assert _clean(c, _upload(c)).status_code == 402
    assert c.get("/api/credits/").get_json()["bonus"] == 0


def test_you_cannot_invite_yourself(setup):
    app, _ = setup
    c = app.test_client()
    c.post("/api/auth/session", json={"idToken": "carol"})
    code = c.get("/api/credits/").get_json()["invite"]["code"]
    assert credits.apply_referral("carol", code) is False
