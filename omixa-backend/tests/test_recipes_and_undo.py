"""Recipes ("clean it the same way again") and putting one column back as uploaded."""
import io
import time

import pandas as pd
import pytest

from config import Config
from accounts import auth as auth_mod
from accounts import store as store_mod
from app import create_app

CSV = b"Name,Gender,Country\nAda,F,ng\nKofi,male,Ghana\nAmina,FEMALE,nigeria\n"


@pytest.fixture
def pro(monkeypatch):
    monkeypatch.setattr(Config, "RATE_LIMIT_PER_MINUTE", 100000)
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@x.org", "name": t})
    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()
    c.post("/api/auth/session", json={"idToken": "p"})
    store.upsert_user("p", {"plan": "pro_monthly", "subscription_status": "active", "subscription_expires": time.time() + 86400})
    return c


def _job(c):
    return c.post("/api/upload/", data={"file": (io.BytesIO(CSV), "f.csv")}, content_type="multipart/form-data").get_json()["job_id"]


def _out(c, job):
    return pd.read_csv(io.BytesIO(c.get(f"/api/download/{job}?keep=1").data), dtype=str, keep_default_na=False)


def test_recipe_round_trip_and_validation(pro):
    r = pro.post("/api/recipes/", json={"name": "Monthly", "settings": {"rules": ["formatting"], "leave_as_is": ["Gender"]}})
    assert r.status_code == 201
    got = pro.get("/api/recipes/").get_json()["recipes"]
    assert got[0]["name"] == "Monthly" and got[0]["settings"]["leave_as_is"] == ["Gender"]
    assert pro.post("/api/recipes/", json={"name": "", "settings": {}}).status_code == 400
    assert pro.post("/api/recipes/", json={"name": "x", "settings": {"rules": "nope"}}).status_code == 400
    assert pro.delete(f"/api/recipes/{got[0]['id']}").status_code == 200


def test_putting_one_column_back_as_uploaded(pro):
    job = _job(pro)
    assert pro.post(f"/api/process/{job}", json={}).status_code == 200
    first = _out(pro, job)
    assert set(first["Gender"]) != {"F", "male", "FEMALE"}          # standardised
    assert pro.post(f"/api/process/{job}", json={"leave_as_is": ["Gender"]}).status_code == 200
    again = _out(pro, job)
    assert list(again["Gender"]) == ["F", "male", "FEMALE"]           # exactly as uploaded
    assert list(again["Country"]) == list(first["Country"])          # the rest is still cleaned


def test_free_users_cannot_save_recipes():
    from accounts.store import MemoryStore, set_store_for_tests
    set_store_for_tests(MemoryStore())
    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()
    assert c.get("/api/recipes/").status_code in (401, 402)
