"""Team plan: seats, invites by email, joining at sign-in, Pro for members while the owner is paid up."""
import time

import pytest

from config import Config
from accounts import auth as auth_mod
from accounts import store as store_mod
from accounts.entitlements import effective
from app import create_app


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(Config, "RATE_LIMIT_PER_MINUTE", 100000)
    monkeypatch.setattr(Config, "TEAM_SEATS", 3)
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@lab.org", "name": t.title()})
    app = create_app()
    app.config["TESTING"] = True
    return app, store


def _team_plan(store, uid, days=30):
    store.upsert_user(uid, {"plan": "pro_team", "subscription_status": "active",
                            "subscription_expires": time.time() + days * 86400, "subscription_start": time.time()})


def test_owner_invites_member_who_gets_pro_on_sign_in(env):
    app, store = env
    owner = app.test_client()
    owner.post("/api/auth/session", json={"idToken": "boss"})
    assert owner.post("/api/team/", json={"name": "Lab"}).status_code == 400      # needs a Team plan first
    _team_plan(store, "boss")
    assert effective(store.get_user("boss"))["is_pro"]
    assert owner.post("/api/team/", json={"name": "Health Lab"}).status_code == 200
    assert owner.post("/api/team/members", json={"email": "amaka@lab.org"}).status_code == 200
    member = app.test_client()
    member.post("/api/auth/session", json={"idToken": "amaka"})
    me = store.get_user("amaka")
    assert me["team_owner"] == "boss" and effective(me)["is_pro"]
    assert member.get("/api/team/").get_json()["role"] == "member"
    # shared recipes
    owner.post("/api/recipes/", json={"name": "Field survey", "settings": {"rules": ["formatting"]}})
    rec = member.get("/api/recipes/").get_json()["recipes"]
    assert rec and rec[0]["shared"] is True


def test_seats_are_limited_and_removal_ends_access(env):
    app, store = env
    owner = app.test_client()
    owner.post("/api/auth/session", json={"idToken": "boss"})
    _team_plan(store, "boss")
    owner.post("/api/team/", json={"name": "Lab"})
    assert owner.post("/api/team/members", json={"email": "a@lab.org"}).status_code == 200
    assert owner.post("/api/team/members", json={"email": "b@lab.org"}).status_code == 200
    r = owner.post("/api/team/members", json={"email": "c@lab.org"})
    assert r.status_code == 400 and "seats" in r.get_json()["error"]
    m = app.test_client()
    m.post("/api/auth/session", json={"idToken": "a"})
    assert effective(store.get_user("a"))["is_pro"]
    owner.delete("/api/team/members", json={"email": "a@lab.org"})
    assert not effective(store.get_user("a"))["is_pro"]


def test_members_lose_pro_when_the_team_plan_lapses(env):
    app, store = env
    owner = app.test_client()
    owner.post("/api/auth/session", json={"idToken": "boss"})
    _team_plan(store, "boss", days=1)
    owner.post("/api/team/", json={"name": "Lab"})
    owner.post("/api/team/members", json={"email": "a@lab.org"})
    app.test_client().post("/api/auth/session", json={"idToken": "a"})
    assert not effective(store.get_user("a"), now=time.time() + 3 * 86400)["is_pro"]
