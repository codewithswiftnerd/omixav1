"""Seven reported problems in the Research area, one group of tests for each."""
import json
import re
from pathlib import Path

import pytest

from research import analysis, datasets, mapping, relevance, runs, spec, typed, writeup
from tests.test_research import SURVEY, _c, env  # noqa: F401
from tests.test_research_lifecycle import _all, _desk, _word, _write
from tests.test_workflows import _answer, _file, _form, _pro, _ws

ROOT = Path(__file__).resolve().parent.parent
SAN, MORT, WATER = "People using at least basic sanitation services (% of population)", "Mortality rate, under-5 (per 1,000 live births)", "People using at least basic drinking water services (% of population)"
WORLD = ("Country,Year,\"%s\",\"%s\",\"%s\",Mobile lines per 100 people\n" % (SAN, MORT, WATER) + "\n".join(
    f"Country {i},{2000 + i},{20.5 + i * 2.5},{120 - i * 3.5},{'' if i == 4 else 40.5 + i * 1.5},{60.5 + i * 1.7}" for i in range(21))).encode()


def _source(c, U, title, authors, year):
    r = c.post(f"{U}/sources", json={"typed": {"title": title, "authors": authors, "year": year, "container": "Sample Journal", "type": "article", "volume": "3", "pages": "1-9"}})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["source"]


def _start(env, **details):
    app, store, _ = env
    c = _c(app, "ada")
    _pro(store, "ada")
    pid = c.post("/api/research/", json={"title": "Sanitation and child health"}).get_json()["project"]["id"]
    U = f"/api/research/{pid}"
    if details:
        r = c.post(f"{U}/details", json={"version": _ws(c, pid)["version"], "spec": details})
        assert r.status_code == 200, r.get_json()
    return c, pid, U


def _refs(c, U, kind="full"):
    p = _desk(c, U, kind)[1]["References"]
    return [x["text"] for x in p["shown"]], p


# ---------------------------------------------------------------- 1. citations typed by hand

@pytest.mark.parametrize("text,want", [
    ("Sanitation matters (Gaffan et al., 2023).", ["Gaffan et al., 2023"]), ("Gaffan et al. (2023) found this.", ["Gaffan et al., 2023"]), ("As in Gaffan et al., 2023, it rose.", ["Gaffan et al., 2023"]),
    ("(Okafor & Bello, 2020)", ["Okafor & Bello, 2020"]), ("Okafor and Bello (2020) agree.", ["Okafor and Bello, 2020"]), ("(Okafor, 2020, p. 4)", ["Okafor, 2020"]), ("Okafor’s (2020) study", ["Okafor’s, 2020"]),
    ("(see Gaffan et al., 2023; Okafor & Bello, 2020; Jung, 2010a)", ["Gaffan et al., 2023", "Okafor & Bello, 2020", "Jung, 2010a"]), ("(Okafor, 2019, 2020)", ["Okafor, 2019", "Okafor, 2020"]),
    ("(World Health Organization, 2021)", ["World Health Organization, 2021"]), ("(van der Berg et al., 2018)", ["van der Berg et al., 2018"]), ("(Ọlá-Adébáyọ̀, 2022)", None),
    ("It rained in March 2020 and in May, 2021. In 2019 Lagos grew. n = N / (1 + N(e)²) with 1200 people.", []), ("Table 2015 and (since 2010)", []),
])
def test_typed_citations_are_read(text, want):
    got = [c["text"] for c in typed.find(text)]
    assert got == want if want is not None else len(got) == 1


def test_typed_et_al_reaches_the_reference_list_once(env):
    c, _, U = _start(env)
    g = _source(c, U, "Sanitation in Benin", "Gaffan, Nicolas\nKpozehouen, Alphonse\nDegbey, Cyriaque", 2023)
    _source(c, U, "Water and health", "Okafor, Ada\nBello, Musa", 2020)
    _source(c, U, "Never cited", "Unused, Ann", 2020)
    _write(c, U, "background", f"Access is low (Gaffan et al., 2023; Okafor & Bello, 2020). Gaffan et al. (2023) agree [@{g['key']}].")
    refs, part = _refs(c, U)
    assert len(refs) == 2 and sum("Gaffan" in r for r in refs) == 1 and any(r.startswith("Okafor") for r in refs) and not part["gaps"]
    t = _all(_word(c, U))
    assert t.count("Sanitation in Benin") == 1 and "Never cited" not in t and "(Gaffan et al., 2023; Okafor & Bello, 2020)" in t


@pytest.mark.parametrize("text", ["Access is low (Gaffan et al., 2023) [@KEY].", "Gaffan et al. (2023) say access is low [@KEY].", "As Gaffan et al., 2023 show, access is low [@KEY]."])
def test_et_al_typed_by_hand_is_enough_by_itself(env, text):
    c, _, U = _start(env)
    _source(c, U, "Sanitation in Benin", "Gaffan, Nicolas\nKpozehouen, Alphonse\nDegbey, Cyriaque", 2023)
    k = _source(c, U, "Something else", "Jung, Carl", 2010)["key"]
    _write(c, U, "background", text.replace("KEY", k))
    refs, _p = _refs(c, U)
    assert len(refs) == 2 and any(r.startswith("Gaffan") for r in refs)


def test_one_source_isnt_counted_for_another_authors_year(env):
    c, _, U = _start(env)
    _source(c, U, "First", "Okafor, Ada", 2020)
    _source(c, U, "Second", "Bello, Musa", 2020)
    _write(c, U, "background", "This is known (Bello, 2020). Okafor, who worked in the north, was not cited for (Musa, 2020).")
    refs, part = _refs(c, U)
    assert len(refs) == 1 and refs[0].startswith("Bello") and "“Musa, 2020” isn’t in your saved sources" in part["gaps"][0]


def test_two_that_fit_are_asked_about_and_the_answer_is_kept(env):
    c, pid, U = _start(env)
    a = _source(c, U, "Sanitation in Benin", "Gaffan, Nicolas\nOne, A\nTwo, B", 2023)
    b = _source(c, U, "Water in Togo", "Gaffan, Nicolas\nThree, C\nFour, D", 2023)
    _write(c, U, "background", "Access is low (Gaffan et al., 2023) [@%s]." % _source(c, U, "Other", "Jung, C", 2010)["key"])
    refs, part = _refs(c, U)
    x = part["by_hand"][0]
    assert len(refs) == 1 and part["state"] == "gaps" and x["chosen"] == "" and {o["key"] for o in x["options"]} == {a["key"], b["key"]}
    assert "To check: “Gaffan et al., 2023” fits 2" in _all(_word(c, U))
    assert c.post(f"{U}/writeup-cited", json={"key": x["key"], "source": "0" * 16}).status_code == 409
    assert c.post(f"{U}/writeup-cited", json={"key": x["key"], "source": b["key"]}).status_code == 200
    refs, part = _refs(c, U)
    assert len(refs) == 2 and any("Water in Togo" in r for r in refs) and not any("Benin" in r for r in refs) and not part["gaps"] and part["by_hand"][0]["chosen"] == b["key"]
    assert _desk(c, U)[1]["Introduction/Background"]["rev"] == 1                                    # their text wasn't touched
    other = _c(env[0], "bola")
    assert other.post(f"{U}/writeup-cited", json={"key": x["key"], "source": a["key"]}).status_code in (403, 404)


def test_none_that_fits_is_said_and_nothing_is_invented(env):
    c, _, U = _start(env)
    _write(c, U, "background", "Access is low (Nobody et al., 2021).")
    refs, part = _refs(c, U)                                                                        # even with no saved sources at all
    assert refs == [] and "“Nobody et al., 2021” isn’t in your saved sources" in part["gaps"][0]
    p = c.get(f"{U}/writeup-preview?kind=full&style=apa").get_json()
    assert [b["type"] for x in p["parts"] if x["id"] == "References" for b in x["blocks"]] == ["check"]


def test_long_text_is_read_quickly():
    import time
    t = time.time()
    typed.find("Ada and Bola of The North, " * 700)
    typed.find("A " * 10000)
    assert time.time() - t < 3


# ---------------------------------------------------------------- 2. the place, and how the sample size was reached

def test_place_and_sample_size_have_fields_and_clear_the_gaps(env):
    base = {"objectives": ["To describe sanitation"], "population": "Countries in West Africa", "location": "West Africa", "design": "secondary", "sample_size": 21}
    c, pid, U = _start(env, **base)
    parts = _desk(c, U)[1]
    assert parts["Methodology/Study area"]["gaps"] and "Explain how you arrived at this sample size." in parts["Methodology/Population and sample"]["gaps"]
    c.post(f"{U}/details", json={"version": _ws(c, pid)["version"], "spec": {**base, "area": "Sixteen countries on the Atlantic side of the continent", "sample_basis": "Every country-year with a published figure was used"}})
    for kind in ("proposal", "full"):
        parts = _desk(c, U, kind)[1]
        assert "Sixteen countries on the Atlantic side of the continent." in [x["text"] for x in parts["Methodology/Study area"]["shown"]] and not parts["Methodology/Study area"]["gaps"]
        shown = [x["text"] for x in parts["Methodology/Population and sample"]["shown"]]
        assert "Every country-year with a published figure was used." in shown and not any("arrived" in g for g in parts["Methodology/Population and sample"]["gaps"])
    assert _ws(c, pid)["spec"]["sample_basis"].startswith("Every country-year")
    js = (ROOT / "static/js/research-plan.js").read_text()
    assert "Describe the place" in js and "How you arrived at this number" in js


def test_new_fields_dont_flag_work_that_was_already_written(env):
    c, pid, U = _start(env, objectives=["To describe sanitation"], location="Lagos", sample_size=30)
    s = {k: v for k, v in spec.record(pid)["spec"].items() if k not in ("area", "sample_basis")}
    old = writeup._sum([s[k] for k in ("design", "source", "sampling", "population", "population_size", "sample_size", "location", "instruments", "collection", "criteria", "treatments", "searched")])
    assert writeup.standing({"title": "x"}, spec.record(pid)["spec"], [])["design"] == old


# ---------------------------------------------------------------- 3 and 4. numbers are described, and rows are records

def test_describe_gives_the_right_numbers():
    import pandas as pd
    r = analysis.run(pd.DataFrame({"x": ["1", "2", "3", "4", "10", "", "n/a", "lots"]}), "describe", {"col": "x"})
    assert dict(r["rows"]) == {"Count": 5, "Missing": 2, "Mean": "4.00", "Standard deviation": "3.54", "Median": "3", "Lowest": "1", "Highest": "10"}
    assert "1 value in this column isn’t a number" in r["warnings"][0] and r["reading"].startswith("5 records.")
    assert dict(analysis.run(pd.DataFrame({"y": ["2000", "2020"]}), "describe", {"col": "y"})["rows"])["Lowest"] == "2000"
    with pytest.raises(analysis.AnalysisError):
        analysis.run(pd.DataFrame({"x": ["a", "b"]}), "describe", {"col": "x"})


def test_describe_one_thing_from_choice_to_report(env):
    O = "To describe basic sanitation"
    c, pid, U = _start(env, objectives=[O], design="secondary", dv=[{"name": SAN, "kind": "numbers"}])
    did = _file(c, f"{U}/datasets", WORLD, "world.csv").get_json()["dataset"]["id"]
    ask = lambda col: c.post(f"{U}/datasets/{did}/suggest", json={"purpose": "describe", "main": col, "others": []}).get_json()      # noqa: E731
    x = ask(SAN)
    assert x["ready"] and x["tool"] == "describe" and x["free"]
    did2 = _file(c, f"{U}/datasets", SURVEY, "survey.csv").get_json()["dataset"]["id"]
    assert c.post(f"{U}/datasets/{did2}/suggest", json={"purpose": "describe", "main": "gender", "others": []}).get_json()["tool"] == "frequencies"
    run = c.post(f"{U}/datasets/{did}/analyse", json={"tool": x["tool"], "args": x["args"]}).get_json()["run"]
    assert dict(run["result"]["rows"])["Mean"] == "45.50" and dict(run["result"]["rows"])["Count"] == 21
    assert c.post(f"{U}/runs/{run['id']}", json={"objective": O}).get_json()["run"]["objective"] == O
    d = _word(c, U)
    t = _all(d)
    assert run["result"]["reading"] in t and f"Objective 1: {O}" in t and "descriptive statistics (mean" in t and "ANOVA" not in t
    assert any(row.cells[0].text == "Median" for tb in d.tables for row in tb.rows)


def test_rows_are_records_unless_a_questionnaire_collected_them(env):
    c, pid, U = _start(env, objectives=["To describe"], design="secondary")
    did = _file(c, f"{U}/datasets", SURVEY, "x.csv").get_json()["dataset"]["id"]
    for tool, args in (("frequencies", {"col": "gender"}), ("crosstab", {"row": "gender", "col": "satisfied"}), ("compare_groups", {"value": "score", "group": "level"}), ("correlation", {"x": "hours", "y": "score"}),
                       ("linear", {"outcome": "score", "predictors": ["hours"]}), ("logistic", {"outcome": "satisfied", "predictors": ["hours", "score"]}), ("reliability", {"items": ["hours", "score"]})):
        r = c.post(f"{U}/datasets/{did}/analyse", json={"tool": tool, "args": args}).get_json()["run"]["result"]
        assert not re.search(r"\b(people|person|everyone|nobody)\b", json.dumps(r, ensure_ascii=False), re.I), (tool, r)
    s = c.post(f"{U}/datasets/{did}/suggest", json={"purpose": "relate", "main": "satisfied", "others": ["gender"]}).get_json()
    assert not re.search(r"\b(people|person)\b", json.dumps(s, ensure_ascii=False), re.I)


def test_a_questionnaires_rows_are_still_people(env):
    import pandas as pd
    df = pd.DataFrame({"g": ["Yes"] * 12 + ["No"] * 9})
    assert analysis.run(df, "frequencies", {"col": "g"}, people=True)["reading"].startswith("21 people answered.")
    assert analysis.run(df, "frequencies", {"col": "g"})["reading"].startswith("21 records.")
    app, store, _ = env
    c, pid, U = _start(env)
    qid, qs, _l = _form(c)
    for i in range(12):
        _answer(app, store, "ada", qid, qs, ["Male", "Female"][i % 2], 5 + i % 3)
    did = c.post(f"{U}/datasets", json={"questionnaire": qid}).get_json()["dataset"]["id"]
    col = next(v["name"] for v in c.get(f"{U}/datasets/{did}/variables").get_json()["variables"] if "ender" in v["name"])
    assert c.post(f"{U}/datasets/{did}/analyse", json={"tool": "frequencies", "args": {"col": col}}).get_json()["run"]["result"]["reading"].startswith("12 people answered.")


def test_older_results_read_properly_and_stay_as_saved(env):
    c, pid, U = _start(env)
    did = _file(c, f"{U}/datasets", SURVEY, "x.csv").get_json()["dataset"]["id"]
    rid = c.post(f"{U}/datasets/{did}/analyse", json={"tool": "frequencies", "args": {"col": "gender"}}).get_json()["run"]["id"]
    store = env[1]
    x = json.loads(store.rec_get(runs.RUNS, rid)["result"])
    x["reading"], x["chart"]["x"] = "60 people answered. The most common answer was “people answered.” (30, 50%). 3 left it blank.", "Number of people"
    saved = json.dumps(x)
    store.rec_put(runs.RUNS, rid, {"result": saved}, merge=True)
    r = c.get(f"{U}/runs").get_json()["runs"][0]["result"]
    assert r["reading"] == "60 records. The most common answer was “people answered.” (30, 50%). 3 more had no value." and r["chart"]["x"] == "Number of records"
    assert store.rec_get(runs.RUNS, rid)["result"] == saved


# ---------------------------------------------------------------- 5. data table on a phone

def _table_page():
    css = "".join((ROOT / f"static/css/{f}.css").read_text() for f in ("app", "site", "inst", "research"))
    heads = ["Country", "Year", SAN, MORT, "Socioeconomic-development-indicator"]
    rows = "".join(f"<tr><td>Country {i}</td><td class='in-num'>{2000 + i}</td><td class='in-num'>{20 + i}.123456</td><td class='in-num'>{100 - i}</td><td>text</td></tr>" for i in range(6))
    one = lambda wrap, cls: f"<div class='{wrap}'><div class='in-table-wrap'><table class='in-table {cls}'><thead><tr>{''.join(f'<th>{h}</th>' for h in heads)}</tr></thead><tbody>{rows}</tbody></table></div></div>"      # noqa: E731
    return f"<meta name=viewport content='width=device-width'><style>{css}</style><main style='padding:16px'>{one('x', 'rl-peek')}{one('rw-paper', '')}</main>"


LOOK = """() => [...document.querySelectorAll('.in-table')].map(t => {
  const lines = el => { const r = document.createRange(); r.selectNodeContents(el); return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; };
  const hs = [...t.querySelectorAll('th')], text = hs.map(h => { const r = document.createRange(); r.selectNodeContents(h); return r.getBoundingClientRect(); });
  return { overlap: text.some((x, i) => i && x.left < text[i - 1].right - .5), spill: hs.some(h => h.scrollWidth > h.clientWidth + 1), broken: [...t.querySelectorAll('.in-num')].some(d => lines(d) > 1),
           narrow: Math.min(...hs.map(h => h.offsetWidth)), scrolls: t.parentElement.scrollWidth > t.parentElement.clientWidth, page: document.documentElement.scrollWidth <= innerWidth }; })"""


@pytest.mark.parametrize("width", [360, 390, 540])
def test_data_table_on_a_phone(width):
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:
            pytest.skip("no browser here")
        g = b.new_page(viewport={"width": width, "height": 800})
        g.set_content(_table_page())
        for t in g.evaluate(LOOK):
            assert not t["overlap"] and not t["spill"] and not t["broken"] and t["narrow"] >= 72 and t["page"] and (t["scrolls"] or width == 540), (width, t)
        b.close()


# ---------------------------------------------------------------- 6. the word that was really found

def test_match_label_says_what_is_in_the_paper():
    ideas = relevance.concepts("cgpa and sleep")
    paper = lambda t, a="": relevance.judge({"title": t, "abstract": a}, ideas)       # noqa: E731
    assert paper("Sleep and grade point average")["has"] == ["grade point average", "sleep"]
    assert paper("Sleep and CGPA")["has"] == ["cgpa", "sleep"]
    assert paper("Sleep and academic performance", "We used CGPA.")["has"] == ["cgpa", "sleep"]              # it does say cgpa, further down
    assert paper("Sleep in adults")["lacks"] == ["cgpa"]


# ---------------------------------------------------------------- 7. guided analysis fills in the columns

def _match(c, U, did):
    return c.get(f"{U}/datasets/{did}/match").get_json()


def test_long_names_with_brackets_commas_and_percent_signs_match_exactly():
    cols = ["Country", "Year", SAN, WATER, MORT, "Growth", "Growth (%)"]
    assert all(datasets.match(n, cols) == n for n in cols)


def test_columns_fill_in_when_the_objective_uses_other_words(env):
    objs = ["To find out whether basic sanitation goes with child deaths", "To see if drinking water goes with child deaths", f"To describe {MORT}"]
    c, pid, U = _start(env, objectives=objs, design="secondary", iv=[{"name": SAN, "kind": "numbers"}, {"name": WATER, "kind": "numbers"}], dv=[{"name": MORT, "kind": "numbers"}])
    did = _file(c, f"{U}/datasets", WORLD, "world.csv").get_json()["dataset"]["id"]
    o = _match(c, U, did)["objectives"]
    assert o[0]["vars"] == [] and o[0]["fill"] == [MORT, SAN] and o[1]["fill"] == [MORT, WATER]              # nothing was named in full, so these used to be blank
    assert o[2]["fill"][0] == MORT
    c.post(f"{U}/datasets/{did}/match", json={"aims": [{"objective": objs[0], "vars": [WATER]}]})
    assert _match(c, U, did)["objectives"][0]["fill"] == [WATER]                                             # what the owner says comes first


def test_only_exact_names_are_filled_in_from_the_design(env):
    c, pid, U = _start(env, objectives=["To look at child health"], design="secondary", iv=[{"name": "basic sanitation services", "kind": "numbers"}], dv=[{"name": MORT, "kind": "numbers"}])
    did = _file(c, f"{U}/datasets", WORLD, "world.csv").get_json()["dataset"]["id"]
    assert _match(c, U, did)["objectives"][0]["fill"] == [MORT]


def test_a_measure_per_100_people_isnt_taken_for_a_phone_number():
    import pandas as pd
    from protools.describe import describe_column
    assert describe_column("Mobile lines per 100 people", pd.Series([f"{60.5 + i * 1.7:.1f}" for i in range(21)])).kind == "numeric"
    assert describe_column("Mobile", pd.Series([f"0803{i:07d}" for i in range(30)])).kind == "identifier"
