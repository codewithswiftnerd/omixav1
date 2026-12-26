"""One project from its first idea to the Word file, then the ways each new part can go wrong."""
import io
import re
import time
from types import SimpleNamespace

import pytest
from docx import Document

from research import history, prose, relevance, scholar, spec, writeup
from tests.test_research import SURVEY, _c, _project, env  # noqa: F401
from tests.test_research_sources import CR_JUNG, CR_SLEEP, net  # noqa: F401
from tests.test_workflows import STUDY, _file, _pro, _ws


def _desk(c, U, kind="full", style="apa"):
    d = c.get(f"{U}/writeup-desk?kind={kind}&style={style}").get_json()
    return d, {p["id"]: p for p in d["parts"]}


def _write(c, U, key, text, base=0, **kw):
    return c.post(f"{U}/writeup/{key}", json={"text": text, "base": base, **kw})


def _word(c, U, q="kind=full"):
    r = c.get(f"{U}/writeup.docx?{q}")
    assert r.status_code == 200, r.get_json()
    return Document(io.BytesIO(r.data))


def _all(d):
    return "\n".join(p.text for p in d.paragraphs)


# ---------------------------------------------------------------- the whole thing

def test_from_idea_to_word_file_and_back(env, net):
    app, store, _ = env
    c = _c(app, "ada")
    _pro(store, "ada")
    pid = c.post("/api/research/", json={"title": "Study habits and scores", "spec": {"objectives": STUDY["objectives"][:2]}}).get_json()["project"]["id"]
    U = f"/api/research/{pid}"
    r = c.post(f"{U}/details", json={"version": 1, "spec": {**STUDY, "objectives": STUDY["objectives"][:2], "questions": ["Do scores differ by gender?", "How long do students study?"], "aim": "To see what goes with good scores",
                                                         "collection": "Paper questionnaires given out in March", "instruments": "A 20-item questionnaire tested on 15 students", "criteria": "Full-time students only"}})
    assert r.status_code == 200
    c.post(f"{U}/plan/approve", json={"version": 2})
    found = c.get(f"{U}/search?q=sleep+academic+performance").get_json()
    assert found["results"][0]["doi"] == CR_SLEEP["DOI"] and found["results"][0]["match"]["close"]
    for d in (CR_SLEEP["DOI"], CR_JUNG["DOI"]):
        assert c.post(f"{U}/sources", json={"doi": d}).status_code == 201
    src = {s["doi"]: s for s in c.get(f"{U}/sources").get_json()["sources"]}
    zhu, jung = src[CR_SLEEP["DOI"].lower()], src[CR_JUNG["DOI"]]
    c.post(f"{U}/sources/{zhu['id']}", json={"read": "full", "findings": "Poor sleep went with lower scores", "objective": STUDY["objectives"][0], "theme": "Sleep"})
    did = _file(c, f"{U}/datasets", SURVEY, "survey.csv").get_json()["dataset"]["id"]
    job = c.post(f"{U}/datasets/{did}/clean").get_json()["job_id"]
    c.post(f"/api/process/{job}", json={})
    d = c.post(f"{U}/datasets", json={"job": job}).get_json()["dataset"]
    assert d["version"] == 2
    run = c.post(f"{U}/datasets/{did}/analyse", json={"tool": "compare_groups", "args": {"value": "score", "group": "gender"}}).get_json()["run"]
    assert {k: run[k] for k in ("dataset", "version", "tool", "args")} == {"dataset": did, "version": 2, "tool": "compare_groups", "args": {"value": "score", "group": "gender"}} and run["ran_at"] and run["engine"]["scipy"]
    c.post(f"{U}/runs/{run['id']}", json={"objective": STUDY["objectives"][0]})

    d, parts = _desk(c, U)
    assert parts["Introduction/Background"]["state"] == "empty" and parts["Methodology/Study design"]["mode"] == "filled" and parts["Introduction/Aim of the study"]["shown"][0]["text"] == "To see what goes with good scores."
    m = c.get(f"{U}/writeup/discussion/materials").get_json()["materials"]
    result = next(x for x in m if x["from"] == "analyse")
    paper = next(x for x in m if x["from"] == "sources")
    assert prose.plain(result["text"]) == run["result"]["reading"] and paper["text"] == f"Poor sleep went with lower scores [@{zhu['key']}]."
    text = f"### What it means\n\n**Scores** were compared by *gender*. {result['text']}\n\n- First point\n- Second point\n\nThis fits earlier work [@{zhu['key']}][@{jung['key']}]."
    assert _write(c, U, "discussion", text).get_json()["rev"] == 1
    _write(c, U, "background", f"Sleep matters [@{jung['key']}].")
    w = _word(c, U)
    t = _all(w)
    assert run["result"]["reading"] in t and "(Jung, 2010; Zhu, 2025)" in t.replace("(Zhu, 2025; Jung, 2010)", "(Jung, 2010; Zhu, 2025)") and "[@" not in t and "**" not in t
    assert any(p.style.name == "Heading 3" and p.text == "What it means" for p in w.paragraphs) and [p.text for p in w.paragraphs if p.style.name == "List Bullet"][-2:] == ["First point", "Second point"]
    bold = next(r for p in w.paragraphs for r in p.runs if r.text == "Scores")
    assert bold.bold and next(r for p in w.paragraphs for r in p.runs if r.text == "gender").italic
    for x in ("Paper questionnaires given out in March.", "A 20-item questionnaire tested on 15 students.", "Full-time students only.", "To see what goes with good scores."):
        assert t.count(x) == 1
    assert "Instruments and procedure" in t and "Sleep saves energy" not in t
    # nothing depends on this browser: a fresh sign-in sees all of it
    c2 = _c(app, "ada")
    d2, parts2 = _desk(c2, U)
    assert parts2["Discussion"]["text"] == text and d2["words"] == _desk(c, U)[0]["words"]
    assert [f["done"] for f in _ws(c2, pid)["facts"]][0] and "2 sources saved, 1 read" in str(_ws(c2, pid)["facts"])
    kinds = [e["kind"] for e in _ws(c2, pid)["history"]]
    assert {"created", "details", "approved", "source", "dataset", "analysis", "writeup", "export"} <= set(kinds)


# ---------------------------------------------------------------- finding papers

def test_ranking_prefers_papers_about_every_idea():
    q = "Mosquitoes Emergence"
    ideas = relevance.concepts(q)
    rec = lambda t, a="": {**scholar.blank(), "title": t, "abstract": a}                         # noqa: E731
    rows = [rec("Mosquito control in Lagos"), rec("The emergence of leadership in teams"), rec("Emergence of mosquito-borne viruses", "A new disease outbreak"), rec("Water temperature and adult emergence of Aedes aegypti", "Larvae and pupae were reared")]
    out = relevance.order(rows, ideas)
    assert out[0]["title"].startswith("Water temperature") and [r["match"]["close"] for r in out] == [True, True, False, False] and out[2]["match"]["lacks"] == ["emergence"]
    out = relevance.order(rows, ideas, relevance.pick("emergence:0"))
    assert [r["match"]["close"] for r in out] == [True, False, False, False]
    assert relevance.senses(q, ideas)["options"][0].startswith("Adult insects") and relevance.senses("adult mosquito emergence from pupae", relevance.concepts("adult mosquito emergence from pupae")) is None
    assert relevance.pick("emergence:9") is None and relevance.pick("'; drop") is None and relevance.pick("") is None
    assert [c["label"] for c in relevance.concepts("Effect of sleep on CGPA among undergraduates in University of Port Harcourt")] == ["sleep", "cgpa", "undergraduates"]
    assert relevance.concepts("") == [] and [c["label"] for c in relevance.concepts("effect of the")] == ["effect"]
    assert relevance.order(rows, [])[0]["title"] == rows[0]["title"]                              # nothing to go on: the databases' own order


def test_search_asks_each_database_for_every_idea(net):
    calls, _ = net
    r = scholar.search("Mosquitoes Emergence")
    from urllib.parse import unquote
    pub = next(p["term"] for u, p in calls if "esearch" in u)
    doaj = next(unquote(u) for u, _ in calls if "doaj" in u)
    assert '"mosquitoes"[tiab] OR "mosquito"[tiab]' in pub and ") AND (" in pub and '"eclosion"' in doaj
    assert r["ask"]["word"] == "emergence" and {"label": "mosquitoes"} .items() <= r["ideas"][0].items()
    calls.clear()
    r = scholar.search("sleep", author="Jung", journal="Journal of Physiology")
    assert [x["doi"] for x in r["results"]] == [CR_JUNG["DOI"]]
    assert next(p for u, p in calls if u.endswith("/works"))["query.author"] == "Jung" and "Jung[au]" in next(p["term"] for u, p in calls if "esearch" in u)
    calls.clear()
    scholar.search('sleep" OR bibjson.x:(1', author='a"b[au] OR x')                                # their search languages can't be reached from the box
    assert '""' not in unquote(next(u for u, _ in calls if "doaj" in u)) and "bibjson.x" not in unquote(next(u for u, _ in calls if "doaj" in u))
    assert scholar.search("", author="Jung")["results"]
    with pytest.raises(scholar.ScholarError):
        scholar.search("a")


def test_free_copies_and_abstracts_from_open_journals(env, net):
    app, _, _ = env
    c = _c(app, "ada")
    pid, _d = _project(c)
    r = c.get(f"/api/research/{pid}/search?q=study+habits+sleep").get_json()
    x = next(x for x in r["results"] if x["title"].startswith("Study habits"))
    assert x["free_url"].endswith(".pdf") and x["authors"][0] == {"family": "Kaushik", "given": "Navneet Kumar"} and x["pages"] == "14-17" and x["abstract"]


def test_the_same_paper_isnt_saved_twice(env, net):
    app, _, _ = env
    c = _c(app, "ada")
    pid, _d = _project(c)
    U = f"/api/research/{pid}/sources"
    mine = {"title": "Energy Expenditure During Sleep", "authors": "Jung, C", "year": "2010", "type": "article"}
    s = c.post(U, json={"typed": mine}).get_json()["source"]
    c.post(f"{U}/{s['id']}", json={"notes": "Useful"})
    again = c.post(U, json={"typed": {**mine, "title": "Energy expenditure during sleep.", "year": "2011"}})
    assert again.status_code == 409 and "looks the same" in again.get_json()["error"]
    assert c.post(U, json={"typed": {**mine, "year": "2011"}, "anyway": True}).status_code == 201
    c.post(f"{U}/{c.get(U).get_json()['sources'][1]['id']}/remove")
    got = c.post(U, json={"doi": CR_JUNG["DOI"]})                                                 # the registered record fills in the typed one
    have = c.get(U).get_json()["sources"]
    assert got.status_code == 201 and len(have) == 1 and have[0]["checked"] == "Crossref" and have[0]["notes"] == "Useful" and have[0]["key"] == s["key"]
    assert c.post(U, json={"doi": CR_JUNG["DOI"]}).status_code == 409


# ---------------------------------------------------------------- writing

def test_formatting_survives_and_stray_marks_are_just_text():
    assert prose.runs("a **b *c*** d") == [("a ", False, False), ("b ", True, False), ("c", True, True), (" d", False, False)]
    assert prose.runs("5 * 3 = 15") == [("5 * 3 = 15", False, False)] and prose.runs(r"2 \* 3 \* 4") == [("2 * 3 * 4", False, False)]
    assert prose.plain(prose.esc("p* and **q** \\ r")) == "p* and **q** \\ r"
    assert prose.lines("### Head\n- one\n2. two\nplain\n- ") == [("h3", "Head"), ("bullet", "one"), ("number", "two", "2"), ("p", "plain"), ("p", "-")]
    a, b = "a" * 16, "b" * 16
    assert prose.with_citations(f"x [@{a}][@{b}] y [@{a}]", {a: "(A, 2020)", b: "(B, 2021)"}) == "x (A, 2020; B, 2021) y (A, 2020)"
    assert prose.with_citations(f"[@{a}], [@{b}]", {a: "(1)", b: "(2)"}) == "(1, 2)" and "source removed" in prose.with_citations(f"[@{a}]", {})
    assert prose.count(f"### One two\n\n- three [@{a}]") == 3


def test_autosave_keeps_versions_worth_keeping_and_never_mixes_tabs(env, monkeypatch):
    app, store, _ = env
    c = _c(app, "ada")
    pid, _d = _project(c)
    U = f"/api/research/{pid}"
    now = [1_800_000_000.0]
    monkeypatch.setattr(writeup, "time", SimpleNamespace(time=lambda: now[0], strftime=time.strftime, gmtime=time.gmtime))
    rev = 0
    for i in range(6):                                                                            # typing: one earlier version, not six
        r = _write(c, U, "background", "word " * (20 + i), rev, auto=True)
        rev = r.get_json()["rev"]
        now[0] += 5
    assert rev == 6 and len(c.get(f"{U}/writeup/background/earlier").get_json()["versions"]) == 1
    _write(c, U, "background", "oops", rev, auto=True)                                            # a big cut is always kept
    assert c.get(f"{U}/writeup/background/earlier").get_json()["versions"][0]["words"] == 25
    assert _write(c, U, "problem", "Another tab, another section", 0, auto=True).status_code == 200
    r = _write(c, U, "background", "from an old tab", rev, auto=True)
    assert r.status_code == 409 and _desk(c, U)[1]["Introduction/Background"]["text"] == "oops"
    assert _write(c, U, "background", "x", "7").status_code == 409 and _write(c, U, "nope", "x").status_code == 404 and _write(c, U, "p_nope", "x").status_code == 404
    said = [e for e in _ws(c, pid)["history"] if e["text"].startswith("Background")]
    assert len(said) == 1 and said[0]["change"] == [{"what": "Words", "from": "0", "to": "20"}]
    now[0] += 3600
    _write(c, U, "background", "one two three", rev + 1, auto=True)
    assert [e for e in _ws(c, pid)["history"] if e["text"] == "Background revised"][0]["change"][0]["to"] == "3"
    for i in range(40):
        rev = _desk(c, U)[1]["Introduction/Background"]["rev"]
        _write(c, U, "background", f"by hand {i}", rev)
    assert len(store.rec_find("research_writeup_versions", {"project": pid, "key": "background"}, limit=500)) == writeup.KEEP_EARLIER
    assert _write(_c(app, "mallory"), U, "background", "x", 0).status_code == 404


def test_sections_say_when_what_theyre_based_on_changed(env):
    app, store, _ = env
    c = _c(app, "ada")
    pid, did = _project(c)
    U = f"/api/research/{pid}"
    c.post(f"{U}/details", json={"spec": STUDY, "version": 0})
    _write(c, U, "discussion", "Nothing yet.")
    _write(c, U, "methods_extra", "We asked them.")
    look = lambda: [a for a in _ws(c, pid)["attention"] if a["kind"] == "writing"]                # noqa: E731
    assert not look()
    c.post(f"{U}/datasets/{did}/analyse", json={"tool": "crosstab", "args": {"row": "gender", "col": "satisfied"}})
    p = _desk(c, U)[1]
    assert p["Discussion"]["why"] == ["Your results changed after you wrote this."] and p["Methodology/Instruments and procedure"]["why"] == [] and "Discussion" in look()[0]["text"]
    c.post(f"{U}/details", json={"spec": {**STUDY, "sample_size": 80}, "version": 1})
    assert _desk(c, U)[1]["Methodology/Instruments and procedure"]["state"] == "review"
    for k in ("discussion", "methods_extra"):
        c.post(f"{U}/writeup/{k}/mark", json={"still_fits": True})
    assert not look() and _desk(c, U)[1]["Discussion"]["text"] == "Nothing yet."                  # said so, changed nothing
    c.post(f"{U}/writeup/discussion/mark", json={"finished": True})
    assert _desk(c, U)[1]["Discussion"]["state"] == "finished"
    assert c.post(f"{U}/writeup/abstract/mark", json={"finished": True}).status_code == 400
    # text from before this was tracked isn't flagged
    store.rec_put("research_writeups", pid, {**store.rec_get("research_writeups", pid), "based": {}})
    c.post(f"{U}/details", json={"spec": {**STUDY, "sample_size": 90}, "version": 2})
    assert not look()


def test_filled_in_parts_can_be_reworded_and_never_change_silently(env):
    app, store, _ = env
    _pro(store, "ada")
    c = _c(app, "ada")
    pid, did = _project(c)
    U = f"/api/research/{pid}"
    c.post(f"{U}/details", json={"spec": STUDY, "version": 0})
    p = _desk(c, U, "proposal")[1]["Methodology/Population and sample"]
    assert p["mode"] == "filled" and p["key"] == "p_population" and "numbering" not in p["start"] and p["start"].startswith("The study population is students.")
    _write(c, U, "p_population", "We will ask sixty students.\n\nThey will be picked by ballot.")
    t = _all(_word(c, U, "kind=proposal"))
    assert "We will ask sixty students." in t and "The study population is" not in t
    assert "The study population is students." in _all(_word(c, U))                                # the report has its own wording
    c.post(f"{U}/details", json={"spec": {**STUDY, "population": "Nurses"}, "version": 1})
    p = _desk(c, U, "proposal")[1]["Methodology/Population and sample"]
    assert p["state"] == "review" and "sixty students" in p["text"] and "sixty" in _all(_word(c, U, "kind=proposal"))
    _write(c, U, "p_population", "", p["rev"])
    p = _desk(c, U, "proposal")[1]["Methodology/Population and sample"]
    assert p["text"] == "" and "nurses" in p["shown"][0]["text"].lower() and len(c.get(f"{U}/writeup/p_population/earlier").get_json()["versions"]) == 1
    assert _desk(c, U)[1].get("Results/Findings", {"mode": "fixed"})["mode"] == "fixed"            # numbers can't be typed over


def test_references_follow_the_text(env, net):
    app, store, _ = env
    _pro(store, "ada")
    c = _c(app, "ada")
    pid, _d = _project(c)
    U = f"/api/research/{pid}"
    keys = [c.post(f"{U}/sources", json={"doi": d}).get_json()["source"]["key"] for d in (CR_SLEEP["DOI"], CR_JUNG["DOI"])]
    refs = lambda q="kind=proposal": [p.text for p in _word(c, U, q).paragraphs if "https://doi.org" in p.text or re.match(r"\d\. ", p.text)]      # noqa: E731
    assert len(refs()) == 2                                                                       # nothing cited yet: every saved source, as before
    _write(c, U, "background", f"First [@{keys[1]}].")
    assert len(refs()) == 1 and "Jung" in refs()[0] and len(refs("kind=proposal&all=1")) == 2
    assert c.get(f"{U}/writeup-preview?kind=proposal").get_json()["left_out"] == 1
    _write(c, U, "problem", "As shown (Zhu, 2025), it matters.")                                  # typed by hand still counts
    assert len(refs()) == 2
    _write(c, U, "problem", f"Then [@{keys[0]}] and [@{keys[1]}].", 1)
    v = refs("kind=proposal&style=vancouver")
    assert v[0].startswith("1. Jung") and v[1].startswith("2. Zhu")                               # numbered as they first appear
    sid = c.get(f"{U}/sources").get_json()["sources"][0]["id"]
    c.post(f"{U}/sources/{sid}/remove")
    assert "source removed" in _all(_word(c, U, "kind=proposal"))


# ---------------------------------------------------------------- study design and history

def test_rewording_an_objective_keeps_its_links(env):
    app, _, _ = env
    c = _c(app, "ada")
    pid, did = _project(c)
    U = f"/api/research/{pid}"
    c.post(f"{U}/details", json={"spec": STUDY, "version": 0})
    run = c.post(f"{U}/datasets/{did}/analyse", json={"tool": "crosstab", "args": {"row": "gender", "col": "satisfied"}}).get_json()["run"]
    c.post(f"{U}/runs/{run['id']}", json={"objective": STUDY["objectives"][0]})
    new = ["To compare the score by gender", *STUDY["objectives"][1:]]
    c.post(f"{U}/details", json={"spec": {**STUDY, "objectives": new}, "version": 1})
    assert c.get(f"{U}/runs").get_json()["runs"][0]["objective"] == new[0]
    e = next(e for e in _ws(c, pid)["history"] if e["text"].startswith("Study design changed"))
    assert e["change"] == [{"what": "Objectives", "from": "; ".join(STUDY["objectives"]), "to": "; ".join(new)}]
    c.post(f"{U}/details", json={"spec": {**STUDY, "objectives": ["Something else entirely", *new[1:]]}, "version": 2})
    assert c.get(f"{U}/runs").get_json()["runs"][0]["objective"] == new[0]                        # a different objective: the link isn't guessed
    assert any(a["kind"] == "objective" for a in _ws(c, pid)["attention"])


def test_fields_follow_the_kind_of_study_and_old_projects_still_open(env):
    app, store, _ = env
    c = _c(app, "ada")
    pid, _d = _project(c)
    old = {k: v for k, v in spec.clean(STUDY).items() if k not in ("aim", "collection", "instruments", "criteria", "treatments", "searched")}
    store.rec_put("research_specs", pid, {"project": pid, "owner": "ada", "version": 4, "spec": old})
    w = _ws(c, pid)
    assert w["spec"]["instruments"] == "" and w["options"]["parts"]["review"] == ["searched", "criteria"]
    U = f"/api/research/{pid}"
    c.post(f"{U}/details", json={"version": 4, "spec": {**STUDY, "design": "review", "searched": "PubMed and DOAJ in June", "criteria": "English only"}})
    t = _all(_word(c, U, "kind=proposal"))
    assert "PubMed and DOAJ in June." in t and "Search and selection" in t and "Population and sample" not in t
    c.post(f"{U}/details", json={"version": 5, "spec": {**STUDY, "design": "experiment", "treatments": "Control and three doses"}})
    assert "Control and three doses." in _all(_word(c, U, "kind=proposal"))


def test_history_records_downloads_and_never_holds_answers(env):
    app, store, _ = env
    c = _c(app, "ada")
    pid, did = _project(c)
    U = f"/api/research/{pid}"
    _file(c, f"{U}/datasets/{did}/versions", SURVEY + b"\nMale,200,5,77,No\n")
    _word(c, U, "kind=proposal")
    c.get(f"{U}/datasets/{did}/download")
    ev = _ws(c, pid)["history"]
    assert "Proposal downloaded in Word" in [e["text"] for e in ev] and any(e["text"].startswith("Data downloaded") for e in ev)
    v = next(e for e in ev if "version 2 added" in e["text"])
    assert v["change"][0]["what"] == "Rows" and int(v["change"][0]["to"]) == int(v["change"][0]["from"]) + 1
    assert "77" not in str([e["change"] for e in ev]) and history.diff("x", "a" * 999, None) == {"what": "x", "from": "a" * 300, "to": ""}
