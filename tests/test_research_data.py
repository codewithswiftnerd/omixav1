"""Dataset versions, where data came from, the round trip through the cleaner, checks against the study, and simulated data."""
import io
import json

import numpy as np
import pandas as pd
import pytest

from research import analysis, datasets, files, simulate, spec
from tests.test_research import SURVEY, _c, _project, env  # noqa: F401

SPEC = {"objectives": ["x"], "population": "Students", "design": "survey", "source": "primary", "ethics": "not_needed", "sample_size": 60,
        "iv": [{"name": "Gender", "kind": "groups"}, {"name": "Hours", "kind": "numbers"}], "dv": [{"name": "Score", "kind": "numbers"}, {"name": "Blood pressure", "kind": "numbers"}]}


def _up(c, url, data, name="x.csv"):
    return c.post(url, data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data")


def _data(c, pid, i=0):
    return c.get(f"/api/research/{pid}").get_json()["project"]["datasets"][i]


def _step(c, pid, key):
    return next(s for s in c.get(f"/api/research/{pid}/workspace").get_json()["workspace"]["steps"] if s["key"] == key)


def test_versions_are_kept_compared_and_restorable(env):
    c = _c(env[0], "ada")
    pid, did = _project(c)
    U = f"/api/research/{pid}/datasets/{did}"
    assert _up(c, f"{U}/versions", SURVEY).status_code == 409                       # same file: nothing new
    edited = SURVEY.replace(b"Male,200,5,50,No", b"Male,200,6,50,No", 1)
    assert edited != SURVEY
    r = _up(c, f"{U}/versions", edited)
    assert r.status_code == 201 and r.get_json()["dataset"]["versions"][0]["what"] == ["1 cell different in hours"]
    r = _up(c, f"{U}/versions", b"gender,score,extra\nMale,5,1\nFemale,6,2\n").get_json()["dataset"]
    assert r["version"] == 3 and r["rows"] == 2 and r["versions"][0]["what"][:3] == ["58 fewer rows", "Columns added: extra", "Columns removed: level, hours, satisfied"]
    assert c.get(f"{U}/versions/1/download").data == SURVEY and c.get(f"{U}/versions/2/download").data == edited
    back = c.post(f"{U}/versions", json={"use": 1}).get_json()["dataset"]
    assert back["version"] == 4 and back["rows"] == 60 and c.get(f"{U}/download").data == SURVEY
    assert c.post(f"{U}/versions", json={"use": 4}).status_code == 400 and c.post(f"{U}/versions", json={"use": 99}).status_code == 404
    assert c.post(f"{U}/versions", json={"use": True}).status_code == 400 and _up(c, f"{U}/versions", b"x", "a.pdf").status_code == 400
    stored = env[1].rec_get("research_projects", pid)["datasets"][0]
    assert len(datasets.all_files(stored)) == 3
    c.post(f"{U}/remove")
    for f, ext in datasets.all_files(stored):
        with pytest.raises(Exception):
            files.get(pid, f, ext)


def test_data_added_before_versions_existed_still_works(env):
    app, store, _ = env
    c = _c(app, "ada")
    pid, did = _project(c)
    p = store.rec_get("research_projects", pid)
    old = {k: p["datasets"][0][k] for k in ("id", "file", "ext", "name", "source", "rows", "columns", "added_at")}
    store.rec_put("research_projects", pid, {"datasets": [old]}, merge=True)
    d = _data(c, pid)
    assert d["version"] == 1 and d["origin"] is None and not d["simulated"]
    U = f"/api/research/{pid}/datasets/{did}"
    assert c.get(f"{U}/check").status_code == 200 and c.post(f"{U}/analyse", json={"tool": "frequencies", "args": {"col": "gender"}}).status_code == 200
    assert _up(c, f"{U}/versions", b"a,b\n1,2\n").get_json()["dataset"]["version"] == 2
    assert c.get(f"{U}/versions/1/download").data == SURVEY


def test_cleaning_round_trip_comes_back_as_a_version(env):
    c = _c(env[0], "ada")
    pid = c.post("/api/research/", json={"title": "Messy"}).get_json()["project"]["id"]
    did = _up(c, f"/api/research/{pid}/datasets", b"name,sex,score\nAda,Male,5\nAda,Male,5\n Bola ,male,7\nChi,female,\nDan,Female,9\n").get_json()["dataset"]["id"]
    r = c.post(f"/api/research/{pid}/datasets/{did}/clean")
    job = r.get_json()["job_id"]
    assert r.status_code == 201 and r.get_json()["url"].startswith("/?job=") and _data(c, pid)["cleaning_sent"]
    assert c.post(f"/api/research/{pid}/datasets", json={"job": job}).status_code == 404            # not cleaned yet
    assert c.post(f"/api/process/{job}", json={}).status_code == 200
    d = c.post(f"/api/research/{pid}/datasets", json={"job": job}).get_json()["dataset"]
    assert d["id"] == did and d["version"] == 2 and d["rows"] == 4 and not d["cleaning_sent"]
    v = d["versions"][0]
    assert v["kind"] == "cleaned" and any("repeated row removed" in t for t in v["cleaning"]["fixed"]) and v["cleaning"]["after"] > v["cleaning"]["before"]
    assert any("blank" in t for t in v["cleaning"]["left"]) and len(c.get(f"/api/research/{pid}").get_json()["project"]["datasets"]) == 1


def test_cleaning_summary_from_a_background_worker(monkeypatch):
    import db
    plain = {"before": 40, "after": 80, "fixed": [{"text": "a"}], "left": []}
    monkeypatch.setattr(db, "get_plain", lambda j: None)
    monkeypatch.setattr(db, "get_job", lambda j: {"result_json": json.dumps({"cleaning_summary": {"quality_comparison": {"plain": plain}}})})
    assert datasets.cleaning_notes("j") == {"before": 40, "after": 80, "fixed": ["a"], "left": []}
    monkeypatch.setattr(db, "get_job", lambda j: None)
    assert datasets.cleaning_notes("j") is None


def test_latest_responses_become_a_new_version(env):
    app = env[0]
    c = _c(app, "ada")
    pid = c.post("/api/research/", json={"title": "Hostel study"}).get_json()["project"]["id"]
    q = c.post("/api/questionnaires/", json={}).get_json()["questionnaire"]
    qs = c.put(f"/api/questionnaires/{q['id']}", json={"title": "Hostel", "questions": [{"type": "short_text", "title": "Name"}]}).get_json()["questionnaire"]["questions"]
    c.post(f"/api/questionnaires/{q['id']}/status", json={"status": "live"})
    answer = lambda n: app.test_client().post(f"/api/f/{q['public_id']}/responses", json={"answers": {qs[0]["id"]: n}})
    answer("Ngozi")
    d = c.post(f"/api/research/{pid}/datasets", json={"questionnaire": q["id"]}).get_json()["dataset"]
    assert d["origin"] == "collected" and d["can_refresh"]
    U = f"/api/research/{pid}/datasets/{d['id']}/versions"
    assert c.post(U, json={"refresh": True}).status_code == 409
    answer("Tunde")
    r = c.post(U, json={"refresh": True}).get_json()["dataset"]
    assert r["rows"] == 2 and r["versions"][0]["what"] == ["1 new response"]


def test_check_compares_with_the_study_and_changes_nothing(env):
    c = _c(env[0], "ada")
    pid, did = _project(c)
    c.post(f"/api/research/{pid}/details", json={"spec": SPEC, "version": 0})
    rows = [f"{'Female' if i % 2 else 'Male'},{5 + i % 7},{50 + i % 30},,s{i}@mail.com" for i in range(48)]
    rows += ["Other,5,4000,,z@mail.com", "Male,many,60,,y@mail.com", "Male,many,60,,y@mail.com"]
    d = _up(c, f"/api/research/{pid}/datasets", ("gender,study_hours,score,remarks,email\n" + "\n".join(rows)).encode()).get_json()["dataset"]
    U = f"/api/research/{pid}/datasets/{d['id']}"
    before = c.get(f"{U}/download").data
    k = c.get(f"{U}/check").get_json()["check"]
    study = {x["text"]: x["ok"] for x in k["study"]}
    assert study["51 rows. You planned for 60."] is False
    assert any("Blood pressure" in t and "No column" in t and not ok for t, ok in study.items())
    assert any("“Hours” (column “study_hours”)" in t and ok for t, ok in study.items()) and any(t.startswith("“Score”: 51 of 51") and ok for t, ok in study.items())
    look = " ".join(k["look"])
    assert "such as 4000" in look and "“remarks” is blank for 100%" in look and "2 entries aren’t" in look and "exactly the same answers" in look and "Other" in look
    assert "email" in k["private"] and 0 <= k["score"] <= 100 and c.get(f"{U}/download").data == before


def test_a_wild_number_is_not_called_a_small_group(env):
    c = _c(env[0], "ada")
    pid = c.post("/api/research/", json={"title": "Sleep"}).get_json()["project"]["id"]
    c.post(f"/api/research/{pid}/details", json={"spec": {**SPEC, "iv": [{"name": "Hours", "kind": "numbers"}], "dv": []}, "version": 0})
    d = _up(c, f"/api/research/{pid}/datasets", ("hours,x\n" + "\n".join(f"{[5, 6, 7, 8][i % 4]},a" for i in range(40)) + "\n75,b\n").encode()).get_json()["dataset"]
    look = " ".join(c.get(f"/api/research/{pid}/datasets/{d['id']}/check").get_json()["check"]["look"])
    assert "such as 75" in look and "fewer than 5" not in look


def test_matching_names_needs_a_real_resemblance():
    cols = ["What is your gender?", "Sleep duration (hours)", "CGPA", "age_group"]
    assert datasets.match("gender", cols) == "What is your gender?" and datasets.match("sleep duration", cols) == "Sleep duration (hours)"
    assert datasets.match("cgpa", cols) == "CGPA" and datasets.match("Blood pressure", cols) is None and datasets.match("age group", cols) == "age_group"


V = [{"name": "Sleep", "kind": "numbers", "min": 0, "max": 12, "mean": 6, "sd": 1.5, "decimals": 1}, {"name": "CGPA", "kind": "numbers", "min": 0, "max": 5, "mean": 3.2, "sd": 0.7, "decimals": 2},
     {"name": "Gender", "kind": "groups", "options": "Female = 60, Male = 40"}, {"name": "Satisfied", "kind": "scale", "scale": "agree"}]


def test_simulation_is_repeatable_and_follows_its_settings():
    ask = {"n": 3000, "seed": 7, "variables": V, "links": [{"a": "Sleep", "b": "CGPA", "strength": "moderate", "direction": "up"}]}
    a, ra = simulate.make(ask)
    b, _ = simulate.make(ask)
    assert a.equals(b) and not a.equals(simulate.make({**ask, "seed": 8})[0]) and ra["seed"] == 7 and ra["numpy"]
    x, y = a["Sleep"].astype(float), a["CGPA"].astype(float)
    assert 0 <= x.min() and x.max() <= 12 and abs(x.mean() - 6) < 0.1 and abs(np.corrcoef(x, y)[0, 1] - 0.4) < 0.05
    assert abs((a["Gender"] == "Female").mean() - 0.6) < 0.03 and set(a["Satisfied"]) <= set(simulate.SCALES["agree"])
    down, _ = simulate.make({**ask, "links": [{"a": "Sleep", "b": "CGPA", "strength": "strong", "direction": "down"}]})
    assert np.corrcoef(down["Sleep"].astype(float), down["CGPA"].astype(float))[0, 1] < -0.5


@pytest.mark.parametrize("bad", [{"n": 5}, {"n": "many"}, {"variables": []}, {"variables": "x"}, {"seed": "abc"}, {"variables": [V[0], V[0]]}, {"variables": [{**V[0], "min": 20}]}, {"variables": [{**V[0], "sd": 0}]},
                                 {"variables": [{**V[0], "mean": "nan"}]}, {"variables": [{"name": "G", "kind": "groups", "options": "One"}]}, {"variables": [{"name": "simulated_data", **{k: v for k, v in V[0].items() if k != "name"}}]},
                                 {"variables": [{"name": "G", "kind": "groups", "options": "A = 5, B"}]}, {"links": [{"a": "Sleep", "b": "Sleep", "strength": "weak"}]}, {"links": [{"a": "Sleep", "b": "Nope", "strength": "weak"}]},
                                 {"links": [{"a": "Sleep", "b": "CGPA", "strength": "strong"}, {"a": "CGPA", "b": "Gender", "strength": "strong"}, {"a": "Sleep", "b": "Gender", "strength": "strong", "direction": "down"}]}])
def test_simulation_refuses_settings_that_make_no_sense(bad):
    with pytest.raises(simulate.SimulationError):
        simulate.make({"n": 50, "seed": 1, "variables": V, "links": [], **bad})


def test_simulated_data_can_never_pass_as_real(env):
    app, store, _ = env
    c, prof = _c(app, "ada"), _c(app, "profeze")
    pid = c.post("/api/research/", json={"title": "Sleep and CGPA"}).get_json()["project"]["id"]
    U = f"/api/research/{pid}"
    c.post(f"{U}/details", json={"spec": {**SPEC, "iv": [{"name": "Sleep", "kind": "numbers"}], "dv": [{"name": "CGPA", "kind": ""}]}, "version": 0})
    c.post(f"{U}/plan/approve", json={"version": 1})
    D = c.get(f"{U}/simulate").get_json()
    assert D["n"] == 60 and D["variables"][1]["max"] == 5
    d = c.post(f"{U}/simulate", json={"n": 80, "seed": 3, "variables": V}).get_json()["dataset"]
    assert d["simulated"] and d["origin"] == "simulated" and d["simulation"]["seed"] == 3
    raw = c.get(f"{U}/datasets/{d['id']}/download")
    df = pd.read_csv(io.BytesIO(raw.data))
    assert "SIMULATED" in raw.headers["Content-Disposition"] and (df["simulated_data"] == datasets.LABEL_VALUE).all()
    assert c.post(f"{U}/datasets/{d['id']}/origin", json={"origin": "collected"}).status_code == 400
    r = c.post(f"{U}/datasets/{d['id']}/analyse", json={"tool": "frequencies", "args": {"col": "Gender"}}).get_json()["result"]
    assert r["simulated"] and "Don’t report" in r["warnings"][0]
    assert "simulated_data" not in {v["name"] for v in c.get(f"{U}/datasets/{d['id']}/variables").get_json()["variables"]}
    assert _step(c, pid, "data")["status"] != "done" and "practice data" in _step(c, pid, "data")["note"] and _step(c, pid, "analyse")["status"] != "done"
    # downloading it and uploading it again, or cleaning it, doesn't wash the label off
    again = _up(c, f"{U}/datasets", raw.data, "my real survey.csv").get_json()["dataset"]
    assert again["simulated"]
    job = c.post(f"{U}/datasets/{d['id']}/clean").get_json()["job_id"]
    assert c.post(f"/api/process/{job}", json={}).status_code == 200
    cleaned = c.post(f"{U}/datasets", json={"job": job})
    assert cleaned.status_code in (201, 409) and all(x["simulated"] for x in c.get(U).get_json()["project"]["datasets"])
    # real and simulated can't be versions of each other
    real = _up(c, f"{U}/datasets", SURVEY).get_json()["dataset"]
    assert not real["simulated"] and _up(c, f"{U}/datasets/{real['id']}/versions", raw.data).status_code == 400
    assert _up(c, f"{U}/datasets/{d['id']}/versions", SURVEY).status_code == 400
    c.post(f"{U}/share", json={"email": "profeze@example.com"})
    seen = prof.get(U).get_json()["project"]["datasets"]
    assert seen[0]["simulated"] and prof.get(f"{U}/simulate").status_code == 403 and prof.post(f"{U}/simulate", json={}).status_code == 403


def test_plan_reopens_when_the_data_changes(env):
    c = _c(env[0], "ada")
    pid, did = _project(c)
    U = f"/api/research/{pid}"
    c.post(f"{U}/details", json={"spec": SPEC, "version": 0})
    c.post(f"{U}/plan/approve", json={"version": 1})
    c.post(f"{U}/plan/steps/clean", json={"done": True})
    c.post(f"{U}/datasets/{did}/analyse", json={"tool": "frequencies", "args": {"col": "gender"}})
    assert _step(c, pid, "clean")["status"] == "done" and _step(c, pid, "analyse")["status"] == "done"
    _up(c, f"{U}/datasets/{did}/versions", SURVEY + b"\nMale,200,5,50,No")
    assert _step(c, pid, "clean")["status"] != "done" and _step(c, pid, "analyse")["status"] != "done"


def test_where_data_came_from_and_who_can_touch_it(env):
    app = env[0]
    c, prof, eve = _c(app, "ada"), _c(app, "profeze"), _c(app, "eve")
    pid, did = _project(c)
    U = f"/api/research/{pid}/datasets/{did}"
    assert c.post(f"{U}/origin", json={"origin": "existing", "note": ""}).status_code == 400
    assert c.post(f"{U}/origin", json={"origin": "existing", "note": "NBS 2023"}).get_json()["dataset"]["origin_note"] == "NBS 2023"
    assert c.post(f"{U}/origin", json={"origin": "simulated"}).status_code == 400
    c.post(f"/api/research/{pid}/share", json={"email": "profeze@example.com"})
    assert prof.get(f"{U}/check").status_code == 200 and prof.get(f"{U}/versions/1/download").status_code == 403
    assert eve.get(f"{U}/check").status_code == 404 and app.test_client().get(f"{U}/check").status_code == 401
    for x, code in ((prof, 403), (eve, 404), (app.test_client(), 401)):
        for path, body in (("versions", {"use": 1}), ("origin", {"origin": "collected"}), ("clean", {})):
            assert x.post(f"{U}/{path}", json=body).status_code == code
        assert x.get(f"{U}/versions/1/download").status_code == code
