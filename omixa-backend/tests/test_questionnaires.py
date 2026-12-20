"""Questionnaire builder: definitions, publishing, respondents, limits, exports and owner isolation."""
import io
import time

import pytest

import accounts.auth as auth_mod
import accounts.store as store_mod
from app import create_app
from config import Config
from questionnaires import model


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(Config, "QNR_FREE_MAX_LIVE", 1)
    monkeypatch.setattr(Config, "QNR_FREE_RESPONSES_PER_MONTH", 3)
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title(), "email_verified": True})
    app = create_app()
    app.config["TESTING"] = True
    return app, store


def _user(app, uid):
    c = app.test_client()
    assert c.post("/api/auth/session", json={"idToken": uid}).status_code == 200
    return c


QUESTIONS = [
    {"type": "short_text", "title": "Your name", "required": True},
    {"type": "single_choice", "title": "State", "options": [{"label": "Lagos"}, {"label": "Rivers"}], "other": True},
    {"type": "multi_choice", "title": "Devices", "options": [{"label": "Phone"}, {"label": "Laptop"}, {"label": "=cmd()"}], "max_select": 2},
    {"type": "linear_scale", "title": "How easy", "min": 1, "max": 5},
    {"type": "likert", "title": "Agree?", "rows": [{"label": "Fast"}, {"label": "Clear"}],
     "options": [{"label": "No"}, {"label": "Yes"}]},
    {"type": "number", "title": "Age", "min": 0, "max": 120, "integer": True},
    {"type": "statement", "title": "Thanks for helping"},
]


def _built(c, title="Survey"):
    q = c.post("/api/questionnaires/", json={"title": title}).get_json()["questionnaire"]
    r = c.put(f"/api/questionnaires/{q['id']}", json={"title": title, "questions": QUESTIONS, "settings": {}})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["questionnaire"]


def test_definition_is_cleaned_and_codes_stay_stable():
    d = model.clean_definition({"title": "x" * 999, "questions": [{"type": "dropdown", "title": "Pick", "evil": 1,
                                "options": [{"label": "A"}, {"label": " "}, {"label": "B"}]}]})
    q = d["questions"][0]
    assert len(d["title"]) == 200 and "evil" not in q and [o["label"] for o in q["options"]] == ["A", "B"]
    assert [o["code"] for o in q["options"]] == [1, 2] and q["var"] == "Q1"
    # removing A and adding C keeps B's code and gives C a new one
    again = model.clean_definition({"questions": [{**q, "options": [q["options"][1], {"label": "C"}]}]})["questions"][0]
    assert [(o["label"], o["code"]) for o in again["options"]] == [("B", 2), ("C", 1)]
    with pytest.raises(model.DefinitionError):
        model.clean_definition({"questions": [{"type": "script"}]})


def test_publish_needs_a_real_question(env):
    app, _ = env
    c = _user(app, "ada")
    q = c.post("/api/questionnaires/", json={}).get_json()["questionnaire"]
    r = c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    assert r.status_code == 400 and r.get_json()["problems"]
    assert c.get(f"/api/f/{q['public_id']}").status_code == 409          # drafts aren't open to respondents


def test_full_respondent_flow_and_exports(env):
    app, store = env
    owner = _user(app, "ada")
    q = _built(owner)
    ids = [x["id"] for x in q["questions"]]
    opts = q["questions"][2]["options"]
    assert owner.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"}).status_code == 200
    pub = app.test_client()
    form = pub.get(f"/api/f/{q['public_id']}").get_json()["form"]
    assert "var" not in form["questions"][0] and "code" not in form["questions"][1]["options"][0]
    assert pub.get(f"/f/{q['public_id']}").status_code == 200
    # missing required + bad value
    r = pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": {ids[3]: 9}})
    assert r.status_code == 400 and set(r.get_json()["errors"]) == {ids[0], ids[3]}
    lik = q["questions"][4]
    answers = {ids[0]: "=HYPERLINK(1)", ids[1]: {"other": "Abuja"}, ids[2]: {"selected": [opts[2]["id"], opts[0]["id"]]},
               ids[3]: 4, ids[4]: {lik["rows"][0]["id"]: lik["options"][1]["id"]}, ids[5]: "34"}
    r = pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": answers, "started_at": time.time() * 1000 - 30000})
    assert r.status_code == 201, r.get_json()
    listing = owner.get(f"/api/questionnaires/{q['id']}/responses").get_json()
    assert listing["total"] == 1 and listing["responses"][0]["answers"][ids[5]] == 34
    assert listing["responses"][0]["labels"][ids[1]] == "Other: Abuja"
    csv = owner.get(f"/api/questionnaires/{q['id']}/export.csv").data.decode("utf-8-sig")
    header, row = csv.splitlines()[:2]
    assert "Agree?: Fast" in header and "'=HYPERLINK(1)" in row and "'=cmd(); Phone" in row
    assert "Q6" in owner.get(f"/api/questionnaires/{q['id']}/export.csv?headers=vars").data.decode("utf-8-sig").splitlines()[0]
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(owner.get(f"/api/questionnaires/{q['id']}/export.xlsx").data))
    assert wb.sheetnames == ["Responses", "Questions"] and wb["Responses"].max_row == 2
    summ = owner.get(f"/api/questionnaires/{q['id']}/summary").get_json()["summary"]
    state = next(s for s in summ if s["title"] == "State")
    assert {"label": "Other", "count": 1} in state["counts"]
    assert owner.get(f"/api/questionnaires/{q['id']}/qr.svg").data.startswith(b"<svg")


def test_other_people_cannot_see_or_change_it(env):
    app, _ = env
    q = _built(_user(app, "ada"))
    eve = _user(app, "eve")
    for call in (eve.get(f"/api/questionnaires/{q['id']}"), eve.get(f"/api/questionnaires/{q['id']}/responses"),
                 eve.get(f"/api/questionnaires/{q['id']}/export.csv"), eve.delete(f"/api/questionnaires/{q['id']}"),
                 eve.put(f"/api/questionnaires/{q['id']}", json={"questions": []})):
        assert call.status_code == 404
    assert app.test_client().get("/api/questionnaires/").status_code == 401


def test_free_limits_live_forms_and_monthly_responses(env):
    app, store = env
    c = _user(app, "ada")
    q = _built(c)
    q2 = _built(c, "Second")
    assert c.post("/api/questionnaires/", json={}).status_code == 201          # drafts are not limited
    assert c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"}).status_code == 200
    r = c.post(f"/api/questionnaires/{q2['id']}/status", json={"status": "live"})   # only 1 live at once here
    assert r.status_code == 402 and r.get_json()["upgrade_required"]
    pub = app.test_client()
    for _ in range(3):
        assert pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": {q["questions"][0]["id"]: "A"}}).status_code == 201
    r = pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": {q["questions"][0]["id"]: "A"}})
    assert r.status_code == 409 and r.get_json()["closed"]
    lim = c.get(f"/api/questionnaires/{q['id']}").get_json()["limits"]
    assert lim["responses_this_month"] == 3 and lim["responses_per_month"] == 3 and lim["resets_at"] > time.time()
    # closing the first frees a live slot; the monthly count is per account, not per form
    c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "closed"})
    assert c.post(f"/api/questionnaires/{q2['id']}/status", json={"status": "live"}).status_code == 200
    assert pub.post(f"/api/f/{q2['public_id']}/responses", json={"answers": {q2["questions"][0]["id"]: "A"}}).status_code == 409
    # next month the count starts again
    from questionnaires import service
    monkey_key = service.usage_key
    try:
        service.usage_key = lambda now=None: "qnr_responses_2999-01"
        assert pub.post(f"/api/f/{q2['public_id']}/responses", json={"answers": {q2["questions"][0]["id"]: "A"}}).status_code == 201
    finally:
        service.usage_key = monkey_key


def test_hide_branding_is_pro_only(env):
    app, store = env
    c = _user(app, "ada")
    q = _built(c)
    r = c.put(f"/api/questionnaires/{q['id']}", json={"title": "S", "questions": q["questions"], "settings": {"hide_branding": True}})
    assert r.get_json()["questionnaire"]["settings"]["hide_branding"] is False
    c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    assert b"Made with Omixa" in app.test_client().get(f"/f/{q['public_id']}").data
    store.upsert_user("ada", {"pilot_until": time.time() + 86400})
    r = c.put(f"/api/questionnaires/{q['id']}", json={"title": "S", "questions": q["questions"], "settings": {"hide_branding": True}})
    assert r.get_json()["questionnaire"]["settings"]["hide_branding"] is True
    assert b"Made with Omixa" not in app.test_client().get(f"/f/{q['public_id']}").data


def test_responses_go_to_omixa_data(env):
    app, _ = env
    c = _user(app, "ada")
    q = _built(c)
    assert c.post(f"/api/questionnaires/{q['id']}/to-data").status_code == 400      # nothing to clean yet
    c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    app.test_client().post(f"/api/f/{q['public_id']}/responses", json={"answers": {q["questions"][0]["id"]: "Ngozi"}})
    r = c.post(f"/api/questionnaires/{q['id']}/to-data")
    assert r.status_code == 201, r.get_json()
    j = r.get_json()
    assert j["rows"] == 1 and j["url"].startswith(f"/?job={j['job_id']}")
    rep = c.get(f"/api/report/{j['job_id']}")
    assert rep.status_code == 200, rep.get_json()
    assert app.test_client().post(f"/api/questionnaires/{q['id']}/to-data").status_code == 401


def test_close_one_per_device_honeypot_and_delete(env):
    app, store = env
    c = _user(app, "ada")
    q = _built(c)
    first = q["questions"][0]["id"]
    c.put(f"/api/questionnaires/{q['id']}", json={"title": "S", "questions": q["questions"], "settings": {"one_per_device": True}})
    c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    pub = app.test_client()
    assert pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": {first: "x"}, "website": "spam"}).status_code == 200
    assert store.get_form_link(q["public_id"])["response_count"] == 0      # bot submission dropped
    assert pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": {first: "x"}}).status_code == 201
    assert pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": {first: "x"}}).status_code == 409
    assert b"already answered" in pub.get(f"/f/{q['public_id']}").data
    assert c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "closed"}).status_code == 200
    assert app.test_client().post(f"/api/f/{q['public_id']}/responses", json={"answers": {first: "x"}}).status_code == 409
    # editing a published questionnaire bumps the version that new responses are tied to
    v = c.put(f"/api/questionnaires/{q['id']}", json={"title": "S", "questions": q["questions"][:2]}).get_json()["questionnaire"]["version"]
    assert v == 2
    assert c.post(f"/api/questionnaires/{q['id']}/responses/delete-all", json={"confirm": "nope"}).status_code == 400
    assert c.delete(f"/api/questionnaires/{q['id']}").status_code == 200
    assert store.get_form_link(q["public_id"]) is None and store.all_responses("ada", q["id"]) == []
    assert app.test_client().get(f"/f/{q['public_id']}").status_code == 404


def test_malformed_answers_are_refused_not_crashing(env, monkeypatch):
    monkeypatch.setattr(Config, "QNR_FREE_RESPONSES_PER_MONTH", 100000)
    app, _ = env
    c = _user(app, "ada")
    q = _built(c)
    c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    pub = app.test_client()
    for qi in (1, 2, 4, 5):                       # single choice, multi choice, likert, number
        for bad in ({"x": 1}, [{"a": 1}], ["a"], 5, None, "nope", {"selected": [{"x": 1}]}):
            r = pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": {q["questions"][qi]["id"]: bad, q["questions"][0]["id"]: "A"}})
            assert r.status_code in (201, 400), (qi, bad, r.status_code)


def test_answer_validation_edges():
    d = model.clean_definition({"questions": [
        {"type": "email", "title": "E"}, {"type": "ranking", "title": "R", "options": [{"label": "a"}, {"label": "b"}]},
        {"type": "date", "title": "D"}, {"type": "time", "title": "T"}, {"type": "multi_choice", "title": "M",
                                                                      "options": [{"label": "a"}, {"label": "b"}], "min_select": 2}]})
    qs = d["questions"]
    r_ids = [o["id"] for o in qs[1]["options"]]
    ans, err = model.clean_answers(qs, {qs[0]["id"]: "nope", qs[1]["id"]: r_ids[:1], qs[2]["id"]: "2026-02-30",
                                        qs[3]["id"]: "25:00", qs[4]["id"]: {"selected": [qs[4]["options"][0]["id"]]}})
    assert set(err) == {q["id"] for q in qs} and not ans
    ans, err = model.clean_answers(qs, {qs[0]["id"]: "a@b.co", qs[1]["id"]: r_ids[::-1], qs[2]["id"]: "2026-12-17", qs[3]["id"]: "09:30"})
    assert not err and ans[qs[1]["id"]] == r_ids[::-1]


def test_only_public_forms_can_be_embedded(env):
    app, _ = env
    c = _user(app, "ada")
    q = _built(c)
    c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    form = app.test_client().get(f"/f/{q['public_id']}")
    assert "frame-ancestors *" in form.headers["Content-Security-Policy"] and "X-Frame-Options" not in form.headers
    assert "noindex" in form.headers["X-Robots-Tag"]
    editor = c.get(f"/questionnaires/{q['id']}")
    assert editor.headers["X-Frame-Options"] == "DENY" and "frame-ancestors 'none'" in editor.headers["Content-Security-Policy"]


def test_qr_codes_decode():
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    from utils.qr import encode
    for text in ("https://getomixa.com/f/Ab3dE_fGh1jK", "https://getomixa.com/f/" + "z" * 120):
        m = encode(text)
        n = len(m)
        img = np.full(((n + 8) * 6, (n + 8) * 6), 255, np.uint8)
        for y, row in enumerate(m):
            for x, v in enumerate(row):
                if v:
                    img[(y + 4) * 6:(y + 5) * 6, (x + 4) * 6:(x + 5) * 6] = 0
        assert cv2.QRCodeDetector().detectAndDecode(img)[0] == text


LOGIC = [
    {"id": "q_student", "type": "yes_no", "title": "Are you a student?", "required": True},
    {"id": "q_school", "type": "short_text", "title": "Which school?", "required": True,
     "show_if": {"rules": [{"q": "q_student", "op": "is", "value": "yes"}]}},
    {"id": "q_page2", "type": "page_break", "title": "Work", "show_if": {"rules": [{"q": "q_student", "op": "is", "value": "no"}]}},
    {"id": "q_job", "type": "short_text", "title": "Your job", "required": True},
    {"id": "q_page3", "type": "page_break", "title": "Last bit"},
    {"id": "q_age", "type": "number", "title": "Age", "integer": True},
    {"id": "q_old", "type": "short_text", "title": "Retired?", "show_if": {"match": "any", "rules": [
        {"q": "q_age", "op": "gte", "value": 60}, {"q": "q_later", "op": "answered"}]}},
]


def test_logic_rules_are_cleaned_and_applied():
    d = model.clean_definition({"questions": LOGIC})
    qs = {q["id"]: q for q in d["questions"]}
    assert qs["q_old"]["show_if"]["rules"] == [{"q": "q_age", "op": "gte", "value": 60}]   # unknown/later question dropped
    assert "var" not in qs["q_page2"] and qs["q_job"]["var"] == "Q3"
    # a student never sees the work page, so the required job question is not required for them
    ans, err = model.clean_answers(d["questions"], {"q_student": "yes", "q_school": "UniPort", "q_job": "ignored"})
    assert not err and ans == {"q_student": "yes", "q_school": "UniPort"}
    ans, err = model.clean_answers(d["questions"], {"q_student": "no", "q_school": "x"})
    assert err == {"q_job": "This question needs an answer."} and "q_school" not in ans
    ans, _ = model.clean_answers(d["questions"], {"q_student": "no", "q_job": "Nurse", "q_age": 65, "q_old": "yes"})
    assert ans["q_old"] == "yes"
    ans, _ = model.clean_answers(d["questions"], {"q_student": "no", "q_job": "Nurse", "q_age": 30, "q_old": "yes"})
    assert "q_old" not in ans
    assert model.visible_ids(d["questions"], {"q_student": "yes"}) >= {"q_student", "q_school", "q_page3", "q_age"}


def test_spss_export_round_trip(env):
    from tests.sav_reader import read_sav
    app, _ = env
    owner = _user(app, "ada")
    q = _built(owner)
    ids = [x["id"] for x in q["questions"]]
    owner.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    pub = app.test_client()
    multi = q["questions"][2]["options"]
    for name, state, picked in (("Ada", {"other": "Abuja"}, [multi[1]["id"]]), ("Bayo", q["questions"][1]["options"][1]["id"], [])):
        body = {ids[0]: name, ids[1]: state, ids[3]: 4}
        if picked:
            body[ids[2]] = {"selected": picked}
        assert pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": body}).status_code == 201
    r = owner.get(f"/api/questionnaires/{q['id']}/export.sav")
    assert r.status_code == 200 and r.headers["Content-Disposition"].endswith('.sav"')
    sav = read_sav(r.data)
    names = [v["name"] for v in sav["variables"]]
    assert names[:4] == ["Response", "Submitted", "Duration", "Device"]
    assert {"Q1", "Q2", "Q2_other", "Q3_1", "Q3_2", "Q3_3", "Q4", "Q5_1", "Q5_2", "Q6"} <= set(names)
    byname = {v["name"]: v for v in sav["variables"]}
    assert byname["Q2"]["labels"][99.0] == "Other" and byname["Q2"]["labels"][2.0] == "Rivers"
    assert byname["Q2"]["label"] == "State" and byname["Q4"]["measure"] == 2
    rows = sorted(sav["rows"], key=lambda x: x["Q1"])
    assert rows[0]["Q1"] == "Ada" and rows[0]["Q2"] == 99 and rows[0]["Q2_other"] == "Abuja"
    assert rows[0]["Q3_2"] == 1 and rows[0]["Q3_1"] == 0 and rows[1]["Q3_1"] is None     # skipped question = missing
    assert rows[1]["Q2"] == 2 and rows[1]["Q4"] == 4


def test_summary_overview_and_filter(env):
    app, _ = env
    owner = _user(app, "ada")
    q = _built(owner)
    ids = [x["id"] for x in q["questions"]]
    lagos, rivers = [o["id"] for o in q["questions"][1]["options"]]
    owner.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    pub = app.test_client()
    for state, score in ((lagos, 5), (lagos, 3), (rivers, 1)):
        pub.post(f"/api/f/{q['public_id']}/responses", json={"answers": {ids[0]: "x", ids[1]: state, ids[3]: score},
                                                              "started_at": time.time() * 1000 - 40000},
                 headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile"})
    d = owner.get(f"/api/questionnaires/{q['id']}/summary?tz=-60").get_json()
    assert d["overview"]["total"] == 3 and d["overview"]["last_7_days"] == 3 and d["overview"]["devices"] == {"phone": 3}
    assert 35 <= d["overview"]["median_seconds"] <= 45 and len(d["overview"]["per_day"]) == 30
    assert d["overview"]["per_day"][-1]["count"] == 3
    f = owner.get(f"/api/questionnaires/{q['id']}/summary?filter_q={ids[1]}&filter_v={lagos}").get_json()
    assert f["matched"] == 2 and f["filter"] == "State: Lagos"
    scale = next(s for s in f["summary"] if s["id"] == ids[3])
    assert scale["average"] == 4.0
