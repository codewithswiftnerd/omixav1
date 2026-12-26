"""Whole journeys through the real routes, one part of Omixa to the next, plus the ways they can go wrong."""
import io
import threading
import time

import pytest

from accounts import institutions as inst
from config import Config
from connectors import google, sync
from research import advise, datasets, intake, projects, spec
from research.projects import ProjectError
from tests.test_institutions import _uniport
from tests.test_research import SURVEY, _c, _project, env  # noqa: F401

MESSY = ("Name,Gender,Score,Passed\n" + "\n".join(f"Person {i},{['Male', 'male ', 'Female', 'FEMALE'][i % 4]},{40 + (i * 7) % 50},{'Yes' if i % 3 else 'No'}" for i in range(40))
         + "\nPerson 1,male ,47,Yes\n").encode()


def _pro(store, uid):
    store.upsert_user(uid, {"pilot_until": time.time() + 86400})


def _file(c, url, data, name="x.csv"):
    return c.post(url, data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data")


def _ws(c, pid):
    return c.get(f"/api/research/{pid}/workspace").get_json()["workspace"]


def _data(c, pid):
    return c.get(f"/api/research/{pid}").get_json()["project"]["datasets"]


def _form(c, title="Sleep and grades"):
    qid = c.post("/api/questionnaires/", json={}).get_json()["questionnaire"]["id"]
    q = c.put(f"/api/questionnaires/{qid}", json={"title": title, "questions": [
        {"type": "single_choice", "title": "Gender", "options": [{"label": "Male"}, {"label": "Female"}]}, {"type": "number", "title": "Hours of sleep"}]}).get_json()["questionnaire"]
    link = c.post(f"/api/questionnaires/{qid}/status", json={"status": "live"}).get_json()
    return qid, q["questions"], link


def _answer(app, store, uid, qid, qs, gender, hours):
    pub = store.get_doc("questionnaires", uid, qid)["public_id"]
    opt = next(o["id"] for o in qs[0]["options"] if o["label"] == gender)
    r = app.test_client().post(f"/api/f/{pub}/responses", json={"answers": {qs[0]["id"]: opt, qs[1]["id"]: hours}, "elapsed": 30})
    assert r.status_code in (200, 201), r.get_json()


# ---------------------------------------------------------------- 1. cleaning a file, end to end

def test_upload_assess_clean_review_export_and_find_it_again(env):
    app, store, _ = env
    c = _c(app, "ada")
    _pro(store, "ada")
    job = _file(c, "/api/upload/", MESSY, "class.csv").get_json()["job_id"]
    r = c.post(f"/api/process/{job}", json={}).get_json()
    assert r["status"] == "completed" and r["summary"]["cleaning_summary"]["quality_comparison"]["plain"]["fixed"]
    out = c.get(f"/api/download/{job}")
    assert out.status_code == 200 and out.data != MESSY
    assert any(s["dataset_name"] == "class.csv" for s in c.get("/api/sessions/").get_json()["sessions"])
    assert _c(app, "mallory").get(f"/api/download/{job}").status_code == 404


# ---------------------------------------------------------------- 2. questionnaire to project, and the responses that come later

def test_questionnaire_responses_reach_a_project_and_keep_up(env):
    app, store, _ = env
    c = _c(app, "ada")
    qid, qs, _l = _form(c)
    for i in range(6):
        _answer(app, store, "ada", qid, qs, ["Male", "Female"][i % 2], 5 + i % 3)
    pid = c.post("/api/research/", json={"title": "Sleep and grades"}).get_json()["project"]["id"]
    d = c.post(f"/api/research/{pid}/datasets", json={"questionnaire": qid}).get_json()["dataset"]
    assert d["rows"] == 6 and d["live"]["id"] == qid and d["origin"] == "collected"
    U = f"/api/research/{pid}/datasets/{d['id']}"
    assert c.get(f"{U}/waiting").get_json()["changes"] is None and not [a for a in _ws(c, pid)["attention"] if a["kind"] == "responses"]
    # the same form is recognised, so it isn't added twice by mistake
    assert c.get(f"/api/research/?for=1&questionnaire={qid}").get_json()["projects"][0]["has"]["id"] == d["id"]
    first = c.get(f"{U}/versions/1/download").data
    _answer(app, store, "ada", qid, qs, "Female", 9)
    _answer(app, store, "ada", qid, qs, "Female", 9)              # identical answers from another person still count
    gone = store.all_responses("ada", qid)[0]["id"]
    c.delete(f"/api/questionnaires/{qid}/responses/{gone}")
    assert any("new response" in a["text"] for a in _ws(c, pid)["attention"])
    w = c.get(f"{U}/waiting").get_json()["changes"]
    assert (w["new"], w["gone"], w["changed"], w["total"]) == (2, 1, 0, 7)
    assert _data(c, pid)[0]["version"] == 1                          # looking changes nothing
    r = c.post(f"{U}/versions", json={"refresh": True}).get_json()["dataset"]
    assert r["version"] == 2 and r["rows"] == 7 and r["versions"][0]["what"][:2] == ["2 new responses", "1 response no longer in the form. Earlier versions still have it"]
    assert c.get(f"{U}/versions/1/download").data == first           # the deleted response is still in version 1
    assert c.post(f"{U}/versions", json={"refresh": True}).status_code == 409


def test_edited_answers_and_new_questions_are_told_apart(env):
    app, store, _ = env
    c = _c(app, "ada")
    qid, qs, _l = _form(c)
    for i in range(4):
        _answer(app, store, "ada", qid, qs, "Male", i + 4)
    pid = c.post("/api/research/", json={"title": "Sleep and grades"}).get_json()["project"]["id"]
    did = c.post(f"/api/research/{pid}/datasets", json={"questionnaire": qid}).get_json()["dataset"]["id"]
    rec = store._resp_bucket("ada", qid)
    next(iter(rec.values()))["answers"][qs[1]["id"]] = 12
    assert c.get(f"/api/research/{pid}/datasets/{did}/waiting").get_json()["changes"]["changed"] == 1
    doc = store.get_doc("questionnaires", "ada", qid)
    store.save_doc("questionnaires", "ada", qid, {**doc, "questions": doc["questions"] + [{**doc["questions"][1], "id": "zzz", "var": "Q3", "title": "Age"}]})
    w = c.get(f"/api/research/{pid}/datasets/{did}/waiting").get_json()["changes"]
    assert w["columns_added"] == ["Age"] and w["changed"] == 0 and w["new"] == 0


def test_data_brought_in_before_numbers_were_kept_still_compares(env):
    app, store, _ = env
    c = _c(app, "ada")
    qid, qs, _l = _form(c)
    for i in range(4):
        _answer(app, store, "ada", qid, qs, "Male", i + 4)
    pid = c.post("/api/research/", json={"title": "Sleep and grades"}).get_json()["project"]["id"]
    did = c.post(f"/api/research/{pid}/datasets", json={"questionnaire": qid}).get_json()["dataset"]["id"]
    p = store.rec_get("research_projects", pid)
    p["datasets"][0]["versions"][0].pop("keys")
    store.rec_put("research_projects", pid, {"datasets": p["datasets"]}, merge=True)
    _answer(app, store, "ada", qid, qs, "Female", 7)
    w = c.get(f"/api/research/{pid}/datasets/{did}/waiting").get_json()["changes"]
    assert (w["new"], w["gone"]) == (1, 0)


def test_cleaning_choices_are_repeated_on_new_responses(env):
    app, store, _ = env
    c = _c(app, "ada")
    qid, qs, _l = _form(c)
    for i in range(8):
        _answer(app, store, "ada", qid, qs, ["Male", "Female"][i % 2], 5 + i % 3)
    pid = c.post("/api/research/", json={"title": "Sleep and grades"}).get_json()["project"]["id"]
    did = c.post(f"/api/research/{pid}/datasets", json={"questionnaire": qid}).get_json()["dataset"]["id"]
    U = f"/api/research/{pid}/datasets/{did}"
    assert c.post(f"{U}/clean-again").status_code == 400             # nothing to repeat yet
    job = c.post(f"{U}/clean").get_json()["job_id"]
    assert c.post(f"/api/process/{job}", json={"rules": ["formatting"], "leave_as_is": ["Gender"]}).get_json()["status"] == "completed"
    d = c.post(f"/api/research/{pid}/datasets", json={"job": job}).get_json()["dataset"]
    assert d["version"] == 2 and "settings" not in d["versions"][0]["cleaning"] and not d["clean_again"]
    _answer(app, store, "ada", qid, qs, "Male", 8)
    d = c.post(f"{U}/versions", json={"refresh": True}).get_json()["dataset"]
    assert d["version"] == 3 and d["rows"] == 9 and d["clean_again"]
    d = c.post(f"{U}/clean-again").get_json()["dataset"]
    assert d["version"] == 4 and d["rows"] == 9 and d["versions"][0]["kind"] == "cleaned" and not d["clean_again"]
    kept = store.rec_get("research_projects", pid)["datasets"][0]["versions"][-1]["cleaning"]["settings"]
    assert '"rules": ["formatting"]' in kept and "Gender" in kept
    assert c.post(f"{U}/clean-again").status_code == 400
    assert [v["n"] for v in d["versions"]] == [4, 3, 2, 1]


@pytest.fixture
def forms(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(Config, "DEMO_CONNECTORS", True)
    monkeypatch.setattr(Config, "GOOGLE_CLIENT_ID", "")
    google._DEMO.clear()
    _pro(env[1], "ada")
    c = _c(env[0], "ada")
    sid = c.get("/api/connect/google/picker").get_json()["files"][0]["id"]
    return env, c, c.post("/api/connect/google/sheets", json={"spreadsheet_id": sid}).get_json()["connection"], sid


def test_google_forms_and_kobo_reach_research(forms):
    (app, store, _), c, conn, sid = forms
    pid = c.post("/api/research/", json={"title": "Student survey"}).get_json()["project"]["id"]
    d = c.post(f"/api/research/{pid}/datasets", json={"connection": conn["id"]}).get_json()["dataset"]
    raw = google.DemoGoogle().read(sid, "Form responses 1")
    assert d["rows"] == 40 and d["live"]["provider"] == "google" and d["origin"] == "collected"
    assert c.get(f"/api/research/{pid}/datasets/{d['id']}/download").data.decode().splitlines()[1].startswith(raw[1][0][:6])      # as sent, not the cleaned copy
    c.post(f"/api/connect/demo/{conn['id']}/responses", json={"n": 5})
    w = c.get(f"/api/research/{pid}/datasets/{d['id']}/waiting").get_json()
    assert w["changes"]["new"] == 5 and w["changes"]["gone"] == 0 and w["google"]
    c.post(f"/api/connect/{conn['id']}/sync")
    assert any("5 new responses" in a["text"] for a in _ws(c, pid)["attention"])
    assert c.post(f"/api/research/{pid}/datasets/{d['id']}/versions", json={"refresh": True}).get_json()["dataset"]["rows"] == 45
    assert google.DemoGoogle().read(sid, "Form responses 1") == raw + google.DemoGoogle().read(sid, "Form responses 1")[41:]    # the form itself is never touched
    c.post("/api/connect/kobo", json={"demo": True})
    k = c.post("/api/connect/kobo/forms", json={"form_id": "demo-ngo-household"}).get_json()["connection"]
    d = c.post(f"/api/research/{pid}/datasets", json={"connection": k["id"]}).get_json()["dataset"]
    assert d["rows"] == 30 and c.get(f"/api/research/{pid}/datasets/{d['id']}/waiting").get_json()["changes"] is None
    # someone else's form, a form that was disconnected, and a plan that ran out
    m = _c(app, "mallory")
    _pro(store, "mallory")
    mp = m.post("/api/research/", json={"title": "Not mine"}).get_json()["project"]["id"]
    assert m.post(f"/api/research/{mp}/datasets", json={"connection": conn["id"]}).status_code == 404
    store.upsert_user("ada", {"pilot_until": 0})
    assert c.get(f"/api/research/{pid}/datasets/{d['id']}/waiting").status_code == 402
    assert c.get(f"/api/research/{pid}/datasets/{d['id']}/download").status_code == 200          # what's already here stays theirs


def test_two_syncs_at_once_run_once(forms, monkeypatch):
    (_, store, _), c, conn, _s = forms
    started, let_go, ran = threading.Event(), threading.Event(), []
    real = sync.clean_frame

    def slow(*a, **k):
        ran.append(1)
        started.set()
        let_go.wait(5)
        return real(*a, **k)
    monkeypatch.setattr(sync, "clean_frame", slow)
    doc = store.get_doc(sync.KIND, "ada", conn["id"])
    t = threading.Thread(target=sync.sync_one, args=("ada", doc, True))
    t.start()
    started.wait(5)
    assert sync.sync_one("ada", doc, True)["busy"] and len(ran) == 1
    let_go.set()
    t.join()
    assert "busy" not in sync.sync_one("ada", doc, True) and len(ran) == 2


# ---------------------------------------------------------------- 3. study to analysis

STUDY = {"objectives": ["To compare score by gender", "To describe hours of study", "To measure blood pressure"], "population": "Students", "design": "survey", "source": "primary", "ethics": "not_needed", "sample_size": 60,
         "iv": [{"name": "Gender", "kind": "groups"}, {"name": "Study time", "kind": "numbers"}], "dv": [{"name": "Score", "kind": "numbers"}, {"name": "Blood pressure", "kind": "numbers"}]}


def test_study_design_to_matched_columns_to_result(env):
    app, store, _ = env
    c = _c(app, "ada")
    _pro(store, "ada")
    r = c.post("/api/research/", json={"title": "Study habits", "spec": STUDY})
    pid = r.get_json()["project"]["id"]
    assert _ws(c, pid)["version"] == 1 and len(_ws(c, pid)["spec"]["objectives"]) == 3
    did = _file(c, f"/api/research/{pid}/datasets", SURVEY, "survey.csv").get_json()["dataset"]["id"]
    U = f"/api/research/{pid}/datasets/{did}"
    m = c.get(f"{U}/match").get_json()
    by = {v["name"]: v for v in m["variables"]}
    assert by["Gender"]["state"] == "suggested" and by["Gender"]["column"] == "gender" and by["Study time"]["state"] == "none" and m["to_confirm"] == 4
    assert [o["state"] for o in m["objectives"]] == ["check", "unlinked", "missing"]
    assert any(a["kind"] == "variables" for a in _ws(c, pid)["attention"])
    # one column can't be two variables, and only real columns count
    assert c.post(f"{U}/match", json={"variables": [{"var": "Gender", "column": "gender"}, {"var": "Score", "column": "gender"}]}).status_code == 400
    assert c.post(f"{U}/match", json={"variables": [{"var": "Gender", "column": "nope"}]}).status_code == 409
    assert c.post(f"{U}/match", json={"variables": [{"var": "Shoe size", "column": "gender"}]}).status_code == 409
    m = c.post(f"{U}/match", json={"variables": [{"var": "Gender", "column": "gender"}, {"var": "Study time", "column": "hours"}, {"var": "Score", "column": "score"}, {"var": "Blood pressure", "column": ""}]}).get_json()
    assert m["to_confirm"] == 0 and [o["state"] for o in m["objectives"]] == ["ready", "unlinked", "missing"]
    m = c.post(f"{U}/match", json={"aims": [{"objective": STUDY["objectives"][1], "vars": ["Study time"]}]}).get_json()
    assert m["objectives"][1]["state"] == "ready" and m["objectives"][1]["confirmed"]
    assert not any(a["kind"] == "variables" for a in _ws(c, pid)["attention"])
    said = " ".join(x["text"] for x in c.get(f"{U}/check").get_json()["check"]["study"])
    assert "“Study time” (column “hours”)" in said and "You said “Blood pressure” isn’t in this data." in said
    s = c.post(f"{U}/suggest", json={"purpose": "relate", "main": "score", "others": ["gender"]}).get_json()
    assert s["ready"] and s["tool"] == "compare_groups" and s["args"] == {"value": "score", "group": "gender"} and any("not that one causes" in x for x in s["care"])
    run = c.post(f"{U}/analyse", json={"tool": s["tool"], "args": s["args"]}).get_json()["run"]
    assert run["version"] == 1 and run["args"] == s["args"] and run["engine"]["scipy"]
    c.post(f"/api/research/{pid}/runs/{run['id']}", json={"objective": STUDY["objectives"][0]})
    st = {x["key"]: x["state"] for x in _ws(c, pid)["stages"]}
    assert st["setup"] == "now" and _ws(c, pid)["next"]["key"] == "approve"


def test_suggestions_come_from_the_data_not_the_names(env):
    app, _, _ = env
    c = _c(app, "ada")
    pid, _did = _project(c)
    rows = "score,gender,agree,likes,before,after,note,g5\n" + "\n".join(
        f"{['Low', 'High'][i % 2]},{50 + i % 23 + i / 10:.1f},{['Agree', 'Disagree', 'Neutral'][i % 3]},{1 + i % 5},{40 + i % 17},{42 + i % 19},said thing number {i} today,{'ABCDE'[i % 5]}" for i in range(60))
    did = _file(c, f"/api/research/{pid}/datasets", rows.encode()).get_json()["dataset"]["id"]

    def ask(**b):
        return c.post(f"/api/research/{pid}/datasets/{did}/suggest", json=b).get_json()
    a = ask(purpose="relate", main="score", others=["gender"])             # “score” holds groups here and “gender” holds numbers
    assert a["tool"] == "compare_groups" and a["args"] == {"value": "gender", "group": "score"} and a["name"] == "t-test"
    assert ask(purpose="relate", main="score", others=["agree"])["tool"] == "crosstab"
    assert ask(purpose="relate", main="before", others=["after"])["tool"] == "correlation"
    assert ask(purpose="change", main="before", others=["after"])["tool"] == "paired"
    x = ask(purpose="explain", main="score", others=["before", "agree"])
    assert x["tool"] == "logistic"
    assert ask(purpose="explain", main="gender", others=["before", "agree"])["tool"] == "linear"
    assert ask(purpose="describe", main="agree")["tool"] == "frequencies"
    for b in ({"purpose": "relate", "main": "note", "others": ["score"]}, {"purpose": "explain", "main": "g5", "others": ["before"]}, {"purpose": "relate", "main": "score"}, {"purpose": "change", "main": "score", "others": ["agree"]}, {}):
        x = ask(**b)
        assert not x["ready"] and x["need"]
    assert c.post(f"/api/research/{pid}/datasets/{did}/suggest", json={"main": "zzz"}).status_code == 400
    assert set(advise.ASSUMES) == set(advise.analysis.TOOLS)


# ---------------------------------------------------------------- 4. results to a document

def test_results_to_reviewed_document(env):
    from docx import Document
    app, store, _ = env
    c = _c(app, "ada")
    pid, did = _project(c)
    U = f"/api/research/{pid}"
    c.post(f"{U}/details", json={"spec": STUDY, "version": 0})
    c.post(f"{U}/datasets/{did}/analyse", json={"tool": "crosstab", "args": {"row": "gender", "col": "satisfied"}})
    assert c.get(f"{U}/writeup-preview?kind=results").status_code == 402                 # same rule as the download
    _pro(store, "ada")
    r = c.get(f"{U}/writeup-preview?kind=full").get_json()
    parts = {p["id"]: p for p in r["parts"]}
    res = next(b for p in r["parts"] for b in p["blocks"] if b["type"] == "result" and b.get("data"))
    assert res["from"] == "analyse" and res["data"] == "survey, version 1" and "χ²" in res["text"]
    assert parts["Methodology/Study design"]["blocks"][0]["from"] == "details" and any(b["type"] == "gap" for b in parts["Discussion"]["blocks"])
    assert "Conclusion and Recommendations/Conclusion" in parts

    def words(q=""):
        d = Document(io.BytesIO(c.get(f"{U}/writeup.docx?kind=full{q}").data))
        return "\n".join(p.text for p in d.paragraphs)
    full, less = words(), words("&leave=Introduction/Background&leave=Discussion&leave=Discussion/Limitations&leave=zzz")
    assert "Background" in full and "Background" not in less and "Chapter 5: Discussion" in full and "Chapter 5: Discussion" not in less and "Chapter 4: Results" in less
    assert "Statement of the problem" in less


# ---------------------------------------------------------------- 5. a dataset that changes under an analysis

def test_new_version_keeps_the_old_results_and_says_so(env):
    app, _, _ = env
    c = _c(app, "ada")
    pid, did = _project(c)
    U = f"/api/research/{pid}"
    args = {"tool": "crosstab", "args": {"row": "gender", "col": "satisfied"}}
    one = c.post(f"{U}/datasets/{did}/analyse", json=args).get_json()["run"]
    d = _file(c, f"{U}/datasets/{did}/versions", SURVEY.replace(b"Male,200,5,50,No", b"Male,200,5,50,Yes", 1)).get_json()["dataset"]
    assert d["versions"][0]["what"] == ["1 cell different in satisfied"]
    kept = c.get(f"{U}/runs").get_json()["runs"]
    assert len(kept) == 1 and kept[0]["result"] == one["result"] and kept[0]["state"] == "old"
    a = [x for x in _ws(c, pid)["attention"] if x["kind"] == "results"]
    assert a and a[0]["dataset"] == did
    two = c.post(f"{U}/datasets/{did}/analyse", json=args).get_json()["run"]
    assert two["id"] != one["id"] and len(c.get(f"{U}/runs").get_json()["runs"]) == 2 and not [x for x in _ws(c, pid)["attention"] if x["kind"] == "results"]


def test_changes_at_the_same_moment_dont_erase_each_other(env):
    app, store, _ = env
    c = _c(app, "ada")
    pid, did = _project(c)
    user = store.get_user("ada")
    p = projects.owned("ada", pid)                                       # both read the project before either writes
    d = datasets._find(p, did)
    projects._add_dataset(p, "a", {"kind": "upload"}, b"x,y\n1,2\n", "csv")
    projects._add_dataset(p, "b", {"kind": "upload"}, b"x,y\n1,3\n", "csv")
    datasets.add_version(user, p, d, {"kind": "upload"}, SURVEY + b"\nMale,200,5,51,No", "csv")
    with pytest.raises(ProjectError) as e:
        datasets.add_version(user, p, d, {"kind": "upload"}, SURVEY + b"\nMale,200,5,52,No", "csv")
    assert e.value.status == 409
    now = _data(c, pid)
    assert sorted(x["name"] for x in now) == ["a", "b", "survey"] and next(x for x in now if x["id"] == did)["version"] == 2


def test_a_lock_is_released_and_expires(env, monkeypatch):
    with intake.lock("x", "busy"):
        with pytest.raises(ProjectError):
            with intake.lock("x", "busy"):
                pass
    with pytest.raises(ValueError):
        with intake.lock("x", "busy"):
            raise ValueError
    monkeypatch.setattr(intake, "HOLD", -1)
    with intake.lock("x", "busy"):
        with intake.lock("x", "busy"):                                   # a crashed holder doesn't block people for ever
            pass


# ---------------------------------------------------------------- 6. institutions, and who can see what

def test_institution_people_see_only_what_is_shared(env):
    app, store, _ = env
    u, boss = _uniport(app, store, seats=5)
    iid = u["id"]
    fac = boss.post(f"/api/institution/{iid}/units", json={"kind": "faculty", "name": "Science"}).get_json()["unit"]
    dep = boss.post(f"/api/institution/{iid}/units", json={"kind": "department", "name": "Biochemistry", "parent": fac["id"]}).get_json()["unit"]
    lec, stu = _c(app, "okafor"), _c(app, "ada")
    code = boss.post(f"/api/institution/{iid}/invites", json={"role": "lecturer", "unit": dep["id"]}).get_json()["invite"]["code"]
    assert lec.post(f"/api/institution/join/{code}").status_code in (200, 201)
    code = lec.post(f"/api/institution/{iid}/invites", json={"role": "student", "unit": dep["id"]}).get_json()["invite"]["code"]
    assert stu.post(f"/api/institution/join/{code}").status_code in (200, 201)
    pid, did = _project(stu)
    U = f"/api/research/{pid}"
    stu.post(f"{U}/details", json={"spec": STUDY, "version": 0})
    every = [U, f"{U}/workspace", f"{U}/runs", f"{U}/datasets/{did}/rows", f"{U}/datasets/{did}/match", f"{U}/datasets/{did}/waiting", f"{U}/datasets/{did}/download", f"{U}/writeup-preview", f"{U}/writeup"]
    for who in (lec, boss):                                                 # a seat or an admin role opens nothing by itself
        assert {who.get(x).status_code for x in every} == {404}
    assert stu.post(f"{U}/share", json={"email": "okafor@example.com"}).status_code == 200
    assert lec.get(U).get_json()["project"]["role"] == "supervisor" and lec.get(f"{U}/datasets/{did}/match").status_code == 200
    assert lec.get(f"{U}/workspace").get_json()["workspace"]["attention"] == []
    assert lec.get(f"{U}/datasets/{did}/rows").status_code == 403 and lec.get(f"{U}/datasets/{did}/download").status_code == 403 and lec.get(f"{U}/datasets/{did}/waiting").status_code == 403
    assert lec.post(f"{U}/datasets/{did}/match", json={"variables": []}).status_code == 403 and lec.post(f"{U}/datasets/{did}/clean-again").status_code == 403
    assert boss.get(U).status_code == 404
    lec.post(f"{U}/comments", json={"text": "Good start"})
    assert any("left a comment" in a["text"] for a in _ws(stu, pid)["attention"])
    stu.post(f"{U}/unshare", json={"uid": "okafor"})
    assert lec.get(U).status_code == 404


# ---------------------------------------------------------------- the home page and setup

def test_home_says_whats_next_and_setup_can_stay_unfinished(env):
    app, store, _ = env
    c = _c(app, "ada")
    pid = c.post("/api/research/", json={"title": "Half an idea", "spec": {}}).get_json()["project"]["id"]
    assert _ws(c, pid)["version"] == 0
    h = next(p for p in c.get("/api/research/").get_json()["mine"] if p["id"] == pid)
    assert h["glance"]["next"]["tab"] == "details" and h["glance"]["stages"][0] == {"title": "Study setup", "state": "now"} and h["glance"]["last"]["text"] == "Project started: Half an idea"
    n = len(c.get("/api/research/").get_json()["mine"])
    assert c.post("/api/research/", json={"title": "Bad numbers", "spec": {"sample_size": "lots"}}).status_code == 400
    assert len(c.get("/api/research/").get_json()["mine"]) == n                # a mistake doesn't leave half a project behind
    before = spec.record(pid)["updated_at"]
    c.get(f"/api/research/{pid}/workspace")
    assert spec.record(pid)["updated_at"] == before


def test_lessons_can_link_to_the_real_tools():
    from academy import courses
    raw = {"type": "reading", "title": "Cleaning", "body": "Read this first, then try it.", "practice": "clean"}
    les = courses._clean_lesson(raw)
    assert les["practice"] == "clean" and courses._clean_lesson({**raw, "practice": "https://evil.example"})["practice"] == ""
    out = courses.public_outline({"id": "c", "title": "t", "sections": [{"id": "s", "title": "S", "lessons": [les]}]}, {"*"})
    assert out["sections"][0]["lessons"][0]["practice"]["href"] == "/?sample=survey#tool"
    old = {k: v for k, v in les.items() if k != "practice"}
    assert "practice" not in courses.public_outline({"id": "c", "title": "t", "sections": [{"id": "s", "title": "S", "lessons": [old]}]}, {"*"})["sections"][0]["lessons"][0]


def test_research_takes_files_up_to_the_size_it_says(env, monkeypatch):
    app, _, _ = env
    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 6 * 1024 * 1024)           # the server's default
    c = _c(app, "ada")
    pid = c.post("/api/research/", json={"title": "Big file"}).get_json()["project"]["id"]
    big = b"a,b\n" + b"1234567890123456789012345678901234567890,89\n" * 180000
    assert 7 * 1024 * 1024 < len(big) and _file(c, f"/api/research/{pid}/datasets", big).status_code == 201
    assert _file(c, f"/api/research/{pid}/datasets", b"a,b\n" + b"1," * (13 * 1024 * 1024)).status_code == 413
    assert _file(c, "/api/upload/", big).status_code == 413                           # the cleaner's own limit is unchanged
