"""Existing data from open libraries, the wider set of tests, saved results, charts and the write-up."""
import io
import json
from urllib.parse import urlsplit

import numpy as np
import pandas as pd
import pytest

from config import Config
from research import analysis, charts, library, runs, scholar, spec, writeup
from research.projects import ProjectError
from tests.test_research import SURVEY, _c, _project, env  # noqa: F401
from tests.test_research_data import SPEC, V, _step, _up

CSV = b"age,parasite\r\n4,Yes\r\n7,No\r\n5,\"Yes, heavy\"\r\n"
FIG = {"id": 7836380, "title": "x", "doi": "10.6084/m9.figshare.7836380.v2", "license": {"value": 1, "name": "CC BY 4.0"},
       "files": [{"id": 14579000, "name": "survey.csv", "size": len(CSV), "is_link_only": False, "download_url": "https://ndownloader.figshare.com/files/14579000"},
                 {"id": 2, "name": "notes.pdf", "size": 10, "is_link_only": False, "download_url": "https://ndownloader.figshare.com/files/2"},
                 {"id": 3, "name": "big.csv", "size": 99 * 1024 * 1024, "is_link_only": False, "download_url": "https://ndownloader.figshare.com/files/3"},
                 {"id": 4, "name": "trap.csv", "size": 5, "is_link_only": False, "download_url": "https://ndownloader.figshare.com/files/4"}]}
ZEN = {"id": 55, "metadata": {"license": {"id": "cc-by-4.0"}, "access_right": "open"}, "files": [{"key": "data file.csv", "size": 5, "links": {"self": "https://evil.example/x"}}]}
DV = {"data": {"latestVersion": {"license": {"name": "CC0 1.0"}, "files": [{"restricted": False, "dataFile": {"id": 9, "filename": "a.tab", "filesize": 9}}, {"restricted": True, "dataFile": {"id": 10, "filename": "b.tab", "filesize": 9}}]}}}


class R:
    def __init__(self, body=b"", status=200, headers=None):
        self.status_code, self.headers, self.b = status, headers or {}, body if isinstance(body, bytes) else json.dumps(body).encode()

    def json(self):
        return json.loads(self.b)

    def iter_content(self, n):
        for i in range(0, len(self.b), n):
            yield self.b[i:i + n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def lib(monkeypatch):
    seen = []

    def get(url, params=None, **kw):
        assert kw["allow_redirects"] is False and kw["timeout"]
        seen.append(url)
        h, p = urlsplit(url).netloc, urlsplit(url).path
        if h == "api.figshare.com":
            return R(FIG)
        if h == "zenodo.org":
            return R(b"a,b\n1,2\n") if p.endswith("/content") else R({**ZEN, "metadata": {**ZEN["metadata"], "access_right": "restricted"}} if p.endswith("/66") else ZEN)
        if h == "dataverse.harvard.edu":
            return R(b"q\tw\n1\t\"a,b\"\n") if "access" in p else R(DV)
        if p.endswith("/14579000"):
            return R(status=302, headers={"Location": "https://s3-eu-west-1.amazonaws.com/pfigshare-u-files/1/survey.csv?X=1"})
        if p.endswith("/files/4"):
            return R(status=302, headers={"Location": "http://169.254.169.254/latest/meta-data"})
        if h.startswith("s3-"):
            return R(CSV)
        if h == "api.worldbank.org":
            assert params["date"] == "2020:2021"
            code = p.rsplit("/", 1)[1]
            return R([{"page": 1, "lastupdated": "2026-12-16"}, [{"indicator": {"id": code, "value": "Incidence of malaria"}, "countryiso3code": "NGA", "date": "2021", "value": 299.27}, {"indicator": {"id": code, "value": "Incidence of malaria"}, "countryiso3code": "NGA", "date": "2020", "value": None}]])
        if h == "api.crossref.org":
            return R(status=404)
        if h == "api.datacite.org":
            return R({"data": {"attributes": {"doi": p.split("/dois/")[1].replace("%2F", "/"), "titles": [{"title": "Parasite survey"}], "creators": [{"familyName": "Ezeh", "givenName": "Ada"}], "publicationYear": 2021, "publisher": "figshare", "types": {"resourceTypeGeneral": "Dataset"}}}})
        raise AssertionError(url)
    monkeypatch.setattr(scholar.requests, "get", get)
    monkeypatch.setattr(library.requests, "get", get)
    monkeypatch.setattr(scholar, "_mem", {})
    monkeypatch.setattr(Config, "OPENALEX_KEY", "")
    return seen


# ---------------------------------------------------------------- existing data

def test_existing_data_comes_in_unchanged_with_its_origin_and_reference(env, lib):
    c, eve = _c(env[0], "ada"), _c(env[0], "eve")
    pid = c.post("/api/research/", json={"title": "Parasites"}).get_json()["project"]["id"]
    U, D = f"/api/research/{pid}", FIG["doi"]
    x = c.get(f"{U}/library?doi={D}").get_json()["dataset"]
    assert x["repository"] == "Figshare" and x["licence"] == "CC BY 4.0" and "_url" not in x["files"][0]
    why = {f["name"]: f["why_not"] for f in x["files"]}
    assert why["survey.csv"] == "" and "table" in why["notes.pdf"] and "big" in why["big.csv"].lower()
    pv = c.get(f"{U}/library?doi={D}&file=14579000").get_json()["preview"]
    assert pv["rows"] == 3 and pv["columns"] == ["age", "parasite"] and pv["sample"][2] == ["5", "Yes, heavy"]
    d = c.post(f"{U}/library", json={"doi": D, "file": "14579000"}).get_json()["dataset"]
    assert d["origin"] == "existing" and D in d["origin_note"] and d["library"]["repository"] == "Figshare" and not d["simulated"]
    assert c.get(f"{U}/datasets/{d['id']}/download").data == CSV                                       # byte for byte
    s = c.get(f"{U}/sources").get_json()["sources"]
    assert len(s) == 1 and s[0]["type"] == "dataset" and s[0]["authors"][0]["family"] == "Ezeh"
    assert c.post(f"{U}/library", json={"doi": D, "file": "14579000"}).status_code == 201                # source already saved: still fine
    for f, code in (("2", 400), ("3", 400), ("4", 400), ("999", 404)):
        assert c.post(f"{U}/library", json={"doi": D, "file": f}).status_code == code
    assert not any("169.254" in u for u in lib)                                                          # never followed inside
    assert eve.get(f"{U}/library?doi={D}").status_code == 404 and eve.post(f"{U}/library", json={"doi": D, "file": "14579000"}).status_code == 404


def test_other_libraries(lib):
    z = library.look("10.5281/zenodo.55")
    assert z["files"][0]["_url"] == "https://zenodo.org/api/records/55/files/data%20file.csv/content"        # built here, not taken from the answer
    assert library.look("10.5281/zenodo.66")["files"][0]["why_not"] == "Not open to everyone"
    v = library.look("10.7910/DVN/ABC123")
    assert [f["why_not"] for f in v["files"]] == ["", "Not open to everyone"]
    assert library._fetch("10.7910/DVN/ABC123", "9")[2] == b'q,w\r\n1,"a,b"\r\n'                              # tabs to commas, same values
    assert library.look("10.1000/other")["repository"] is None and not library.can_open("10.1000/other")
    for bad in ("http://zenodo.org/x", "https://zenodo.org.evil.com/x", "https://zenodo.org:8443/x", "https://a@zenodo.org/x", "https://s3.amazonaws.com.evil.com/x", "https://localhost/x", "https://ec2-1-2-3-4.compute-1.amazonaws.com/"):
        with pytest.raises(ProjectError):
            library._download(bad)


def test_world_bank_figures(env, lib):
    c = _c(env[0], "ada")
    pid = c.post("/api/research/", json={"title": "Malaria trend"}).get_json()["project"]["id"]
    U = f"/api/research/{pid}"
    assert c.get(f"{U}/world-bank").get_json()["countries"][0] == ["NGA", "Nigeria"]
    ask = {"indicators": ["SH.MLR.INCD.P3"], "countries": ["NGA"], "from": 2020, "to": 2021}
    d = c.post(f"{U}/world-bank", json=ask).get_json()["dataset"]
    assert c.get(f"{U}/datasets/{d['id']}/download").data == "Country,Year,Incidence of malaria\r\nNigeria,2021,299.27\r\n".encode()      # a missing year stays missing
    assert "World Bank" in d["origin_note"] and c.get(f"{U}/sources").get_json()["sources"][0]["title"] == "World Development Indicators"
    for bad in ({"indicators": ["../x"]}, {"countries": []}, {"from": 2021, "to": 2020}, {"indicators": "SH"}):
        assert c.post(f"{U}/world-bank", json={**ask, **bad}).status_code == 400


# ---------------------------------------------------------------- statistics, against statsmodels 0.15 and SciPy

def _sample():
    r = np.random.default_rng(5)
    n = 140
    x = r.normal(6, 1.5, n); g = r.choice(["Male", "Female", "Female"], n); z = x * .4 + r.normal(0, 1, n)
    y = 1 + .5 * x + .8 * (g == "Male") - .3 * z + r.normal(0, 1, n); pr = 1 / (1 + np.exp(-(-3 + .5 * x + .7 * (g == "Male"))))
    o = np.where(r.random(n) < pr, "Yes", "No")
    return pd.DataFrame({"x": x.round(3), "g": g, "z": z.round(3), "y": y.round(3), "o": o}).astype(str)


def test_regressions_match_a_reference_package():
    a = analysis.run(_sample(), "linear", {"outcome": "y", "predictors": ["x", "g", "z"]})
    assert [r[1] for r in a["rows"]] == [1.199, 0.52, 0.84, -0.397] and [r[2] for r in a["rows"]] == [0.342, 0.066, 0.161, 0.077]
    assert (a["test"]["f"], a["test"]["r2"], a["test"]["bp_p"], a["test"]["max_vif"]) == (31.797, 0.412, 0.0318, 1.34)
    assert any("compared with “Female”" in w for w in a["warnings"]) and "not a cause" in a["reading"]
    b = analysis.run(_sample(), "logistic", {"outcome": "o", "predictors": ["x", "g", "z"]})
    assert [r[1] for r in b["rows"]] == [0.846, 1.146, -0.085] and [r[2] for r in b["rows"]] == [0.2, 0.424, 0.198] and b["test"]["chi2"] == 36.79 and b["test"]["outcome"] == "Yes"


def test_paired_alpha_and_tukey():
    from scipy import stats
    r = np.random.default_rng(1)
    a = r.normal(50, 8, 40); b = a + r.normal(3, 4, 40)
    p = analysis.run(pd.DataFrame({"pre": a, "post": b}).astype(str), "paired", {"before": "pre", "after": "post"})
    assert p["test"]["t"] == round(float(stats.ttest_rel(b, a).statistic), 3) and "higher" in p["reading"]
    # textbook check: k/(k-1) * (1 - sum of item variances / variance of the total)
    X = pd.DataFrame({"q1": [1, 2, 3, 4, 5, 4, 3, 2, 5, 4], "q2": [2, 2, 3, 4, 5, 5, 3, 1, 4, 4], "q3": [1, 3, 3, 5, 4, 4, 2, 2, 5, 5]})
    want = 3 / 2 * (1 - X.var(ddof=1).sum() / X.sum(axis=1).var(ddof=1))
    al = analysis.run(X.astype(str), "reliability", {"items": ["q1", "q2", "q3"]})
    assert al["test"]["alpha"] == round(want, 3) and not al["warnings"]
    X["q4"] = 6 - X["q1"]
    assert "opposite way" in analysis.run(X.astype(str), "reliability", {"items": ["q1", "q2", "q3", "q4"]})["warnings"][0]
    words = pd.DataFrame({c: np.array(["Strongly Disagree", "Disagree", "Neutral", "Agree", "Strongly Agree"])[X[c] - 1] for c in ("q1", "q2", "q3")})
    assert analysis.run(words, "reliability", {"items": ["q1", "q2", "q3"]})["test"]["alpha"] == round(want, 3)       # words score the same as 1 to 5
    g = pd.DataFrame({"g": ["A"] * 30 + ["B"] * 30 + ["C"] * 30, "s": np.r_[r.normal(10, 2, 30), r.normal(10, 2, 30), r.normal(16, 2, 30)]}).astype(str)
    t = analysis.run(g, "compare_groups", {"value": "s", "group": "g"})
    ps = {x[0]: x[2] for x in t["extra"]["rows"]}
    assert ps["A and C"] < 0.001 and ps["A and B"] > 0.05 and "A and C" in t["reading"] and "A and B" not in t["reading"]


def test_checks_steer_to_the_right_number():
    r = np.random.default_rng(3)
    skew = pd.DataFrame({"g": ["A"] * 25 + ["B"] * 25, "s": np.r_[r.exponential(1, 25) ** 3, r.exponential(2, 25) ** 3]}).astype(str)
    x = analysis.run(skew, "compare_groups", {"value": "s", "group": "g"})
    assert any(c["ok"] is False for c in x["checks"]) and "Mann-Whitney U is the safer" in x["use"]
    ok = pd.DataFrame({"g": ["A"] * 40 + ["B"] * 40, "s": r.normal(10, 2, 80)}).astype(str)
    assert "t-test is the one" in analysis.run(ok, "compare_groups", {"value": "s", "group": "g"})["use"]
    small = pd.DataFrame({"a": ["Y"] * 3 + ["N"] * 9, "b": ["Y", "Y", "N"] + ["N"] * 8 + ["Y"]})
    f = analysis.run(small, "crosstab", {"row": "a", "col": "b"})
    assert "Fisher" in f["use"] and f["test"]["fisher_p"] and f["checks"][0]["ok"] is False


@pytest.mark.parametrize("tool,args,words", [
    ("linear", {"outcome": "y", "predictors": ["x", "twice"]}, "same thing"), ("linear", {"outcome": "y", "predictors": ["y"]}, "can't also be"), ("linear", {"outcome": "y", "predictors": []}, "Choose the columns"),
    ("linear", {"outcome": "y", "predictors": ["copy"]}, "perfectly"), ("linear", {"outcome": "g", "predictors": ["x"]}, ""), ("logistic", {"outcome": "y", "predictors": ["x"]}, "exactly two"),
    ("logistic", {"outcome": "o", "predictors": ["split"]}, "splits the outcome"), ("linear", {"outcome": "y", "predictors": ["same"]}, ""), ("reliability", {"items": ["x"]}, "at least two"), ("reliability", {"items": "x"}, "Choose the columns"),
    ("paired", {"before": "x", "after": "x"}, "two different"), ("nope", {}, "Choose an analysis"), ("linear", "text", "Choose the columns")])
def test_choices_that_cannot_work_get_a_plain_answer(tool, args, words):
    d = _sample()
    d["twice"] = (d.x.astype(float) * 2).astype(str); d["copy"] = (d.y.astype(float) * 3 + 1).astype(str); d["split"] = np.where(d.o == "Yes", "10", "1"); d["same"] = "4"
    with pytest.raises(analysis.AnalysisError) as e:
        analysis.run(d, tool, args)
    assert words in str(e.value)


def test_every_chart_draws():
    d = _sample()
    for tool, args in (("frequencies", {"col": "g"}), ("crosstab", {"row": "g", "col": "o"}), ("compare_groups", {"value": "y", "group": "g"}), ("correlation", {"x": "x", "y": "y"}), ("paired", {"before": "x", "after": "z"}),
                       ("linear", {"outcome": "y", "predictors": ["x"]}), ("linear", {"outcome": "y", "predictors": ["x", "g"]}), ("logistic", {"outcome": "o", "predictors": ["x", "g"]})):
        r = json.loads(json.dumps(analysis.run(d, tool, args)))
        assert charts.png(r["chart"])[:4] == b"\x89PNG", tool


# ---------------------------------------------------------------- saved results and the write-up

def _text(data):
    from docx import Document
    d = Document(io.BytesIO(data))
    return "\n".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells]), d


def _pro(store, uid):
    import time
    store.upsert_user(uid, {"pilot_until": time.time() + 9e5})


def test_results_are_kept_and_follow_the_data(env):
    app, store, _ = env
    c, prof, eve = _c(app, "ada"), _c(app, "profeze"), _c(app, "eve")
    pid, did = _project(c)
    U = f"/api/research/{pid}"
    ask = {"tool": "crosstab", "args": {"row": "gender", "col": "satisfied"}}
    r1 = c.post(f"{U}/datasets/{did}/analyse", json=ask).get_json()["run"]
    r2 = c.post(f"{U}/datasets/{did}/analyse", json=ask).get_json()["run"]
    assert r1["id"] == r2["id"] and r1["result"] == r2["result"] and len(c.get(f"{U}/runs").get_json()["runs"]) == 1 and r1["engine"]["scipy"]      # same choices, same numbers, one record
    png = c.get(f"{U}/runs/{r1['id']}/chart.png")
    assert png.data[:4] == b"\x89PNG" and "private" in png.headers["Cache-Control"]
    c.post(f"{U}/share", json={"email": "profeze@example.com"})
    assert len(prof.get(f"{U}/runs").get_json()["runs"]) == 1 and prof.post(f"{U}/runs/{r1['id']}", json={"in_report": False}).status_code == 403 and prof.post(f"{U}/runs/{r1['id']}/remove").status_code == 403
    for path in ("runs", f"runs/{r1['id']}/chart.png", "writeup", "writeup.docx"):
        assert eve.get(f"{U}/{path}").status_code == 404 and app.test_client().get(f"{U}/{path}").status_code == 401
    other, _ = _project(eve)
    assert eve.get(f"/api/research/{other}/runs/{r1['id']}/chart.png").status_code == 404
    _up(c, f"{U}/datasets/{did}/versions", SURVEY + b"\nMale,200,5,50,No")
    assert c.get(f"{U}/runs").get_json()["runs"][0]["state"] == "old" and c.get(f"{U}/writeup").get_json()["results"] == 0
    c.post(f"{U}/datasets/{did}/analyse", json=ask)
    assert [x["state"] for x in c.get(f"{U}/runs").get_json()["runs"]] == ["now", "old"] and c.get(f"{U}/writeup").get_json()["results"] == 1
    c.post(f"{U}/datasets/{did}/remove")
    assert {x["state"] for x in c.get(f"{U}/runs").get_json()["runs"]} == {"gone"}


def test_writeup_uses_the_record_and_invents_nothing(env):
    app, store, _ = env
    c, prof = _c(app, "ada"), _c(app, "profeze")
    pid = c.post("/api/research/", json={"title": "Empty study"}).get_json()["project"]["id"]
    t, _ = _text(c.get(f"/api/research/{pid}/writeup.docx?kind=proposal").data)
    assert "[To write:" in t and "Yamane" not in t and "Ethics approval was" not in t and "The study population is" not in t
    pid, did = _project(c)
    U = f"/api/research/{pid}"
    c.post(f"{U}/details", json={"spec": {**SPEC, "objectives": ["To find out if gender and satisfaction are related", "Compare scores"], "location": "Uniport", "population_size": 1200, "sample_size": 300, "sampling": "Simple random sampling"}, "version": 0})
    src = c.post(f"{U}/sources", json={"typed": {"title": "Satisfaction in class", "type": "article", "authors": "Okafor, Ngozi", "year": "2020", "container": "J. Ed"}}).get_json()["source"]
    c.post(f"{U}/sources/{src['id']}", json={"findings": "Women were more satisfied", "objective": "To find out if gender and satisfaction are related", "read": "abstract"})
    run = c.post(f"{U}/datasets/{did}/analyse", json={"tool": "crosstab", "args": {"row": "gender", "col": "satisfied"}}).get_json()["run"]
    c.post(f"{U}/runs/{run['id']}", json={"objective": "To find out if gender and satisfaction are related"})
    t, _ = _text(c.get(f"{U}/writeup.docx?kind=proposal").data)
    for bit in ("will use a survey", "Yamane’s formula", "Participants will be selected by simple random sampling", "find out if gender and satisfaction are related", "Women were more satisfied", "(Okafor, 2020)", "Okafor, N. (2020)", "read in full"):
        assert bit in t, bit
    assert "χ²" not in t                                            # a proposal has no results
    t, _ = _text(c.get(f"{U}/writeup.docx?kind=methodology").data)
    assert "chi-square test of independence" in t and "SciPy" in t and "used a survey" in t and "60 rows" in t
    assert c.get(f"{U}/writeup.docx?kind=results").status_code == 402 and c.get(f"{U}/writeup.docx?kind=full").status_code == 402
    _pro(store, "ada")
    t, d = _text(c.get(f"{U}/writeup.docx?kind=results").data)
    assert "Table 4.1: gender by satisfied" in t and "χ²" in t and "Objective 1" in t and "No result is linked to: Objective 2" in t and len(d.inline_shapes) == 1 and "Fingerprint" in t
    # own words, saved with their history
    r = c.post(f"{U}/writeup/background", json={"text": "First.\n\nSecond.", "revision": 0}).get_json()
    assert r["revision"] == 1 and c.post(f"{U}/writeup/background", json={"text": "x", "revision": 0}).status_code == 409
    c.post(f"{U}/writeup/background", json={"text": "Better.", "revision": 1})
    assert c.get(f"{U}/writeup/background/earlier").get_json()["versions"][0]["text"] == "First.\n\nSecond."
    assert c.post(f"{U}/writeup/nope", json={"text": "x", "revision": 2}).status_code == 404 and c.post(f"{U}/writeup/abstract", json={"text": "x" * 20001, "revision": 2}).status_code == 400
    t, _ = _text(c.get(f"{U}/writeup.docx?kind=full&style=vancouver").data)
    assert "Better." in t and "Chapter 5: Discussion" in t and "1. Okafor N." in t
    assert "1 of 11 sections" in _step(c, pid, "write")["note"]
    c.post(f"{U}/share", json={"email": "profeze@example.com"})
    assert prof.get(f"{U}/writeup").status_code == 200 and prof.post(f"{U}/writeup/background", json={"text": "x", "revision": 2}).status_code == 403 and prof.get(f"{U}/writeup/background/earlier").status_code == 403
    c.post(f"{U}/delete")
    for coll in ("research_runs", "research_writeups", "research_writeup_versions"):
        assert store.rec_find(coll, {"project": pid}) == []


def test_simulated_results_never_reach_the_writeup(env):
    app, store, _ = env
    c = _c(app, "ada")
    _pro(store, "ada")
    pid = c.post("/api/research/", json={"title": "Practice"}).get_json()["project"]["id"]
    U = f"/api/research/{pid}"
    d = c.post(f"{U}/simulate", json={"n": 80, "seed": 3, "variables": V}).get_json()["dataset"]
    r = c.post(f"{U}/datasets/{d['id']}/analyse", json={"tool": "correlation", "args": {"x": "Sleep", "y": "CGPA"}}).get_json()["run"]
    assert not r["in_report"] and c.post(f"{U}/runs/{r['id']}", json={"in_report": True}).status_code == 400
    store.rec_put("research_runs", r["id"], {"in_report": True}, merge=True)                      # even if the flag were forced
    for kind in ("results", "full", "methodology"):
        t, x = _text(c.get(f"{U}/writeup.docx?kind={kind}").data)
        assert "Pearson" not in t and "Practice data" not in t and not x.inline_shapes
    assert c.get(f"{U}/writeup").get_json()["practice_only"] is True
    assert "SIMULATED" in c.get(f"{U}/runs/{r['id']}/chart.png?save=1").headers["Content-Disposition"]


def test_existing_data_is_said_to_be_existing(env, lib):
    app, store, _ = env
    c = _c(app, "ada")
    pid = c.post("/api/research/", json={"title": "Parasites"}).get_json()["project"]["id"]
    U = f"/api/research/{pid}"
    c.post(f"{U}/details", json={"spec": {"design": "secondary", "source": "secondary"}, "version": 0})
    c.post(f"{U}/library", json={"doi": FIG["doi"], "file": "14579000"})
    t, _ = _text(c.get(f"{U}/writeup.docx?kind=methodology").data)
    assert "obtained from Figshare (Ezeh, 2021)" in t and "collected by others, not by the researcher" in t and "Licence".lower() in t.lower()


def test_new_account_deletion_covers_everything(env):
    from accounts import admin_users, staff
    app, store, _ = env
    c = _c(app, "ada")
    pid, did = _project(c)
    c.post(f"/api/research/{pid}/datasets/{did}/analyse", json={"tool": "frequencies", "args": {"col": "gender"}})
    c.post(f"/api/research/{pid}/writeup/problem", json={"text": "Because.", "revision": 0})
    admin_users.delete_user({"actor": "operator", "role": staff.SUPER_ADMIN, "uid": None}, "ada", "ada@example.com")
    for coll in ("research_runs", "research_writeups", "research_writeup_versions"):
        assert store.rec_find(coll, {"project": pid}) == []
