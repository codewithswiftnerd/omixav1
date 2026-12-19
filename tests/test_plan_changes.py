"""Admin-set plan limits and the 30-day plan-change process (grace, notices, emails, export protection)."""
import time

import pytest

import accounts.auth as auth_mod
import accounts.store as store_mod
from accounts import features, plan_settings, transitions
from app import create_app

DAY = 86400


@pytest.fixture
def env(monkeypatch):
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    plan_settings.clear_cache(); transitions.clear_cache()
    sent = []
    from accounts import emails
    monkeypatch.setattr(emails, "send_plan_change", lambda u, t: sent.append((u["uid"], t["title"])) or True)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title(), "email_verified": True})
    app = create_app()
    app.config["TESTING"] = True
    yield app, store, sent
    plan_settings.clear_cache(); transitions.clear_cache()


def _signin(app, uid):
    c = app.test_client()
    assert c.post("/api/auth/session", json={"idToken": uid}).status_code == 200
    return c


def test_admin_can_raise_free_but_not_cut_it(env):
    app, store, _ = env
    plan_settings.update("op", limits={"forms.live": {"free": 15}})
    assert features.limit({"uid": "x"}, "forms.live") == 15
    with pytest.raises(plan_settings.SettingsError) as e:
        plan_settings.update("op", limits={"forms.live": {"free": 12}})
    assert e.value.status == 409
    plan_settings.update("op", features={"data.stata": True})            # making something free is instant
    assert features.can({"uid": "x"}, "data.stata")
    with pytest.raises(plan_settings.SettingsError):
        plan_settings.update("op", features={"data.stata": False})        # taking it back needs notice
    with pytest.raises(plan_settings.SettingsError):
        plan_settings.update("op", features={"forms.export": False})      # own-data export: never
    with pytest.raises(plan_settings.SettingsError):
        plan_settings.update("op", limits={"forms.live": {"pro": 3}})     # Pro below Free


def test_transition_needs_30_days_and_never_touches_exports(env):
    now = time.time()
    with pytest.raises(transitions.TransitionError):
        transitions.create("op", "feature", "SPSS moves to Pro", "x" * 30, feature="forms.spss", effective_at=now + 10 * DAY)
    with pytest.raises(transitions.TransitionError):
        transitions.create("op", "feature", "Exports move", "x" * 30, feature="forms.export", effective_at=now + 40 * DAY)
    with pytest.raises(transitions.TransitionError):
        transitions.create("op", "limit", "Fewer live forms", "x" * 30, limit="forms.live", new_free_limit=50,
                           effective_at=now + 40 * DAY)                    # that's a raise, not a cut


def test_feature_move_grandfathers_people_who_used_it(env):
    app, store, sent = env
    old, new = _signin(app, "ada"), _signin(app, "bola")
    store.upsert_user("ada", {"used_features": {"forms.spss": time.time() - 5 * DAY}})
    now = time.time()
    t = transitions.create("op", "feature", "SPSS downloads move to Pro",
                           "We are moving SPSS downloads of responses to Pro to cover hosting costs.",
                           feature="forms.spss", effective_at=now + 31 * DAY, grace_until=now + 120 * DAY, now=now)
    assert t["affected"] == 1 and sent == [("ada", "SPSS downloads move to Pro")]
    ada, bola = store.get_user("ada"), store.get_user("bola")
    # before the date: free for everyone
    assert features.can(ada, "forms.spss") and features.can(bola, "forms.spss")
    # after the date: only people with grace (and Pro)
    later = now + 40 * DAY
    assert transitions.feature_removed_from_free("forms.spss", later)
    import accounts.transitions as tr
    real = tr.time.time
    tr.time.time = lambda: later
    try:
        assert features.can(ada, "forms.spss") and not features.can(bola, "forms.spss")
        tr.time.time = lambda: now + 121 * DAY
        assert not features.can(ada, "forms.spss")                       # grace ended
        assert features.can(bola, "forms.export")                        # own data always
    finally:
        tr.time.time = real
    # notices: ada personal, bola general
    na = old.get("/api/notifications/").get_json()["notices"]
    nb = new.get("/api/notifications/").get_json()["notices"]
    assert na[0]["source"] == "personal" and nb[0]["source"] == "general"
    assert old.post(f"/api/notifications/{na[0]['id']}/read").status_code == 200
    assert new.post(f"/api/notifications/{nb[0]['id']}/read").status_code == 200
    assert old.get("/api/notifications/").get_json()["notices"] == [] and new.get("/api/notifications/").get_json()["notices"] == []
    assert transitions.notices(t["id"])[0]["read_at"]
    # cancelling gives it back to everyone
    transitions.cancel("op", t["id"])
    tr.time.time = lambda: later
    try:
        assert features.can(store.get_user("bola"), "forms.spss")
    finally:
        tr.time.time = real


def test_limit_cut_keeps_old_limit_for_existing_accounts(env):
    app, store, _ = env
    _signin(app, "ada")
    store.upsert_user("ada", {"created_at": time.time() - 10 * DAY})
    now = time.time()
    transitions.create("op", "limit", "Free live forms go from 10 to 5", "Fewer live forms on Free from next month.",
                       limit="forms.live", new_free_limit=5, effective_at=now + 30 * DAY, grace_until=now + 60 * DAY, now=now)
    import accounts.transitions as tr
    real = tr.time.time
    tr.time.time = lambda: now + 31 * DAY
    try:
        assert features.limit(store.get_user("ada"), "forms.live") == 10      # kept during grace
        assert features.limit({"uid": "newbie", "created_at": now + DAY}, "forms.live") == 5
        transitions.extend_grace("op", "ada", "limit:forms.live", now + 400 * DAY)
        assert store.get_user("ada")["grace"]["limit:forms.live"]["until"] == now + 400 * DAY
    finally:
        tr.time.time = real


def test_admin_api_is_super_admin_only(env):
    app, store, _ = env
    c = app.test_client()
    assert c.get("/admin/api/plans").status_code in (302, 401, 403)
