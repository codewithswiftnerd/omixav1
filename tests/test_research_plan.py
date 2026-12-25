"""Study details, the plan, history, and removing research data when an account is deleted."""
import io

import pytest

from accounts import admin_users, staff
from research import files, spec, topic
from tests.test_research import _c, _project, env  # noqa: F401  (env is a fixture)

FULL = {"objectives": ["Find out how sleep relates to CGPA"], "questions": ["Is sleep related to CGPA?"],
        "hypotheses": ["No relationship between sleep and CGPA"], "population": "Undergraduates", "location": "Uniport",
        "design": "survey", "source": "primary", "ethics": "not_needed", "sample_size": "50", "population_size": "1,200",
        "iv": [{"name": "Sleep hours", "kind": "numbers"}], "dv": [{"name": "CGPA", "kind": "numbers"}]}


def _ws(c, pid):
    return c.get(f"/api/research/{pid}/workspace").get_json()["workspace"]


def _step(w, key):
    return next(s for s in w["steps"] if s["key"] == key)


@pytest.mark.parametrize("title,iv,dv,who,where", [
    ("Effect of sleep duration on academic performance among undergraduates in University of Port Harcourt",
     ["sleep duration"], ["academic performance"], "undergraduates", "University of Port Harcourt"),
    ("Relationship between social media use and study habits of students", ["social media use"], ["study habits"], "students", ""),
    ("Knowledge and practice of hand hygiene among nurses in Lagos", [], ["Knowledge and practice of hand hygiene"], "nurses", "Lagos"),
    ("Impact of inflation, unemployment and exchange rate on economic growth in Nigeria",
     ["inflation", "unemployment", "exchange rate"], ["economic growth"], "", "Nigeria"),
    ("Assessment of the role of microfinance in the growth of SMEs in Kano State", ["microfinance"], ["growth"], "SMEs", "Kano State"),
    ("My project", [], [], "", ""),
])
def test_titles_are_read_and_silence_stays_silent(title, iv, dv, who, where):
    r = topic.read(title)
    assert (r["iv"], r["dv"], r["population"], r["location"]) == (iv, dv, who, where)


def test_lab_and_review_titles():
    r = topic.read("Antibacterial activity of Vernonia amygdalina leaf extract against Escherichia coli")
    assert r["design"] == "experiment" and r["iv"] == ["Vernonia amygdalina leaf extract"] and r["dv"] == ["Antibacterial activity"]
    assert topic.read("Malaria vaccines in Africa: a systematic review")["design"] == "review"
    assert topic.read("") == topic.read(None)


def test_checks_and_tests_follow_the_details():
    s = spec.clean({**FULL, "sample_size": 2000, "dv": [{"name": "sleep hours", "kind": "groups"}], "objectives": ["Effect of sleep", "B"]})
    text = " ".join(spec.checks(s))
    assert "both independent and dependent" in text and "bigger than the population" in text and "one to one" in text and "not that one causes" in text
    assert spec.checks(spec.clean(FULL)) == []
    assert spec.tests(spec.clean(FULL))[0]["tool"] == "correlation"
    groups = spec.clean({**FULL, "iv": [{"name": "Gender", "kind": "groups"}]})
    assert spec.tests(groups)[0]["tool"] == "compare_groups"
    assert spec.tests(spec.clean({**FULL, "iv": [{"name": "Gender", "kind": ""}]})) == []        # unknown kind: no guess
    assert spec.yamane(1200) == 300 and spec.yamane(400) == 200


def test_details_versions_and_conflicts(env):
    c = _c(env[0], "ada")
    pid, _ = _project(c)
    w = _ws(c, pid)
    assert w["version"] == 0 and _step(w, "define")["status"] == "ready" and _step(w, "approve")["status"] == "waiting"
    assert c.post(f"/api/research/{pid}/plan/approve", json={"version": 0}).status_code == 400
    r = c.post(f"/api/research/{pid}/details", json={"spec": FULL, "version": 0})
    assert r.status_code == 200 and r.get_json()["workspace"]["spec"]["population_size"] == 1200
    assert c.post(f"/api/research/{pid}/details", json={"spec": FULL, "version": 1}).get_json()["workspace"]["version"] == 1   # no change, no version
    assert c.post(f"/api/research/{pid}/details", json={"spec": {**FULL, "location": "Lagos"}, "version": 0}).status_code == 409
    assert c.post(f"/api/research/{pid}/details", json={"spec": {**FULL, "sample_size": "many"}, "version": 1}).status_code == 400
    for bad in ("text", {"objectives": "x"}, {"iv": "x"}, {"design": "nope"}):
        assert c.post(f"/api/research/{pid}/details", json={"spec": bad, "version": 1}).status_code == 400
    # changing the details after approval asks for approval again
    assert c.post(f"/api/research/{pid}/plan/approve", json={"version": 1}).status_code == 200
    assert _step(_ws(c, pid), "approve")["status"] == "done"
    c.post(f"/api/research/{pid}/details", json={"spec": {**FULL, "location": "Lagos"}, "version": 1})
    assert _step(_ws(c, pid), "approve")["status"] == "approve"
    assert c.post(f"/api/research/{pid}/plan/approve", json={"version": 1}).status_code == 409
    vs = c.get(f"/api/research/{pid}/details/versions").get_json()["versions"]
    assert [v["version"] for v in vs] == [2, 1] and vs[1]["spec"]["location"] == "Uniport"


def test_plan_moves_on_evidence_and_ticks(env):
    c = _c(env[0], "ada")
    pid, did = _project(c)
    c.post(f"/api/research/{pid}/details", json={"spec": FULL, "version": 0})
    c.post(f"/api/research/{pid}/plan/approve", json={"version": 1})
    w = _ws(c, pid)
    assert _step(w, "data")["status"] == "done" and _step(w, "analyse")["status"] == "waiting"
    assert c.post(f"/api/research/{pid}/plan/steps/analyse", json={"done": True}).status_code == 400   # needs a real analysis
    assert c.post(f"/api/research/{pid}/plan/steps/nonsense", json={"done": True}).status_code == 400
    w = c.post(f"/api/research/{pid}/plan/steps/clean", json={"done": True}).get_json()["workspace"]
    assert _step(w, "clean")["status"] == "done" and _step(w, "analyse")["status"] == "ready"
    c.post(f"/api/research/{pid}/datasets/{did}/analyse", json={"tool": "crosstab", "args": {"row": "gender", "col": "satisfied"}})
    w = _ws(c, pid)
    assert _step(w, "analyse")["status"] == "done"
    assert any("Chi-square" in e["text"] and "gender by satisfied" in e["text"] for e in w["history"])
    w = c.post(f"/api/research/{pid}/plan/steps/clean", json={"done": False}).get_json()["workspace"]
    assert _step(w, "clean")["status"] == "ready"
    c.post(f"/api/research/{pid}/datasets/{did}/remove")
    w = _ws(c, pid)
    assert _step(w, "data")["status"] != "done" and _step(w, "analyse")["status"] != "done"       # the evidence is gone
    c.post(f"/api/research/{pid}/details", json={"spec": {**FULL, "sample_size": 500}, "version": 1})
    c.post(f"/api/research/{pid}/datasets", data={"file": (io.BytesIO(b"a,b\n1,2\n3,4\n"), "x.csv")}, content_type="multipart/form-data")
    assert "2 rows" in _step(_ws(c, pid), "data")["note"] and _step(_ws(c, pid), "data")["status"] != "done"


@pytest.mark.parametrize("design", list(spec.DESIGNS))
def test_every_kind_of_study_has_a_plan_that_can_finish(env, design):
    c = _c(env[0], "ada")
    pid, did = _project(c)
    c.post(f"/api/research/{pid}/details", json={"spec": {**FULL, "design": design or "survey"}, "version": 0})
    c.post(f"/api/research/{pid}/plan/approve", json={"version": 1})
    c.post(f"/api/research/{pid}/datasets/{did}/analyse", json={"tool": "frequencies", "args": {"col": "gender"}})
    for _ in range(12):
        todo = [s for s in _ws(c, pid)["steps"] if s["status"] == "ready" and s["manual"]]
        if not todo:
            break
        c.post(f"/api/research/{pid}/plan/steps/{todo[0]['key']}", json={"done": True})
    assert {s["status"] for s in _ws(c, pid)["steps"]} == {"done"}


def test_who_can_see_and_change(env):
    app = env[0]
    ada, prof, eve = _c(app, "ada"), _c(app, "profeze"), _c(app, "eve")
    pid, _ = _project(ada)
    ada.post(f"/api/research/{pid}/details", json={"spec": FULL, "version": 0})
    ada.post(f"/api/research/{pid}/share", json={"email": "profeze@example.com"})
    w = _ws(prof, pid)
    assert w["role"] == "supervisor" and w["spec"]["design"] == "survey" and w["suggestions"] == {}
    for c, code in ((prof, 403), (eve, 404), (app.test_client(), 401)):
        assert c.post(f"/api/research/{pid}/details", json={"spec": FULL, "version": 1}).status_code == code
        assert c.post(f"/api/research/{pid}/plan/approve", json={"version": 1}).status_code == code
        assert c.post(f"/api/research/{pid}/plan/steps/clean", json={"done": True}).status_code == code
    for c, code in ((eve, 404), (app.test_client(), 401)):
        assert c.get(f"/api/research/{pid}/workspace").status_code == code
        assert c.get(f"/api/research/{pid}/details/versions").status_code == code


def test_deleting_a_project_or_account_removes_its_research_data(env):
    app, store, _ = env
    ada, prof = _c(app, "ada"), _c(app, "profeze")
    pid, _ = _project(ada)
    ada.post(f"/api/research/{pid}/details", json={"spec": FULL, "version": 0})
    ada.post(f"/api/research/{pid}/share", json={"email": "profeze@example.com"})
    prof.post(f"/api/research/{pid}/comments", json={"text": "Looks fine."})
    kept, _ = _project(prof)
    prof.post(f"/api/research/{kept}/share", json={"email": "ada@example.com"})
    d = store.rec_get("research_projects", pid)["datasets"][0]
    admin = {"actor": "operator", "role": staff.SUPER_ADMIN, "uid": None}
    admin_users.delete_user(admin, "ada", "ada@example.com")
    for coll in ("research_comments", "research_specs", "research_spec_versions", "research_events"):
        assert store.rec_find(coll, {"project": pid}) == []
    assert store.rec_get("research_projects", pid) is None
    with pytest.raises(Exception):
        files.get(pid, d["file"], d["ext"])
    assert store.rec_get("research_projects", kept)["shared_with"] == [] and len(store.rec_get("research_projects", kept)["datasets"]) == 1
    prof.post(f"/api/research/{kept}/delete")
    assert store.rec_find("research_events", {"project": kept}) == [] and store.rec_get("research_projects", kept)["deleted"]


def test_word_export_libraries_are_declared():
    """The Chapter 4 Word file needs both; a missing line here only shows up on the server."""
    req = open("requirements.txt").read().lower()
    assert "python-docx==" in req and "matplotlib==" in req
