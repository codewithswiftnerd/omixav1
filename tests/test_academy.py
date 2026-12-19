"""Omixa Academy: instructors build courses, staff publish, learners enrol (free / paid / Pro), quizzes are graded on
the server, assignments are marked, completion gives a certificate anyone can check."""
import io
import json
import time

import pytest

import accounts.auth as auth_mod
import accounts.store as store_mod
from academy import courses, learning
from config import Config
from routes import billing as billing_mod
from app import create_app
from tests.test_pro_accounts import _sign
from tests.test_research import FakePay


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(Config, "PAYSTACK_SECRET_KEY", "sk_test_secret")
    monkeypatch.setattr(Config, "PAYSTACK_PLAN_MONTHLY", "PLN_month")
    monkeypatch.setattr(Config, "PAYSTACK_PLAN_ANNUAL", "PLN_year")
    monkeypatch.setattr(Config, "TEMP_DIR", str(tmp_path))
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    pay = FakePay()
    billing_mod.set_client_for_tests(pay)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title(), "email_verified": True})
    app = create_app()
    app.config["TESTING"] = True
    return app, store, pay


def _c(app, uid):
    c = app.test_client()
    assert c.post("/api/auth/session", json={"idToken": uid}).status_code == 200
    return c


SECTIONS = [{"title": "Getting started", "lessons": [
    {"type": "video", "title": "What SPSS is for", "video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "minutes": 6, "preview": True},
    {"type": "reading", "title": "Variables and levels", "body": "Nominal, ordinal and scale variables, with examples from student surveys."},
    {"type": "quiz", "title": "Check yourself", "quiz": {"pass_pct": 50, "questions": [
        {"text": "Gender is which level?", "options": ["Nominal", "Scale"], "answer": 0, "why": "Categories without order."},
        {"text": "Age in years is?", "options": ["Ordinal", "Scale"], "answer": 1, "why": "Equal intervals."}]}},
    {"type": "assignment", "title": "Your codebook", "assignment": {"prompt": "Write a codebook for three questions from your own questionnaire."}}]}]


def _course(app, store, price=0, pro=False):
    t = _c(app, "drnkem")
    assert t.post("/api/academy/teach", json={"title": "SPSS for final-year projects"}).status_code == 403   # not an instructor yet
    courses.set_instructor("operator", "drnkem@example.com", True)
    cat = courses.add_category("operator", "Data analysis")
    cid = t.post("/api/academy/teach", json={"title": "SPSS for final-year projects", "category": cat["id"]}).get_json()["course"]["id"]
    r = t.post(f"/api/academy/teach/{cid}", json={"summary": "From a clean dataset to Chapter 4 tables, step by step.",
                                                  "price": price, "included_in_pro": pro, "sections": SECTIONS})
    assert r.status_code == 200, r.get_json()
    assert t.post(f"/api/academy/teach/{cid}/review").status_code == 200
    courses.set_status("operator", cid, "published")
    return cid, t


def test_build_publish_and_answers_stay_on_the_server(env):
    app, store, _ = env
    cid, t = _course(app, store)
    anon = app.test_client().get(f"/api/academy/courses/{cid}").get_json()["course"]
    lessons = anon["sections"][0]["lessons"]
    assert lessons[0]["embed"].startswith("https://www.youtube-nocookie.com/embed/")      # preview lesson opens
    assert "body" not in lessons[1] and "quiz" not in lessons[2]                          # others locked
    assert app.test_client().get("/api/academy/").get_json()["courses"][0]["lessons"] == 4
    with pytest.raises(courses.CourseError):
        courses.save({"uid": "drnkem", "academy_instructor": True}, cid, {"sections": [{"title": "x", "lessons": [{"type": "video", "title": "Bad", "video_url": "https://evil.example/x"}]}]})
    # someone else's course can't be edited
    o = _c(app, "other")
    store.upsert_user("other", {"academy_instructor": True})
    assert o.post(f"/api/academy/teach/{cid}", json={"title": "Hijacked course"}).status_code == 404


def test_learn_quiz_assignment_and_certificate(env):
    app, store, _ = env
    cid, t = _course(app, store)
    ada = _c(app, "ada")
    assert ada.post(f"/api/academy/courses/{cid}/enroll").status_code == 201
    v = ada.get(f"/api/academy/courses/{cid}").get_json()["course"]
    ls = v["sections"][0]["lessons"]
    assert "answer" not in json.dumps(ls[2]["quiz"])                                    # never sent to learners
    for l in ls[:2]:
        assert ada.post(f"/api/academy/courses/{cid}/lessons/{l['id']}/done").status_code == 200
    qs = ls[2]["quiz"]["questions"]
    bad = ada.post(f"/api/academy/courses/{cid}/lessons/{ls[2]['id']}/quiz", json={"answers": {qs[0]["id"]: 1, qs[1]["id"]: 0}}).get_json()
    assert bad["score"] == 0 and not bad["passed"] and bad["results"][0]["answer"] is None
    good = ada.post(f"/api/academy/courses/{cid}/lessons/{ls[2]['id']}/quiz", json={"answers": {qs[0]["id"]: 0, qs[1]["id"]: 1}}).get_json()
    assert good["passed"] and good["score"] == 100
    r = ada.post(f"/api/academy/courses/{cid}/lessons/{ls[3]['id']}/assignment",
                 data={"text": "Q1 gender: 1 = Female, 2 = Male. Q2 level: 1 = 200 ... Q3 hours: scale.", "file": (io.BytesIO(b"%PDF codebook"), "codebook.pdf")},
                 content_type="multipart/form-data")
    assert r.status_code == 201, r.get_json()
    subs = t.get(f"/api/academy/teach/{cid}/learners").get_json()["submissions"]
    assert t.get(f"/api/academy/teach/submissions/{subs[0]['id']}/file").data == b"%PDF codebook"
    assert t.post(f"/api/academy/teach/submissions/{subs[0]['id']}/grade", json={"status": "needs_work", "feedback": ""}).status_code == 400
    t.post(f"/api/academy/teach/submissions/{subs[0]['id']}/grade", json={"status": "approved", "feedback": "Clear and complete."})
    e = ada.get(f"/api/academy/courses/{cid}").get_json()["course"]["enrollment"]
    assert e["progress"] == 100 and e["certificate"].startswith("OMX-A-")
    cert = app.test_client().get(f"/api/academy/certificates/{e['certificate']}").get_json()["certificate"]
    assert cert["name"] == "Ada" and cert["course_title"] == "SPSS for final-year projects"
    pdf = app.test_client().get(f"/api/academy/certificates/{e['certificate']}.pdf")
    assert pdf.status_code == 200 and pdf.data[:4] == b"%PDF"
    assert app.test_client().get("/api/academy/certificates/OMX-A-NOPE").status_code == 404


def test_paid_course_and_pro_included(env):
    app, store, pay = env
    cid, _ = _course(app, store, price=5000, pro=True)
    ada = _c(app, "ada")
    r = ada.post(f"/api/academy/courses/{cid}/enroll")
    assert r.status_code == 402 and r.get_json()["price"] == 5000
    ref = ada.post(f"/api/academy/courses/{cid}/buy").get_json()["reference"]
    assert pay.calls[-1]["amount_kobo"] == 500000
    ev = {"event": "charge.success", "data": {"status": "success", "reference": ref, "amount": 500000, "currency": "NGN", "metadata": {"kind": "academy", "uid": "ada"}}}
    body = json.dumps(ev).encode()
    assert ada.post("/api/billing/webhook", data=body, headers={"x-paystack-signature": _sign(body)}).get_json()["outcome"] == "academy enrolled"
    assert learning.enrollment("ada", cid)["source"] == "paid"
    # Pro members get courses marked "included in Pro" without paying
    pro = _c(app, "bola")
    store.upsert_user("bola", {"pilot_until": time.time() + 86400})
    assert pro.post(f"/api/academy/courses/{cid}/enroll").status_code == 201
    assert learning.enrollment("bola", cid)["source"] == "pro"


def test_drafts_are_hidden_and_lessons_locked(env):
    app, store, _ = env
    _c(app, "drnkem")
    store.upsert_user("drnkem", {"academy_instructor": True})
    t = _c(app, "drnkem")
    cid = t.post("/api/academy/teach", json={"title": "Draft course here"}).get_json()["course"]["id"]
    assert app.test_client().get(f"/api/academy/courses/{cid}").status_code == 404
    assert _c(app, "ada").post(f"/api/academy/courses/{cid}/enroll").status_code == 404
    assert t.post(f"/api/academy/teach/{cid}/review").status_code == 400                # not ready
