"""Journal search, saved sources and references. The network is replaced by answers shaped like the real services' ones
(Crossref, OpenAlex and DataCite copied from live responses; PubMed from its published format)."""
import io
import json

import pytest

from config import Config
from research import cite, scholar
from tests.test_research import _c, _project, env  # noqa: F401

CR_SLEEP = {"DOI": "10.5220/0014109600004942", "title": ["The Relationship Between Sleep Quality, Sleep Duration and Students' Academic Performance"],
            "author": [{"given": "Hengyu", "family": "Zhu", "sequence": "first", "affiliation": []}],
            "container-title": ["Proceedings of the 2nd International Conference on Applied Psychology and Marketing Management"],
            "issued": {"date-parts": [[2025]]}, "published-print": {"date-parts": [[2025]]}, "page": "153-158",
            "publisher": "SCITEPRESS - Science and Technology Publications", "type": "proceedings-article", "URL": "https://doi.org/10.5220/0014109600004942"}
CR_RETRACTED = {"DOI": "10.1016/s0140-6736(97)11096-0", "title": ["RETRACTED: Ileal-lymphoid-nodular hyperplasia, non-specific colitis, and pervasive developmental disorder in children"],
                "author": [{"given": "AJ", "family": "Wakefield"}, {"given": "SH", "family": "Murch"}], "container-title": ["The Lancet"], "volume": "351", "issue": "9103",
                "page": "637-641", "issued": {"date-parts": [[1998, 2]]}, "type": "journal-article",
                "updated-by": [{"DOI": "10.1016/s0140-6736(04)15715-2", "type": "correction"}, {"DOI": "10.1016/s0140-6736(10)60175-4", "type": "retraction"}]}
CR_JUNG = {"DOI": "10.1113/jphysiol.2010.197517", "title": ["Energy expenditure during sleep"], "author": [{"given": "Christopher M.", "family": "Jung"}],
           "container-title": ["The Journal of Physiology"], "volume": "589", "issue": "1", "page": "235-244", "issued": {"date-parts": [[2010, 12, 23]]}, "type": "journal-article",
           "abstract": "<jats:title>Abstract</jats:title><jats:p>Sleep &amp;lt;script&amp;gt;alert(1)&amp;lt;/script&amp;gt; saves energy.</jats:p>"}
OA_JUNG = {"id": "https://openalex.org/W2117374280", "doi": "https://doi.org/10.1113/jphysiol.2010.197517", "title": "Energy expenditure during sleep", "publication_year": 2010, "type": "article",
           "authorships": [{"author": {"display_name": "Christopher M. Jung"}}], "primary_location": {"landing_page_url": "https://doi.org/10.1113/jphysiol.2010.197517", "source": {"display_name": "The Journal of Physiology"}},
           "best_oa_location": {"landing_page_url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC3039272/", "pdf_url": None}, "biblio": {"volume": "589", "issue": "1", "first_page": "235", "last_page": "244"},
           "is_retracted": False, "abstract_inverted_index": {"Sleep": [0], "has": [1, 3], "been": [2]}, "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/21059762"}}
DC = {"id": "10.34857/wyqes420", "attributes": {"doi": "10.34857/wyqes420", "titles": [{"title": "Agriculture, nutrition and health mobile phone messages"}],
      "creators": [{"nameType": "Personal", "familyName": "CABI", "name": "CABI"}], "publisher": "CABI", "publicationYear": 2026, "types": {"resourceTypeGeneral": "Dataset"},
      "url": "https://datarepository.cabi.org/x", "descriptions": [{"descriptionType": "Other", "description": "This dataset contains 22,367 messages"}], "rightsList": [{"rightsIdentifier": "cc-by"}]}}
DOAJ = {"bibjson": {"title": "Study habits and sleep among undergraduates", "identifier": [{"id": "10.7860/JCDR/2023/64446.18730", "type": "doi"}, {"id": "2249-782X", "type": "pissn"}], "year": "2023", "start_page": "14", "end_page": "17",
        "journal": {"title": "Journal of Clinical and Diagnostic Research", "volume": "17", "number": "11", "publisher": "JCDR"}, "author": [{"name": "Navneet Kumar Kaushik"}, {"name": "Swati Mishra"}],
        "link": [{"type": "fulltext", "url": "https://www.jcdr.net/articles/PDF/18730/64446.pdf"}], "abstract": "Introduction: Students sleep."}}
PM = """<?xml version="1.0"?><!DOCTYPE PubmedArticleSet PUBLIC "-//NLM//DTD PubMedArticle, 1st January 2025//EN" "https://dtd.nlm.nih.gov/ncbi/pubmed/out/pubmed_250101.dtd">
<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID Version="1">21059762</PMID><Article><Journal><JournalIssue><Volume>589</Volume><Issue>Pt 1</Issue><PubDate><MedlineDate>2010 Dec-2011 Jan</MedlineDate></PubDate></JournalIssue>
<Title>The Journal of physiology</Title></Journal><ArticleTitle>Energy expenditure during <i>sleep</i>.</ArticleTitle><Pagination><MedlinePgn>235-44</MedlinePgn></Pagination>
<Abstract><AbstractText Label="METHODS">Seven adults.</AbstractText><AbstractText Label="RESULTS">Energy fell.</AbstractText></Abstract>
<AuthorList><Author><LastName>Jung</LastName><ForeName>Christopher M</ForeName><Initials>CM</Initials></Author><Author><CollectiveName>Sleep Group</CollectiveName></Author></AuthorList>
<PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList></Article></MedlineCitation>
<PubmedData><ArticleIdList><ArticleId IdType="pubmed">21059762</ArticleId><ArticleId IdType="doi">10.1113/jphysiol.2010.197517</ArticleId><ArticleId IdType="pmc">PMC3039272</ArticleId></ArticleIdList>
<ReferenceList><Reference><ArticleIdList><ArticleId IdType="doi">10.9999/someone.else</ArticleId></ArticleIdList></Reference></ReferenceList></PubmedData></PubmedArticle></PubmedArticleSet>"""


class Reply:
    def __init__(self, body, status=200):
        self.status_code, self.content = status, body.encode() if isinstance(body, str) else json.dumps(body).encode()

    def json(self):
        return json.loads(self.content)


@pytest.fixture
def net(monkeypatch):
    calls, down = [], set()
    works = {w["DOI"].lower(): w for w in (CR_SLEEP, CR_RETRACTED, CR_JUNG)}

    def get(url, params=None, **kw):
        assert kw["allow_redirects"] is False and kw["timeout"]
        calls.append((url, params))
        from urllib.parse import unquote, urlsplit
        host, path = urlsplit(url).netloc, unquote(urlsplit(url).path)
        assert host in ("api.crossref.org", "eutils.ncbi.nlm.nih.gov", "api.openalex.org", "api.datacite.org", "doaj.org", "zenodo.org", "dataverse.harvard.edu")
        if host in down:
            return Reply("busy", 503)
        if host == "api.crossref.org":
            if path == "/works":
                return Reply({"message": {"items": [CR_SLEEP, CR_JUNG, CR_RETRACTED, {"type": "journal", "title": ["x"]}]}})
            w = works.get(path[len("/works/"):])
            return Reply({"message": w}) if w else Reply("no", 404)
        if host == "api.datacite.org":
            if path == "/dois":
                return Reply({"data": [DC]})
            return Reply({"data": DC}) if path.endswith("wyqes420") else Reply("no", 404)
        if host == "zenodo.org":
            return Reply({"hits": {"total": 1, "hits": [ZENODO]}})
        if host == "dataverse.harvard.edu":
            return Reply({"status": "OK", "data": {"items": [DATAVERSE]}})
        if host == "doaj.org":
            return Reply({"total": 1, "results": [DOAJ]})
        if "esearch" in path:
            return Reply({"esearchresult": {"idlist": ["21059762"]}})
        if "efetch" in path:
            return Reply(PM)
        return Reply(OA_JUNG if "/doi:" in path else {"results": [OA_JUNG]})
    monkeypatch.setattr(scholar.requests, "get", get)
    monkeypatch.setattr(scholar, "_mem", {})
    monkeypatch.setattr(Config, "OPENALEX_KEY", "")
    monkeypatch.setattr("utils.security.check_limit", lambda *a, **k: (True, 0))
    return calls, down


def test_search_joins_the_same_paper_and_survives_an_outage(net, monkeypatch):
    calls, down = net
    r = scholar.search("sleep energy")
    jung = [x for x in r["results"] if x["doi"] == CR_JUNG["DOI"]]
    assert len(jung) == 1 and jung[0]["found_in"] == ["pubmed", "crossref"] and jung[0]["pmid"] == "21059762"
    assert jung[0]["free_url"].endswith("/PMC3039272/") and jung[0]["abstract"] == "Methods: Seven adults. Results: Energy fell."
    assert jung[0]["authors"][1] == {"family": "Sleep Group", "given": "", "group": True} and jung[0]["year"] == 2010
    assert r["results"][0] is not None and r["used"] == ["Crossref", "PubMed", "DOAJ"] and not any("openalex" in u for u, _ in calls)
    bad = next(x for x in r["results"] if "Ileal" in x["title"])
    assert bad["retracted"] and not bad["title"].startswith("RETRACTED")
    n = len(calls)
    scholar.search("Sleep Energy ")
    assert len(calls) == n                                                     # answered from memory
    down.add("eutils.ncbi.nlm.nih.gov")
    r = scholar.search("another question")
    assert r["used"] == ["Crossref", "DOAJ"] and r["failed"] == ["PubMed"] and r["results"]
    down.update(("api.crossref.org", "doaj.org"))
    with pytest.raises(scholar.ScholarError, match="aren’t answering"):
        scholar.search("a third question")
    monkeypatch.setattr(Config, "OPENALEX_KEY", "k")
    r = scholar.search("a fourth question")
    assert r["used"] == ["OpenAlex"] and r["results"][0]["abstract"] == "Sleep has been has" and r["results"][0]["authors"] == [{"family": "Jung", "given": "Christopher M."}]


ZENODO = {"id": 55, "doi": "10.5281/zenodo.55", "metadata": {"title": "Malaria in Nigeria, household survey", "creators": [{"name": "Ezeh, Ada"}, {"name": "Health Unit"}],
          "publication_date": "2021-04-02", "description": "<p>Children tested</p>", "license": {"id": "cc-by-4.0"}}}
DATAVERSE = {"name": "Malaria clinics", "type": "dataset", "global_id": "doi:10.7910/DVN/ABC123", "description": "Visits in Ghana", "published_at": "2019-12-11T15:26:10Z", "authors": ["Mensah, K."], "name_of_dataverse": "Clinics"}


def test_datasets_still_come_when_one_library_is_down(net):
    calls, down = net
    down.add("api.datacite.org")
    r = scholar.search("malaria dominance in nigeria", what="data")
    assert r["used"] == ["Zenodo", "Harvard Dataverse"] and r["failed"] == ["DataCite"]
    top = r["results"][0]
    assert top["doi"] == "10.5281/zenodo.55" and top["can_open"] and top["licence"] == "cc-by-4.0" and top["year"] == 2021
    assert top["authors"] == [{"family": "Ezeh", "given": "Ada"}, {"family": "Health Unit", "given": "", "group": True}]
    assert top["match"]["has"] == ["malaria", "nigeria"] and top["match"]["lacks"] == ["dominance"]             # the country counts here
    asked = [p["q"] for u, p in calls if "zenodo" in u]
    assert " AND " in asked[0] and " OR (" in asked[1]                                                         # every word first, then any
    down.update(("zenodo.org", "dataverse.harvard.edu"))
    with pytest.raises(scholar.ScholarError, match="World Bank"):
        scholar.search("cholera nigeria", what="data")


def test_a_slow_library_is_not_waited_for(net, monkeypatch):
    import time
    monkeypatch.setattr(scholar, "WAIT", .3)
    monkeypatch.setitem(scholar.INDEXES, "datacite", lambda q, f: time.sleep(2) or [])
    t = time.time()
    r = scholar.search("malaria nigeria", what="data")
    assert time.time() - t < 1.5 and r["failed"] == ["DataCite"] and r["results"]


def test_dataset_search_and_plain_words_only(net):
    calls, _ = net
    r = scholar.search('malaria" OR nigeria:* )', what="data", year_from="2020")
    assert r["results"][0]["type"] == "dataset" and next(x for x in r["results"] if x["found_in"] == ["datacite"])["licence"] == "cc-by" and r["used"][0] == "DataCite"
    asked = [p["query"] for u, p in calls if "datacite" in u]
    assert asked[0] == '(("malaria" OR "plasmodium") AND ("nigeria" OR "nigerias")) AND publicationYear:[2020 TO 2100]'


def test_names_registered_the_wrong_way_round():
    who = lambda *a: scholar._crossref_item({"DOI": "10.1000/x", "title": ["T"], "type": "journal-article", "author": list(a)})["authors"]
    assert who({"given": "Susan Jacob", "family": "-"}) == [{"family": "Jacob", "given": "Susan"}]           # seen in a live answer
    assert who({"given": "Khadija"}, {"given": "-", "family": "-"}, {}) == [{"family": "Khadija", "given": ""}]
    assert who({"name": "World Health Organization"}) == [{"family": "World Health Organization", "given": "", "group": True}]


def test_outside_text_is_cleaned():
    assert "<" not in scholar._crossref_item(CR_JUNG)["abstract"]
    assert scholar.link("javascript:alert(1)") == "" and scholar.link("https://a.b/c") and scholar.link("https://a.b/ x") == "" and scholar.link("//evil") == ""
    assert scholar.doi("https://doi.org/10.1016/S0140-6736(97)11096-0") == "10.1016/s0140-6736(97)11096-0"
    for bad in ("../../etc", "10.1/x", "http://169.254.169.254/", "", None):
        assert scholar.doi(bad) == ""


def _src(**kw):
    return {**scholar.blank(), "id": "x", "created_at": 1, "title": "Sleep and grades", "authors": [{"family": "Okafor", "given": "Ngozi Ada"}, {"family": "Bello", "given": "T."}],
            "year": 2020, "container": "Journal of Rest", "volume": "12", "issue": "3", "pages": "10-19", "type": "article", "doi": "10.1000/abc", **kw}


def _line(s, style, others=()):
    return next("".join(t for t, _ in r["parts"]) for r in cite.reference_list([s, *others], style) if r["id"] == s["id"])


def test_reference_styles():
    s = _src()
    assert _line(s, "apa") == "Okafor, N. A., & Bello, T. (2020). Sleep and grades. Journal of Rest, 12(3), 10–19. https://doi.org/10.1000/abc"
    assert _line(s, "harvard") == "Okafor, N.A. and Bello, T. (2020) ‘Sleep and grades’, Journal of Rest, 12(3), pp. 10–19. Available at: https://doi.org/10.1000/abc."
    assert _line(s, "mla") == "Okafor, Ngozi Ada, and T. Bello. “Sleep and grades.” Journal of Rest, vol. 12, no. 3, 2020, pp. 10–19, https://doi.org/10.1000/abc."
    assert _line(s, "vancouver") == "Okafor NA, Bello T. Sleep and grades. Journal of Rest. 2020;12(3):10–19. doi: 10.1000/abc"
    assert [t for t, i in cite.reference_list([s], "apa")[0]["parts"] if i] == ["Journal of Rest", "12"]
    three = _src(authors=s["authors"] + [{"family": "Eze", "given": "C"}])
    assert [cite.in_text(three, k, number=4) for k in cite.STYLES] == ["(Okafor et al., 2020)", "(Okafor, Bello and Eze, 2020)", "(Okafor et al.)", "(4)"]
    assert _line(_src(authors=[{"family": "Wakefield", "given": "AJ"}]), "apa").startswith("Wakefield, A. J. (2020).")
    assert _line(_src(authors=[{"family": "World Health Organization", "given": "", "group": True}]), "apa").startswith("World Health Organization. (2020).")
    many = _src(authors=[{"family": f"N{i}", "given": "A"} for i in range(25)])
    assert "N18, A., . . . N24, A. (2020)" in _line(many, "apa") and "N5 A, et al. Sleep" in _line(many, "vancouver")


def test_other_kinds_and_missing_parts():
    book = _src(type="book", container="", volume="", issue="", pages="", doi="", publisher="Heinemann", url="https://x.org/b")
    assert _line(book, "apa") == "Okafor, N. A., & Bello, T. (2020). Sleep and grades. Heinemann. https://x.org/b"
    assert _line(book, "harvard") == "Okafor, N.A. and Bello, T. (2020) Sleep and grades. Heinemann. Available at: https://x.org/b."
    assert _line(book, "vancouver") == "Okafor NA, Bello T. Sleep and grades. Heinemann; 2020. Available from: https://x.org/b"
    thesis = _src(type="thesis", container="", publisher="University of Port Harcourt", doi="")
    assert _line(thesis, "apa").endswith("Sleep and grades [Thesis, University of Port Harcourt].")
    chapter = _src(type="chapter", container="Handbook", volume="", issue="", publisher="Sage", doi="")
    assert _line(chapter, "apa").endswith("In Handbook (pp. 10–19). Sage.") and _line(chapter, "harvard").endswith("‘Sleep and grades’, in Handbook. Sage, pp. 10–19.")
    bare = _src(authors=[], year=None, container="", volume="", issue="", pages="", doi="")
    assert _line(bare, "apa") == "Sleep and grades. (n.d.)." and cite.missing(bare) == ["author", "year", "journal or book title", "volume", "pages"]
    assert cite.missing(_src()) == []


def test_same_author_same_year_gets_letters_and_order():
    a, b, c = _src(id="1", title="Zebra", created_at=1), _src(id="2", title="Apple", created_at=2), _src(id="3", authors=[{"family": "Abah", "given": "C"}], created_at=3)
    r = cite.reference_list([a, b, c], "apa")
    assert [x["id"] for x in r] == ["3", "2", "1"] and r[1]["in_text"].endswith("2020a)") and "(2020b)" in r[2]["parts"][0][0]
    assert [x["id"] for x in cite.reference_list([c, b, a], "vancouver")] == ["1", "2", "3"]


def test_saving_sources_end_to_end(env, net):
    app, store, _ = env
    ada, prof, eve = _c(app, "ada"), _c(app, "profeze"), _c(app, "eve")
    pid, _ = _project(ada)
    U = f"/api/research/{pid}"
    assert ada.get(f"{U}/search?q=sleep").get_json()["results"]
    # the browser can't dress up a record: only the DOI counts
    r = ada.post(f"{U}/sources", json={"doi": CR_JUNG["DOI"], "pmid": "21059762", "title": "Fake", "retracted": False, "checked": "Crossref"})
    s = r.get_json()["source"]
    assert r.status_code == 201 and s["title"] == "Energy expenditure during sleep" and s["checked"] == "Crossref" and s["free_url"] and s["read"] == "no"
    assert ada.post(f"{U}/sources", json={"doi": "https://doi.org/" + CR_JUNG["DOI"].upper()}).status_code == 409
    assert ada.post(f"{U}/sources", json={"doi": "10.4444/made.up"}).status_code == 404               # no such DOI: nothing is invented
    assert ada.post(f"{U}/sources", json={"doi": "hello"}).status_code == 400 and ada.post(f"{U}/sources", json={}).status_code == 400
    assert ada.post(f"{U}/sources", json={"doi": CR_RETRACTED["DOI"]}).get_json()["source"]["retracted"] is True
    # a DOI and a PubMed number that don't belong together: the DOI wins and nothing is mixed
    mixed = ada.post(f"{U}/sources", json={"doi": CR_SLEEP["DOI"], "pmid": "21059762"}).get_json()["source"]
    assert mixed["authors"][0]["family"] == "Zhu" and mixed["abstract"] == "" and mixed["pmid"] == ""
    t = ada.post(f"{U}/sources", json={"typed": {"title": "Research Methods", "type": "book", "authors": "Nworgu, B. G.\nNERDC", "year": "2015", "url": "https://x.org"}}).get_json()["source"]
    assert t["checked"] is None and t["authors"][1]["group"]
    for bad in ({"title": ""}, {"title": "Okay", "year": "soon"}, {"title": "Okay", "url": "javascript:alert(1)"}, "text"):
        assert ada.post(f"{U}/sources", json={"typed": bad}).status_code == 400
    # filling in what's missing makes it the researcher's own record; unchanged details stay checked
    same = {k: mixed[k] for k in ("title", "container", "volume", "issue", "pages", "publisher", "type", "year", "url")}
    keep = ada.post(f"{U}/sources/{mixed['id']}", json={"typed": {**same, "authors": "Zhu, Hengyu"}}).get_json()["source"]
    assert keep["checked"] == "Crossref"
    edited = ada.post(f"{U}/sources/{mixed['id']}", json={"typed": {**same, "authors": "Zhu, Hengyu", "year": "2024"}}).get_json()["source"]
    assert edited["checked"] is None and edited["year"] == 2024 and edited["doi"] == mixed["doi"]
    # notes, objectives, plan
    ada.post(f"{U}/details", json={"spec": {"objectives": ["One", "Two"]}, "version": 0})
    assert ada.post(f"{U}/sources/{s['id']}", json={"read": "full", "objective": "One", "findings": "Energy falls."}).status_code == 200
    assert ada.post(f"{U}/sources/{s['id']}", json={"read": "maybe"}).status_code == 400
    v = ada.get(f"{U}/sources?style=mla").get_json()
    assert v["uncovered"] == ["Two"] and len(v["references"]) == 4
    lit = next(x for x in ada.get(f"{U}/workspace").get_json()["workspace"]["steps"] if x["key"] == "literature")
    assert lit["note"].startswith("4 sources saved, 1 read") and lit["status"] != "done"
    # files
    from docx import Document
    d = Document(io.BytesIO(ada.get(f"{U}/references.docx?style=apa").data))
    assert any(p.text.startswith("Jung, C. M. (2010).") for p in d.paragraphs) and d.tables[0].rows[1].cells[2].text == "Energy falls." and any(p.text.startswith("Retracted papers") for p in d.paragraphs)
    ris = ada.get(f"{U}/references.ris").data.decode()
    assert ris.count("TY  - ") == 4 and "SP  - 235\r\nEP  - 244" in ris
    assert ada.get(f"{U}/references.exe").status_code == 404
    # who can do what
    ada.post(f"{U}/share", json={"email": "profeze@example.com"})
    assert len(prof.get(f"{U}/sources").get_json()["sources"]) == 4 and prof.get(f"{U}/references.docx").status_code == 200
    other, _ = _project(eve)
    for c, code in ((prof, 403), (eve, 404), (app.test_client(), 401)):
        assert c.get(f"{U}/search?q=sleep").status_code == code
        assert c.post(f"{U}/sources", json={"doi": CR_SLEEP["DOI"]}).status_code == code
        assert c.post(f"{U}/sources/{s['id']}", json={"notes": "x"}).status_code == code
        assert c.post(f"{U}/sources/{s['id']}/remove").status_code == code
    assert eve.get(f"{U}/sources").status_code == 404 and eve.get(f"{U}/references.ris").status_code == 404
    assert eve.post(f"/api/research/{other}/sources/{s['id']}/remove").status_code == 404                # not through your own project either
    assert ada.post(f"{U}/sources/{s['id']}/remove").status_code == 200
    ada.post(f"{U}/delete")
    assert store.rec_find("research_sources", {"project": pid}) == []


def test_searching_is_limited_per_person(env, net, monkeypatch):
    c = _c(env[0], "ada")
    pid, _ = _project(c)
    monkeypatch.setattr("utils.security.check_limit", lambda ns, *a, **k: (ns != "scholar", 600))
    r = c.get(f"/api/research/{pid}/search?q=sleep")
    assert r.status_code == 429 and "10 minutes" in r.get_json()["error"]


def test_a_key_never_reaches_the_log(net, monkeypatch, caplog):
    monkeypatch.setattr(Config, "OPENALEX_KEY", "super-secret")
    net[1].add("api.openalex.org")
    scholar.search("some words here")
    assert "super-secret" not in caplog.text
