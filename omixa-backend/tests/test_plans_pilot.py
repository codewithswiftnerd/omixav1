"""Free/Pro feature map, pilot access from the admin dashboard, and free SPSS from Omixa Data."""
import io
import time

import pytest

import accounts.auth as auth_mod
import accounts.store as store_mod
from accounts import features
from accounts.entitlements import effective
from app import create_app


def test_feature_map():
    free, pro = {"uid": "a"}, {"uid": "b", "pilot_until": time.time() + 3600}
    assert features.can(free, "forms.spss") and features.can(free, "data.spss") and features.can(free, "forms.to_data")
    assert not features.can(free, "data.stata") and not features.can(free, "forms.hide_branding")
    assert features.can(pro, "data.stata") and features.can(pro, "forms.hide_branding")
    assert features.limit(free, "forms.live") == 10 and features.limit(free, "forms.responses_per_month") == 2000
    assert features.limit(pro, "forms.live") == 200
    assert not features.can(free, "no.such.feature")


def test_pilot_is_pro_until_it_ends():
    now = time.time()
    eff = effective({"uid": "p", "pilot_until": now + 100, "pilot_granted_at": now})
    assert eff["is_pro"] and eff["plan"] == "pro_pilot" and not eff["renews"]
    assert not effective({"uid": "p", "pilot_until": now - 1})["is_pro"]


@pytest.fixture
def app_store(monkeypatch):
    from config import Config
    monkeypatch.setattr(Config, "RATE_LIMIT_PER_MINUTE", 100000)
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title(), "email_verified": True})
    app = create_app()
    app.config["TESTING"] = True
    return app, store


def test_admin_grants_and_ends_pilot(app_store):
    from accounts import admin_users
    app, store = app_store
    app.test_client().post("/api/auth/session", json={"idToken": "kemi"})
    admin = {"actor": "operator", "role": "super_admin"}
    with app.app_context():
        until = time.time() + 30 * 86400
        s = admin_users.grant_pilot(admin, "kemi", until, "UniPort pilot")
        assert s["plan"] == "pro_pilot" and s["is_pro"] and s["pilot_note"] == "UniPort pilot"
        with pytest.raises(admin_users.AdminError):
            admin_users.grant_pilot(admin, "kemi", time.time() + 900 * 86400, "")
        s = admin_users.grant_pilot(admin, "kemi", None, "")
        assert s["plan"] == "free"



def test_free_user_gets_spss_but_not_stata(app_store):
    app, _ = app_store
    c = app.test_client()
    data = b"name,state,age\nAda,Lagos,21\nBola,lagos ,22\nChi,Rivers,23\n"
    r = c.post("/api/upload/", data={"file": (io.BytesIO(data), "s.csv")}, content_type="multipart/form-data")
    assert r.status_code in (200, 201), r.get_json()
    job = r.get_json()["job_id"]
    assert c.post(f"/api/process/{job}", json={}).status_code == 200
    sav = c.get(f"/api/pro/{job}/spss.sav")
    assert sav.status_code == 200 and sav.data[:4] == b"$FL2"
    assert c.get(f"/api/pro/{job}/spss.zip").status_code == 200
    assert c.get(f"/api/pro/{job}/export.dta").status_code in (401, 402, 403)
