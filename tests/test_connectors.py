"""Live cleaning: Google Forms (responses sheet) and KoboToolbox. Uses the practice accounts and a fake Google API."""
import time

import pytest

from config import Config
from accounts import auth as auth_mod
from accounts import store as store_mod
from app import create_app
from connectors import google, sync
from connectors.secret import seal, unseal


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(Config, "RATE_LIMIT_PER_MINUTE", 100000)
    monkeypatch.setattr(Config, "DEMO_CONNECTORS", True)
    monkeypatch.setattr(Config, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(Config, "GOOGLE_CLIENT_SECRET", "")
    google._DEMO.clear()
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title()})
    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()
    c.post("/api/auth/session", json={"idToken": "p1"})
    store.upsert_user("p1", {"plan": "pro_monthly", "subscription_status": "active",
                             "subscription_expires": time.time() + 86400, "subscription_start": time.time()})
    return c, store


def test_free_users_see_the_upgrade(env):
    c, store = env
    store.upsert_user("p1", {"plan": "free", "subscription_status": "free"})
    assert c.get("/api/connect/status").status_code == 402
    assert c.get("/connect").status_code == 200


def test_connect_a_practice_google_form_writes_a_clean_tab_and_counts_new_responses(env):
    c, _ = env
    st = c.get("/api/connect/status").get_json()
    assert st["google"]["demo"] and st["google"]["connected"]
    files = c.get("/api/connect/google/picker").get_json()["files"]
    sid = files[0]["id"]
    conn = c.post("/api/connect/google/sheets", json={"spreadsheet_id": sid}).get_json()["connection"]
    assert conn["status"] == "ok" and conn["rows"] == 40 and conn["score_after"] >= conn["score_before"]
    title, rows, tabs = google.DemoGoogle.tab(sid, google.CLEAN_TAB)
    assert google.CLEAN_TAB in tabs and len(rows) >= 40
    _, original, _ = google.DemoGoogle.tab(sid, "Form responses 1")
    assert original[1][2] in ("F", "female", "Female", "male", "M", "Male", "FEMALE")   # responses tab untouched
    assert c.post(f"/api/connect/demo/{conn['id']}/responses", json={"n": 5}).get_json()["added"] == 5
    conn = c.post(f"/api/connect/{conn['id']}/sync").get_json()["connection"]
    assert conn["rows"] == 45 and conn["new_rows"] == 5 and len(conn["history"]) == 2
    assert c.get(f"/connect/demo-sheet/{sid}").status_code == 200


def test_batch_clean_all_and_settings(env):
    c, _ = env
    for f in c.get("/api/connect/google/picker").get_json()["files"]:
        c.post("/api/connect/google/sheets", json={"spreadsheet_id": f["id"]})
    r = c.post("/api/connect/sync-all").get_json()
    assert r["synced"] == 2
    cid = r["connections"][0]["id"]
    out = c.patch(f"/api/connect/{cid}", json={"auto": False, "email_summary": False}).get_json()["connection"]
    assert out["auto"] is False and out["email_summary"] is False
    assert c.delete(f"/api/connect/{cid}").status_code == 200


def test_practice_kobo_form_cleans_and_downloads(env):
    c, _ = env
    assert c.post("/api/connect/kobo", json={"demo": True}).status_code == 200
    forms = c.get("/api/connect/kobo/forms").get_json()["forms"]
    conn = c.post("/api/connect/kobo/forms", json={"form_id": forms[0]["id"]}).get_json()["connection"]
    assert conn["status"] == "ok" and conn["rows"] == 30
    csv = c.get(f"/api/connect/{conn['id']}/download")
    assert csv.status_code == 200 and b"Respondent gender" in csv.data


def test_background_sync_only_runs_when_due_and_for_pro(env):
    c, store = env
    sid = c.get("/api/connect/google/picker").get_json()["files"][0]["id"]
    conn = c.post("/api/connect/google/sheets", json={"spreadsheet_id": sid}).get_json()["connection"]
    assert sync.sync_due(now=time.time()) == 0                       # just synced
    assert sync.sync_due(now=time.time() + 3600) == 1                 # due an hour later
    store.upsert_user("p1", {"plan": "free", "subscription_status": "free"})
    assert sync.sync_due(now=time.time() + 7200) == 0                 # lapsed Pro: no background work


def test_tokens_are_encrypted_at_rest():
    s = seal("1//refresh-token")
    assert "refresh" not in s and unseal(s) == "1//refresh-token" and unseal("garbage") is None


def test_real_google_client_reads_and_writes_the_clean_tab(monkeypatch):
    calls = []

    class R:
        def __init__(self, j, code=200):
            self._j, self.status_code, self.ok = j, code, code < 400

        def json(self):
            return self._j

    def post(url, **kw):
        calls.append(("POST", url, kw.get("json")))
        if url == google.TOKEN_URL:
            return R({"access_token": "at", "expires_in": 3600})
        return R({})

    def get(url, **kw):
        calls.append(("GET", url, None))
        if url.endswith("/values/%27Form%20responses%201%27"):
            return R({"values": [["Name", "Gender"], ["Ada", "f"], ["Kofi", "M"]]})
        return R({"properties": {"title": "Survey (Responses)"}, "sheets": [{"properties": {"title": "Form responses 1"}}]})

    def put(url, **kw):
        calls.append(("PUT", url, kw.get("json")))
        return R({})

    monkeypatch.setattr(google.requests, "post", post)
    monkeypatch.setattr(google.requests, "get", get)
    monkeypatch.setattr(google.requests, "put", put)
    cli = google.GoogleClient("refresh")
    rows = cli.read("SID", "Form responses 1")
    df = sync.rows_to_frame(rows)
    cleaned, plain = sync.clean_frame(df, None, True)
    cli.write_clean("SID", sync.frame_to_rows(cleaned))
    assert any(m == "POST" and u.endswith(":batchUpdate") and j["requests"][0]["addSheet"]["properties"]["title"] == google.CLEAN_TAB
               for m, u, j in calls)
    put_call = [j for m, u, j in calls if m == "PUT"][0]
    assert put_call["values"][0] == ["Name", "Gender"] and len(put_call["values"]) == 3
