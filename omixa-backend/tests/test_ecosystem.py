"""The four parts working together for one student, without re-uploading or re-typing anything:
Forms (questionnaire + responses) -> Data (clean) -> Research (analyse, expert help) -> Academy (learn),
inside a university, with one account, one plan and one overview."""
import time

import pytest

import accounts.auth as auth_mod
import accounts.store as store_mod
from academy import courses
from accounts import institutions as inst
from config import Config
from app import create_app


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setattr(Config, "TEMP_DIR", str(tmp_path))
    monkeypatch.setattr(Config, "RATE_LIMIT_PER_MINUTE", 100000)
    store_mod.set_store_for_tests(store_mod.MemoryStore())
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title(), "email_verified": True})
    a = create_app()
    a.config["TESTING"] = True
    return a


def _c(app, uid):
    c = app.test_client()
    assert c.post("/api/auth/session", json={"idToken": uid}).status_code == 200
    return c


def test_one_student_across_forms_data_research_academy(app):
    reg, ada = _c(app, "registrar"), _c(app, "ada")
    u = inst.create("operator", "University of Port Harcourt", "UniPort", [], "pilot", 50, time.time() + 90 * 86400)
    inst.add_admin("operator", u["id"], "registrar@example.com")
    code = reg.post(f"/api/institution/{u['id']}/invites", json={"role": "student"}).get_json()["invite"]["code"]
    assert ada.post(f"/api/institution/join/{code}").status_code == 201                       # Pro through the university

    # Forms: build, publish, collect
    q = ada.post("/api/questionnaires/", json={}).get_json()["questionnaire"]
    qs = ada.put(f"/api/questionnaires/{q['id']}", json={"title": "Study habits", "questions": [
        {"type": "single_choice", "title": "Gender", "options": [{"label": "Female"}, {"label": "Male"}]},
        {"type": "number", "title": "Hours", "integer": True, "min": 0, "max": 100},
        {"type": "number", "title": "Score", "integer": True, "min": 0, "max": 100}]}).get_json()["questionnaire"]["questions"]
    ada.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    pub = app.test_client()
    for i in range(24):
        a = {qs[0]["id"]: qs[0]["options"][i % 2]["id"], qs[1]["id"]: 2 + i % 9, qs[2]["id"]: 50 + (i * 3) % 40}
        assert pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": a}).status_code == 201

    # Forms -> Data: one click, no download/upload
    job = ada.post(f"/api/questionnaires/{q['id']}/to-data").get_json()["job_id"]
    assert ada.post(f"/api/process/{job}", json={}).status_code == 200

    # Data -> Research and Forms -> Research
    pid = ada.post("/api/research/", json={"title": "Study habits and scores"}).get_json()["project"]["id"]
    d1 = ada.post(f"/api/research/{pid}/datasets", json={"job": job}).get_json()["dataset"]
    d2 = ada.post(f"/api/research/{pid}/datasets", json={"questionnaire": q["id"]}).get_json()["dataset"]
    assert d1["rows"] == d2["rows"] == 24
    r = ada.post(f"/api/research/{pid}/datasets/{d2['id']}/analyse", json={"tool": "correlation", "args": {"x": "Hours", "y": "Score"}})
    assert r.status_code == 200 and r.get_json()["automated"]                                 # Pro tool via the university seat

    # Research -> supervisor from the same university
    sup = _c(app, "profeze")
    scode = reg.post(f"/api/institution/{u['id']}/invites", json={"role": "supervisor"}).get_json()["invite"]["code"]
    sup.post(f"/api/institution/join/{scode}")
    reg.post(f"/api/institution/{u['id']}/members/ada", json={"supervisor": "profeze"})
    assert ada.get(f"/api/research/{pid}").get_json()["project"]["suggested_supervisor"]["uid"] == "profeze"
    assert ada.post(f"/api/research/{pid}/share", json={"email": "profeze@example.com"}).status_code == 200

    # Academy: a course included in Pro opens for her without paying
    t = _c(app, "drnkem")
    courses.set_instructor("operator", "drnkem@example.com", True)
    cat = courses.add_category("operator", "Data analysis")
    cid = t.post("/api/academy/teach", json={"title": "Reporting correlations", "category": cat["id"]}).get_json()["course"]["id"]
    t.post(f"/api/academy/teach/{cid}", json={"summary": "How to report Pearson r in Chapter 4 the way supervisors expect.", "price": 3000,
                                               "included_in_pro": True, "sections": [{"title": "One", "lessons": [{"type": "reading", "title": "Reporting r", "body": "Report r, df, p and what it means in plain words."}]}]})
    t.post(f"/api/academy/teach/{cid}/review")
    courses.set_status("operator", cid, "published")
    assert ada.post(f"/api/academy/courses/{cid}/enroll").status_code == 201

    # one overview across everything; the university sees counts only
    o = ada.get("/api/overview/").get_json()
    assert o["forms"]["responses_this_month"] == 24 and o["data"]["cleans_this_month"] == 1
    assert o["research"]["projects"] == 1 and o["academy"]["in_progress"] == 1 and o["institution"]["role"] == "Student"
    d = reg.get("/api/institution/").get_json()
    assert d["usage"]["ada"]["research_projects"] == 1 and "Study habits" not in str(d["usage"])
