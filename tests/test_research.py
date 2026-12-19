"""Omixa Research: projects, datasets from Forms/Data/upload, automated analysis, supervisor sharing, and the paid
expert-help flow (quote -> Paystack -> specialist -> deliverable -> approval) with its access rules."""
import io
import json
import time

import pytest

import accounts.auth as auth_mod
import accounts.store as store_mod
from accounts import staff
from config import Config
from research import analysis, services
from routes import billing as billing_mod
from app import create_app
from tests.test_pro_accounts import _sign

SURVEY = ("gender,level,hours,score,satisfied\n" + "\n".join(
    f"{'Female' if i % 2 else 'Male'},{[200, 300, 400][i % 3]},{5 + i % 7},{50 + (i * 7) % 40 + (5 if i % 2 else 0)},{'Yes' if i % 3 else 'No'}"
    for i in range(60))).encode()


class FakePay:
    def __init__(self):
        self.calls, self.verify_result = [], None

    def initialize_payment(self, **kw):
        self.calls.append(kw)
        return {"authorization_url": "https://checkout.paystack.test/r", "reference": kw["reference"]}

    def verify(self, ref):
        return self.verify_result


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


def _project(c):
    r = c.post("/api/research/", json={"title": "Study habits and grades", "level": "undergraduate", "field": "Biochemistry"})
    assert r.status_code == 201, r.get_json()
    pid = r.get_json()["project"]["id"]
    d = c.post(f"/api/research/{pid}/datasets", data={"file": (io.BytesIO(SURVEY), "survey.csv")}, content_type="multipart/form-data")
    assert d.status_code == 201, d.get_json()
    return pid, d.get_json()["dataset"]["id"]


def test_analysis_tools_give_numbers_and_plain_readings():
    import pandas as pd
    df = pd.read_csv(io.BytesIO(SURVEY), dtype=str)
    f = analysis.frequencies(df, "gender")
    assert f["n"] == 60 and {r[0] for r in f["rows"]} == {"Female", "Male"}
    x = analysis.crosstab(df, "gender", "satisfied")
    assert x["test"]["df"] == 1 and 0 <= x["test"]["p"] <= 1 and "not cause" in x["reading"]
    g = analysis.compare_groups(df, "score", "gender")
    assert g["test"]["name"].startswith("Independent") and "Mann-Whitney" in g["reading"]
    a = analysis.compare_groups(df, "score", "level")
    assert a["test"]["df"] == [2, 57]
    r = analysis.correlation(df, "hours", "score")
    assert -1 <= r["test"]["pearson_r"] <= 1 and "Automated" in r["note"]
    with pytest.raises(analysis.AnalysisError):
        analysis.run(df, "correlation", {"x": "gender", "y": "gender"})


def test_projects_datasets_and_plan_limits(env):
    app, store, _ = env
    c = _c(app, "ada")
    pid, did = _project(c)
    v = c.get(f"/api/research/{pid}/datasets/{did}/variables").get_json()
    assert v["rows"] == 60 and {x["name"] for x in v["variables"]} == {"gender", "level", "hours", "score", "satisfied"}
    ok = c.post(f"/api/research/{pid}/datasets/{did}/analyse", json={"tool": "crosstab", "args": {"row": "gender", "col": "satisfied"}})
    assert ok.status_code == 200 and ok.get_json()["automated"]
    pro = c.post(f"/api/research/{pid}/datasets/{did}/analyse", json={"tool": "correlation", "args": {"x": "hours", "y": "score"}})
    assert pro.status_code == 402                                                # advanced tools are Pro
    store.upsert_user("ada", {"pilot_until": time.time() + 86400})
    assert c.post(f"/api/research/{pid}/datasets/{did}/analyse", json={"tool": "correlation", "args": {"x": "hours", "y": "score"}}).status_code == 200
    store.upsert_user("ada", {"pilot_until": 0})
    for i in range(2):
        assert c.post("/api/research/", json={"title": f"Project {i + 2}"}).status_code == 201
    r = c.post("/api/research/", json={"title": "One too many"})
    assert r.status_code == 402 and r.get_json()["upgrade_required"]               # Free: 3 projects
    # Forms -> Research
    q = c.post("/api/questionnaires/", json={}).get_json()["questionnaire"]
    qs = c.put(f"/api/questionnaires/{q['id']}", json={"title": "Hostel", "questions": [{"type": "short_text", "title": "Name"}]}).get_json()["questionnaire"]["questions"]
    c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    app.test_client().post(f"/api/f/{q['public_id']}/responses", json={"answers": {qs[0]["id"]: "Ngozi"}})
    d2 = c.post(f"/api/research/{pid}/datasets", json={"questionnaire": q["id"]})
    assert d2.status_code == 201 and d2.get_json()["dataset"]["rows"] == 1
    # Data -> Research (needs the browser session that cleaned it)
    up = c.post("/api/upload/", data={"file": (io.BytesIO(SURVEY), "grades.csv")}, content_type="multipart/form-data").get_json()["job_id"]
    c.post(f"/api/process/{up}", json={})
    assert c.post(f"/api/research/{pid}/datasets", json={"job": up}).status_code == 201
    assert _c(app, "eve").post(f"/api/research/{pid}/datasets", json={"job": up}).status_code == 404


def test_supervisor_sees_and_comments_but_not_raw_data(env):
    app, store, _ = env
    ada, prof = _c(app, "ada"), _c(app, "profeze")
    pid, did = _project(ada)
    assert prof.get(f"/api/research/{pid}").status_code == 404
    assert ada.post(f"/api/research/{pid}/share", json={"email": "profeze@example.com"}).status_code == 200
    v = prof.get(f"/api/research/{pid}").get_json()["project"]
    assert v["role"] == "supervisor" and prof.get("/api/research/").get_json()["shared"][0]["id"] == pid
    assert prof.get(f"/api/research/{pid}/datasets/{did}/download").status_code == 403    # no raw data
    assert prof.post(f"/api/research/{pid}", json={"title": "Hacked"}).status_code == 403
    assert prof.post(f"/api/research/{pid}/comments", json={"text": "Check your sampling frame."}).status_code == 201
    assert ada.get(f"/api/research/{pid}").get_json()["project"]["comments"][0]["text"] == "Check your sampling frame."
    ada.post(f"/api/research/{pid}/unshare", json={"uid": "profeze"})
    assert prof.get(f"/api/research/{pid}").status_code == 404 and prof.get("/api/research/").get_json()["shared"] == []


def _hook(c, event):
    body = json.dumps(event).encode()
    return c.post("/api/billing/webhook", data=body, headers={"x-paystack-signature": _sign(body)})


def test_expert_help_paid_end_to_end(env):
    app, store, pay = env
    ada = _c(app, "ada")
    pid, did = _project(ada)
    store.upsert_user("ada", {"email": "ada@example.com"})
    r = ada.post(f"/api/research/{pid}/requests", json={"service": "analysis", "details": "I need help choosing tests for hours vs score by gender.",
                                                        "share_datasets": [did]})
    assert r.status_code == 201
    rid = r.get_json()["request"]["id"]
    assert ada.post(f"/api/research/requests/{rid}/pay").status_code == 400          # no quote yet
    admin = {"actor": "operator", "role": staff.SUPER_ADMIN, "uid": None}
    services.quote(admin, rid, 25000, 7, "Includes SPSS output and a call.")
    pr = ada.post(f"/api/research/requests/{rid}/pay").get_json()
    assert pay.calls[0]["amount_kobo"] == 2_500_000
    ref = pr["reference"]
    # wrong amount is refused, right amount marks it paid, and a second delivery is a duplicate
    bad = {"event": "charge.success", "data": {"status": "success", "reference": ref, "amount": 100, "currency": "NGN", "metadata": {"kind": "research", "uid": "ada"}}}
    assert "does not match" in _hook(ada, bad).get_json()["outcome"]
    good = {"event": "charge.success", "data": {"status": "success", "reference": ref, "amount": 2_500_000, "currency": "NGN", "metadata": {"kind": "research", "uid": "ada"}}}
    assert _hook(ada, good).get_json()["outcome"] == "research paid"
    assert _hook(ada, good).get_json()["outcome"] == "duplicate"
    assert services.get(rid)["status"] == "paid"
    # a specialist is assigned; only they can open the shared data and deliver
    _c(app, "kunle")
    store.upsert_user("kunle", {"staff_role": staff.SPECIALIST})
    services.assign(admin, rid, "kunle")
    spec = {"actor": "staff:kunle", "role": staff.SPECIALIST, "uid": "kunle"}
    other = {"actor": "staff:bimbo", "role": staff.SPECIALIST, "uid": "bimbo"}
    with pytest.raises(services.ServiceError):
        services.staff_get(other, rid)
    assert [r["id"] for r in services.staff_list(spec)] == [rid] and services.staff_list(other) == []
    services.start_work(spec, rid)
    with pytest.raises(services.ServiceError):
        services.deliver(spec, rid, "")                                              # needs a deliverable
    services.add_file("staff:kunle", services.get(rid), "deliverable", "Analysis report.pdf", b"%PDF-1.4 report")
    services.deliver(spec, rid, "Report and SPSS output attached.")
    view = ada.get(f"/api/research/{pid}").get_json()["project"]["requests"][0]
    assert view["status"] == "delivered" and view["files"][0]["name"] == "Analysis report.pdf"
    dl = ada.get(f"/api/research/requests/{rid}/files/{view['files'][0]['id']}")
    assert dl.status_code == 200 and dl.data.startswith(b"%PDF")
    assert ada.post(f"/api/research/requests/{rid}/changes", json={"note": "Please add effect sizes."}).status_code == 200
    services.start_work(spec, rid)
    services.deliver(spec, rid, "Effect sizes added.")
    assert ada.post(f"/api/research/requests/{rid}/approve").get_json()["request"]["status"] == "completed"
    assert _c(app, "eve").post(f"/api/research/requests/{rid}/approve").status_code == 404


def test_staff_api_roles(env):
    app, store, _ = env
    c = app.test_client()
    assert c.get("/admin/api/research").status_code == 401
