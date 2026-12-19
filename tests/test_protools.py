"""Pro tools on a cleaned file: free preview, thesis pack, codebook, exports, certificate + verify, ask your data,
Nigeria-first cleaning and merging look-alike records."""
import io
import os
import time
import zipfile

import pandas as pd
import pytest

from config import Config
from accounts import auth as auth_mod
from accounts import store as store_mod
from app import create_app

SURVEY = open(os.path.join(os.path.dirname(__file__), "fixtures_thesis_survey.csv"), "rb").read()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(Config, "RATE_LIMIT_PER_MINUTE", 100000)
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title()})
    app = create_app()
    app.config["TESTING"] = True
    return app, store


def _pro(store, uid="pro1"):
    store.upsert_user(uid, {"plan": "pro_monthly", "subscription_status": "active",
                            "subscription_expires": time.time() + 86400, "subscription_start": time.time()})


def _cleaned(c, rules=None):
    r = c.post("/api/upload/", data={"file": (io.BytesIO(SURVEY), "survey.csv")}, content_type="multipart/form-data")
    job = r.get_json()["job_id"]
    body = {} if rules is None else {"rules": rules}
    r = c.post(f"/api/process/{job}", json=body)
    assert r.status_code == 200, r.get_json()
    return job


def test_free_preview_shows_a_real_first_table_and_locks_the_rest(env):
    app, _ = env
    c = app.test_client()
    job = _cleaned(c)
    p = c.get(f"/api/pro/{job}/preview").get_json()
    assert p["is_pro"] is False
    assert p["thesis"]["first"]["title"].startswith("Demographic characteristics")
    assert any(r[1] == "Female" for r in p["thesis"]["first"]["rows"])
    assert len(p["thesis"]["locked"]) >= 4 and p["codebook"]["total"] == 12
    assert p["ask"]["sample"]["understood"] is True


def test_pro_downloads_are_gated(env):
    app, _ = env
    c = app.test_client()
    job = _cleaned(c)
    for path in ("thesis.docx", "codebook.xlsx", "export.dta"):
        assert c.get(f"/api/pro/{job}/{path}").status_code == 402
    for path in ("spss.zip", "spss.sav"):                     # basic SPSS stays free
        assert c.get(f"/api/pro/{job}/{path}").status_code == 200
    assert c.post(f"/api/pro/{job}/certificate").status_code == 402


def test_pro_user_gets_every_output_and_a_verifiable_certificate(env):
    app, store = env
    c = app.test_client()
    c.post("/api/auth/session", json={"idToken": "pro1"})
    _pro(store)
    job = _cleaned(c)
    docx = c.get(f"/api/pro/{job}/thesis.docx")
    assert docx.status_code == 200 and docx.data[:2] == b"PK"
    from docx import Document
    text = "\n".join(p.text for p in Document(io.BytesIO(docx.data)).paragraphs)
    assert "Table 4.1: Demographic characteristics of respondents" in text and "Decision rule" in text
    xl = c.get(f"/api/pro/{job}/codebook.xlsx")
    assert xl.status_code == 200
    dta = c.get(f"/api/pro/{job}/export.dta")
    back = pd.read_stata(io.BytesIO(dta.data))
    assert "gender" in back.columns and set(back["gender"].dropna()) <= {"Female", "Male"}
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/pro/{job}/spss.zip").data))
    sps = z.read("import.sps").decode()
    assert "VARIABLE LABELS" in sps and "VALUE LABELS" in sps and "data.csv" in z.namelist()
    cert = c.post(f"/api/pro/{job}/certificate")
    assert cert.status_code == 200 and cert.data[:4] == b"%PDF"
    cid = cert.headers["Content-Disposition"].split("certificate_")[1].split(".pdf")[0]
    rec = c.get(f"/api/verify/{cid}").get_json()
    import hashlib
    cleaned = c.get(f"/api/download/{job}?keep=1").data
    assert rec["sha256"] == hashlib.sha256(cleaned).hexdigest()
    assert "owner_hash" not in rec
    assert c.get(f"/verify/{cid}").status_code == 200 and c.get("/verify/OMX-NOPE-NOPE").status_code == 404


def test_free_users_get_two_questions_per_file(env):
    app, _ = env
    c = app.test_client()
    job = _cleaned(c)
    a = c.post(f"/api/pro/{job}/ask", json={"question": "How many respondents are from Lagos?"}).get_json()
    assert a["understood"] and "of 60" in a["answer"] and a["free_left"] == 1
    assert c.post(f"/api/pro/{job}/ask", json={"question": "what percentage are male"}).status_code == 200
    assert c.post(f"/api/pro/{job}/ask", json={"question": "how many people"}).status_code == 402


def test_another_browser_cannot_use_someone_elses_file(env):
    app, _ = env
    owner = app.test_client()
    job = _cleaned(owner)
    stranger = app.test_client()
    assert stranger.get(f"/api/pro/{job}/preview").status_code == 404


def test_nigeria_pack_and_merge_are_pro_only_and_work(env):
    app, store = env
    c = app.test_client()
    r = c.post("/api/upload/", data={"file": (io.BytesIO(SURVEY), "s.csv")}, content_type="multipart/form-data")
    job = r.get_json()["job_id"]
    assert c.post(f"/api/process/{job}", json={"rules": ["nigeria_pack"]}).status_code == 402
    c.post("/api/auth/session", json={"idToken": "pro1"})
    _pro(store)
    job = _cleaned(c, rules=["formatting", "nigeria_pack"])
    df = pd.read_csv(io.BytesIO(c.get(f"/api/download/{job}?keep=1").data), dtype=str, keep_default_na=False)
    assert set(df["Level"]) <= {"100 Level", "200 Level", "300 Level", "400 Level"}
    assert "Lagos" in set(df["State of Origin"]) and "lagos state" not in set(df["State of Origin"])


def test_merge_look_alike_records_only_when_nothing_conflicts():
    from cleaning.rules import apply_rules
    df = pd.DataFrame({"Name": ["Ada Obi", "ada obi.", "Kofi", "Kofi"], "Email": ["ada@x.com", "ADA@x.com ", "k@x.com", "k@x.com"],
                       "Phone": ["0803 412 7789", "", "0244 111 222", "0255 333 444"]})
    out, log = apply_rules(df.copy(), rules=["near_duplicate_merge"])
    assert len(out) == 3                                   # Ada merged, Kofi kept apart (two different phones)
    assert out.iloc[0]["Phone"] == "0803 412 7789"
    det = log["details"]["near_duplicate_merge"]
    assert det["rows_removed"] == 1 and det["not_merged_conflicts"]


def test_nigerian_values():
    from cleaning import nigeria
    assert nigeria.standardize_state("lagos state") == "Lagos"
    assert nigeria.standardize_state("Akwa-Ibom") == "Akwa Ibom"
    assert nigeria.standardize_state("Abuja") == "FCT"
    assert nigeria.standardize_state("Atlantis") is None
    assert nigeria.naira_to_number("₦5,000") == "5000" and nigeria.naira_to_number("N12k") == "12000"
    assert nigeria.naira_to_number("hello") is None
    assert nigeria.standardize_level("200L") == "200 Level"
