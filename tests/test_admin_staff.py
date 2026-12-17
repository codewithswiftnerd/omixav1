"""Staff roles, permissions and user management in the admin dashboard (accounts/staff.py, accounts/admin_users.py)."""
import re
import time

import pytest

import accounts.auth as auth_mod
import accounts.store as store_mod
import db as metadata_db
from accounts import admin_users
from app import create_app
from config import Config


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(Config, "SUPER_ADMIN_EMAILS", ("owner@example.com",))
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    admin_users.invalidate_cache()
    verified = {"owner": True, "sneaky": False}
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": ("owner@example.com" if t in ("owner", "sneaky") else f"{t}@example.com"),
                                               "name": t.title(), "provider": "google.com", "email_verified": verified.get(t, True)})
    app = create_app()
    app.config["TESTING"] = True
    yield app, store
    admin_users.invalidate_cache()


def _sign_in(app, uid):
    c = app.test_client()
    r = c.post("/api/auth/session", json={"idToken": uid})
    assert r.status_code == 200, r.get_json()
    return c


def _csrf(c):
    r = c.get("/admin/")
    assert r.status_code == 200
    return re.search(rb'data-csrf="([^"]+)"', r.data).group(1).decode()


def _make_user(app, uid):
    _sign_in(app, uid)
    admin_users.invalidate_cache()


def test_regular_user_gets_no_admin_access(env):
    app, _ = env
    c = _sign_in(app, "amaka")
    assert c.get("/admin/api/overview").status_code == 401
    r = c.get("/admin/")
    assert r.status_code == 302 and "/admin/login" in r.headers["Location"]
    assert b"have admin access" in c.get("/admin/login").data


def test_owner_email_is_super_admin_only_when_verified(env):
    app, _ = env
    owner = _sign_in(app, "owner")
    assert owner.get("/admin/api/me").get_json()["role"] == "super_admin"
    sneaky = _sign_in(app, "sneaky")      # same email, NOT verified
    assert sneaky.get("/admin/api/me").status_code == 401


def test_overview_counts_real_accounts_and_ranges(env):
    app, store = env
    owner = _sign_in(app, "owner")
    for u in ("ada", "kofi"):
        _make_user(app, u)
    store.upsert_user("kofi", {"created_at": time.time() - 40 * 86400})
    admin_users.invalidate_cache()
    d = owner.get("/admin/api/overview?range=30d").get_json()
    assert d["accounts"]["total"] == 3 and d["accounts"]["new"] == 2
    assert len(d["series"]["labels"]) == 30 and sum(d["series"]["signups"]) == 2
    assert "revenue" in d
    assert owner.get("/admin/api/overview?range=custom&start=2026-01-05&end=2026-01-01").status_code == 400
    assert owner.get("/admin/api/overview?range=all").status_code == 200


def test_support_role_limits(env):
    app, store = env
    owner = _sign_in(app, "owner")
    _make_user(app, "sam")
    _make_user(app, "ada")
    tok = _csrf(owner)
    assert owner.post("/admin/api/staff", json={"email": "sam@example.com", "role": "support"},
                      headers={"X-CSRF-Token": tok}).status_code == 200
    sam = _sign_in(app, "sam")
    stok = _csrf(sam)
    me = sam.get("/admin/api/me").get_json()
    assert me["role"] == "support" and "users" in [s["id"] for s in me["sections"]]
    assert "revenue" not in sam.get("/admin/api/overview").get_json()
    assert sam.get("/admin/api/users/list?q=ada").get_json()["total"] == 1
    assert "payments" not in sam.get("/admin/api/users/ada").get_json()
    # may suspend, may not ban, delete, export or manage staff
    assert sam.post("/admin/api/users/ada/status", json={"status": "suspended"}, headers={"X-CSRF-Token": stok}).status_code == 200
    assert sam.post("/admin/api/users/ada/status", json={"status": "banned"}, headers={"X-CSRF-Token": stok}).status_code == 403
    assert sam.post("/admin/api/users/ada/delete", json={"confirm_email": "ada@example.com"}, headers={"X-CSRF-Token": stok}).status_code == 403
    assert sam.get("/admin/api/users/export.csv").status_code == 403
    assert sam.get("/admin/api/staff").status_code == 403
    assert sam.post("/admin/api/staff", json={"email": "ada@example.com", "role": "admin"}, headers={"X-CSRF-Token": stok}).status_code == 403
    # removing the role ends access straight away
    assert owner.post("/admin/api/staff", json={"email": "sam@example.com", "role": None}, headers={"X-CSRF-Token": tok}).status_code == 200
    assert sam.get("/admin/api/me").status_code == 401


def test_suspend_signs_the_person_out_and_blocks_sign_in(env):
    app, store = env
    owner = _sign_in(app, "owner")
    ada = _sign_in(app, "ada")
    admin_users.invalidate_cache()
    assert ada.get("/api/auth/me").get_json()["user"]["uid"] == "ada"
    tok = _csrf(owner)
    r = owner.post("/admin/api/users/ada/status", json={"status": "suspended", "reason": "spam uploads"}, headers={"X-CSRF-Token": tok})
    assert r.status_code == 200 and r.get_json()["status"] == "suspended"
    assert ada.get("/api/auth/me").status_code in (401, 403)          # old session is gone
    r = app.test_client().post("/api/auth/session", json={"idToken": "ada"})
    assert r.status_code == 403 and r.get_json()["account_blocked"]
    assert owner.post("/admin/api/users/ada/status", json={"status": "active"}, headers={"X-CSRF-Token": tok}).status_code == 200
    assert app.test_client().post("/api/auth/session", json={"idToken": "ada"}).status_code == 200
    actions = [a["action"] for a in metadata_db.list_audit(target="ada")[0]]
    assert "user.suspended" in actions and "user.restored" in actions


def test_status_change_needs_csrf_and_cannot_target_self_or_owner(env):
    app, _ = env
    owner = _sign_in(app, "owner")
    _make_user(app, "ada")
    tok = _csrf(owner)
    assert owner.post("/admin/api/users/ada/status", json={"status": "suspended"}).status_code == 403   # no CSRF token
    assert owner.post("/admin/api/users/owner/status", json={"status": "suspended"}, headers={"X-CSRF-Token": tok}).status_code == 403


def test_delete_requires_typed_email_and_removes_everything(env):
    app, store = env
    owner = _sign_in(app, "owner")
    _make_user(app, "ada")
    store.save_profile("ada", None, {"name": "p"})
    store.upsert_user("ada", {"plan": "pro_monthly", "subscription_status": "active", "subscription_expires": time.time() + 86400})
    admin_users.invalidate_cache()
    tok = _csrf(owner)
    r = owner.post("/admin/api/users/ada/delete", json={"confirm_email": "wrong@example.com"}, headers={"X-CSRF-Token": tok})
    assert r.status_code == 400
    r = owner.post("/admin/api/users/ada/delete", json={"confirm_email": "ADA@example.com"}, headers={"X-CSRF-Token": tok})
    assert r.status_code == 409          # active paid plan needs the extra tick
    r = owner.post("/admin/api/users/ada/delete", json={"confirm_email": "ada@example.com", "acknowledge_paid": True}, headers={"X-CSRF-Token": tok})
    assert r.status_code == 200
    assert store.get_user("ada") is None and store.count_profiles("ada") == 0
    assert metadata_db.list_audit(action="user.deleted")[1] == 1


def test_user_list_filters_and_csv_is_formula_safe(env):
    app, store = env
    owner = _sign_in(app, "owner")
    _make_user(app, "ada")
    store.upsert_user("ada", {"name": "=HYPERLINK(\"x\")"})
    _make_user(app, "kofi")
    store.upsert_user("kofi", {"plan": "pro_annual", "subscription_status": "active", "subscription_expires": time.time() + 9e5})
    admin_users.invalidate_cache()
    assert owner.get("/admin/api/users/list?plan=pro").get_json()["total"] == 1
    assert owner.get("/admin/api/users/list?plan=staff").get_json()["total"] == 1   # the owner
    page = owner.get("/admin/api/users/list?limit=1&offset=1").get_json()
    assert page["total"] == 3 and len(page["users"]) == 1
    csv = owner.get("/admin/api/users/export.csv").data.decode()
    assert "'=HYPERLINK" in csv and "kofi@example.com" in csv
    assert metadata_db.list_audit(action="users.exported")[1] == 1


def test_operator_login_is_still_super_admin(client):
    from tests.test_admin import _login
    _login(client)
    assert client.get("/admin/api/me").get_json()["role"] == "super_admin"
