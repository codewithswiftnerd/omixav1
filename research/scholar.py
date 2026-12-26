"""Finds published work and public datasets in open scholarly indexes, and returns one tidy shape for all of them.

  Crossref   articles, books, chapters, conference papers. No key. The record publishers themselves deposit.
  PubMed     health and life sciences, with abstracts. No key (3 requests a second for the whole server).
  OpenAlex   very wide, finds free copies. Needs a free key in OMIXA_OPENALEX_KEY; skipped without one.
  DOAJ       open-access journals in every subject, with abstracts. No key. Everything in it is free to read.
  DataCite   datasets in repositories such as Zenodo, Dryad and Figshare. No key.
  Zenodo and Harvard Dataverse are also asked directly for datasets, so one register being slow doesn't end the search.

Rules:
  * Nothing is ever filled in. A field the index doesn't give stays empty.
  * What comes back is somebody else's text: markup is stripped, links must be http(s), and nothing in it is acted on.
  * Only these fixed addresses are ever called. A DOI from a user is checked and quoted, never used as an address.
  * One index being down doesn't stop the others; the answer says which ones were used.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlsplit

import requests

from config import Config
from research import relevance
from utils import redis_client

logger = logging.getLogger(__name__)
NAMES = {"crossref": "Crossref", "pubmed": "PubMed", "openalex": "OpenAlex", "datacite": "DataCite", "doaj": "DOAJ", "zenodo": "Zenodo", "dataverse": "Harvard Dataverse"}
TIMEOUT = 9
WAIT = 22                 # seconds for all the indexes together; whatever has answered by then is shown
PER_INDEX = 20
CACHE_SECONDS = 24 * 3600
DOI = re.compile(r"^10\.\d{4,9}/\S{1,200}$")
TYPES = {"journal-article": "article", "article": "article", "review": "article", "letter": "article", "editorial": "article",
         "proceedings-article": "conference", "book": "book", "monograph": "book", "edited-book": "book", "reference-book": "book",
         "book-chapter": "chapter", "book-section": "chapter", "dissertation": "thesis", "report": "report", "posted-content": "preprint",
         "preprint": "preprint", "dataset": "dataset"}
KINDS = {"article": "Journal article", "conference": "Conference paper", "book": "Book", "chapter": "Book chapter", "thesis": "Thesis",
         "report": "Report", "preprint": "Preprint", "dataset": "Dataset", "website": "Website", "other": "Other"}


class ScholarError(Exception):
    pass


# ---------------------------------------------------------------- tidying what comes back

def text(v, n=500) -> str:
    v = html.unescape(re.sub(r"<[^>]{0,300}>", " ", str(v or "")))
    v = re.sub(r"<[^>]{0,300}>", " ", v)            # markup that was itself escaped
    v = "".join(c for c in v if c >= " " or c in "\t\n")
    v = re.sub(r"\s+", " ", v).strip()
    return re.sub(r"\s+([.,;:)])", r"\1", v)[:n]


def link(v) -> str:
    v = str(v or "").strip()
    try:
        p = urlsplit(v)
    except ValueError:
        return ""
    return v[:600] if p.scheme in ("http", "https") and p.netloc and not re.search(r"[\s<>\"]", v) else ""


def doi(v) -> str:
    v = str(v or "").strip()
    v = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", v, flags=re.I).strip().rstrip(".,;")
    return v.lower() if DOI.match(v) else ""


def _year(v):
    try:
        y = int(str(v)[:4])
        return y if 1400 <= y <= time.gmtime().tm_year + 2 else None
    except (TypeError, ValueError):
        return None


def _name(display: str) -> dict:
    """'Christopher M. Jung' -> family Jung. Only used where an index gives no separate family name."""
    parts = text(display, 160).split()
    if len(parts) < 2:
        return {"family": parts[0] if parts else "", "given": ""}
    if "," in display:
        a, b = display.split(",", 1)
        return {"family": text(a, 80), "given": text(b, 80)}
    k = len(parts) - 1
    while k > 1 and parts[k - 1].lower() in ("van", "von", "de", "der", "den", "del", "della", "di", "da", "la", "le", "bin", "ibn", "al"):
        k -= 1
    return {"family": " ".join(parts[k:]), "given": " ".join(parts[:k])}


def blank() -> dict:
    return {"title": "", "authors": [], "year": None, "container": "", "volume": "", "issue": "", "pages": "", "publisher": "",
            "type": "other", "doi": "", "pmid": "", "url": "", "free_url": "", "abstract": "", "retracted": False, "found_in": []}


def _rec(index: str, **kw) -> dict:
    r = {**blank(), **kw, "found_in": [index]}
    if r["doi"] and not r["url"]:
        r["url"] = "https://doi.org/" + quote(r["doi"], safe="/:;().-_")
    return r


# ---------------------------------------------------------------- the indexes

def _get(url: str, params: dict | None = None, timeout: int = TIMEOUT):
    r = requests.get(url, params=params, timeout=timeout, allow_redirects=False,
                     headers={"User-Agent": f"Omixa/1.0 (https://getomixa.com; mailto:{Config.SUPPORT_EMAIL})"})
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise ScholarError(f"status {r.status_code}")
    return r


def _crossref_person(a: dict) -> dict | None:
    """Some journals register a dash as the surname and the whole name as the given name, or only one of the two."""
    def real(v, n):
        v = text(v, n).strip(" ,;")
        return v if re.search(r"[^\W\d_]", v) else ""
    fam, giv, org = real(a.get("family"), 160), real(a.get("given"), 80), real(a.get("name"), 160)
    if fam:
        return {"family": fam, "given": giv}
    if org:
        return {"family": org, "given": "", "group": True}
    return _name(giv) if giv else None


def _crossref_item(m: dict) -> dict:
    d = next((p for k in ("published-print", "issued", "published-online", "published") for p in [((m.get(k) or {}).get("date-parts") or [[None]])[0]] if p and p[0]), [None])
    title = text((m.get("title") or [""])[0])
    sub = text((m.get("subtitle") or [""])[0]) if m.get("subtitle") else ""
    if sub and sub.lower() not in title.lower():
        title = f"{title}: {sub}"
    people = m.get("author") or (m.get("editor") if TYPES.get(m.get("type")) == "book" else None) or []
    retracted = any(str(u.get("type")).lower() in ("retraction", "removal", "withdrawal") for u in m.get("updated-by") or []) \
        or title.upper().startswith("RETRACTED")
    return _rec("crossref", title=re.sub(r"^RETRACTED:\s*", "", title, flags=re.I),
                authors=[x for x in map(_crossref_person, people[:60]) if x],
                year=_year(d[0]), container=text((m.get("container-title") or [""])[0], 300), volume=text(m.get("volume"), 30), issue=text(m.get("issue"), 30),
                pages=text(m.get("page") or m.get("article-number"), 40), publisher=text(m.get("publisher"), 200), type=TYPES.get(m.get("type"), "other"),
                doi=doi(m.get("DOI")), abstract=re.sub(r"^abstract[:\s]+", "", text(m.get("abstract"), 5000), flags=re.I), retracted=retracted)


def _crossref(q, f):
    flt = [x for x in (f["from"] and f"from-pub-date:{f['from']}", f["to"] and f"until-pub-date:{f['to']}") if x]
    p = {"rows": 30, "mailto": Config.SUPPORT_EMAIL}
    plain = " ".join([c["label"] for c in f["ideas"]] + (f["sense"][0][:1] if f["sense"] else [])) or q
    for k, v in (("query.bibliographic", plain), ("query.author", f["author"]), ("query.container-title", f["journal"])):
        if v:
            p[k] = v
    if flt:
        p["filter"] = ",".join(flt)
    r = _get("https://api.crossref.org/works", p)
    skip = {"journal", "journal-issue", "journal-volume", "component", "peer-review", "grant", "dataset", "book-series", "proceedings"}
    return [_crossref_item(m) for m in r.json()["message"]["items"] if m.get("title") and m.get("type") not in skip]


_ncbi_lock = threading.Lock()


def _ncbi(path, params):
    """PubMed allows 3 requests a second from one server, so requests are spaced out, across processes when Redis is there."""
    from utils.security import check_limit
    with _ncbi_lock:
        for _ in range(12):
            if check_limit("ncbi", "all", 2, 1)[0]:
                break
            time.sleep(0.35)
        else:
            raise ScholarError("busy")
    return _get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/" + path, {**params, "db": "pubmed", "tool": "omixa", "email": Config.SUPPORT_EMAIL})


def _all_of(f, one) -> list[str]:
    """Every idea has to be there, under any of its names. Plain words only: each database has its own syntax."""
    groups = [c["terms"][:6] for c in f["ideas"][:4]] + ([f["sense"][0][:6]] if f["sense"] else [])
    out = []
    for g in groups:
        g = [" ".join(re.findall(r"[^\W_]+", t)) for t in g]
        out.append("(" + " OR ".join(one(t) for t in g if t) + ")")
    return out


def _words_only(v) -> str:
    return " ".join(re.findall(r"[^\W_]+", v))


def _pubmed(q, f):
    term = _all_of(f, lambda t: f'"{t}"[tiab]') + ([f"{_words_only(f['author'])}[au]"] if f["author"] else []) + ([f"{_words_only(f['journal'])}[Journal]"] if f["journal"] else [])
    ids = _pubmed_ids(" AND ".join(term), f)
    if len(ids) < 5 and f["ideas"] and not (f["author"] or f["journal"]):          # PubMed's own reading of the words finds what ours missed
        ids += [i for i in _pubmed_ids(_words_only(q), f) if i not in ids]
    return _pubmed_records(ids[:PER_INDEX]) if ids else []


def _pubmed_ids(term, f):
    p = {"term": term, "retmode": "json", "retmax": PER_INDEX, "sort": "relevance"}
    if f["from"] or f["to"]:
        p.update(datetype="pdat", mindate=f["from"] or 1800, maxdate=f["to"] or 3000)
    ids = _ncbi("esearch.fcgi", p).json().get("esearchresult", {}).get("idlist") or []
    return [i for i in ids if str(i).isdigit()]


def _pubmed_records(ids):
    from defusedxml import ElementTree
    root = ElementTree.fromstring(_ncbi("efetch.fcgi", {"id": ",".join(ids), "retmode": "xml"}).content)
    out = []

    def all_text(el):
        return text("".join(el.itertext()), 5000) if el is not None else ""
    for art in root.iter("PubmedArticle"):
        a = art.find("MedlineCitation/Article")
        if a is None:
            continue
        j = a.find("Journal")
        g = (lambda path: all_text(j.find(path))) if j is not None else (lambda path: "")
        people = []
        for x in a.findall("AuthorList/Author")[:60]:
            if x.find("CollectiveName") is not None:
                people.append({"family": all_text(x.find("CollectiveName"))[:160], "given": "", "group": True})
            elif x.find("LastName") is not None:
                people.append({"family": all_text(x.find("LastName"))[:160], "given": (all_text(x.find("ForeName")) or all_text(x.find("Initials")))[:80]})
        parts = []
        for x in a.findall("Abstract/AbstractText"):
            t = all_text(x)
            parts.append(f"{x.get('Label').capitalize()}: {t}" if x.get("Label") and t else t)
        own = art.find("PubmedData/ArticleIdList")        # not the ids in the article's own reference list
        ids_ = {i.get("IdType"): all_text(i) for i in (own if own is not None else [])}
        kinds = {all_text(k).lower() for k in a.findall("PublicationTypeList/PublicationType")}
        pmid = all_text(art.find("MedlineCitation/PMID"))
        pmc = ids_.get("pmc", "")
        out.append(_rec("pubmed", title=all_text(a.find("ArticleTitle")).rstrip(".")[:500], authors=people,
                        year=_year(g("JournalIssue/PubDate/Year") or g("JournalIssue/PubDate/MedlineDate")), container=re.sub(r"\s*\([^)]*\)$", "", g("Title"))[:300],
                        volume=g("JournalIssue/Volume")[:30], issue=g("JournalIssue/Issue")[:30], pages=all_text(a.find("Pagination/MedlinePgn"))[:40],
                        type="preprint" if "preprint" in kinds else "article", doi=doi(ids_.get("doi")), pmid=pmid if pmid.isdigit() else "",
                        url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid.isdigit() else "", free_url=f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/" if re.fullmatch(r"PMC\d+", pmc) else "",
                        abstract=" ".join(p for p in parts if p)[:5000], retracted="retracted publication" in kinds))
    return [r for r in out if r["title"]]


def _doaj(q, f):
    ask = _all_of(f, lambda t: f'bibjson.title:"{t}" OR bibjson.abstract:"{t}" OR bibjson.keywords:"{t}"')
    ask += [f'bibjson.author.name:"{_words_only(f["author"])}"'] if f["author"] else []
    ask += [f"bibjson.journal.title:({' AND '.join(_words_only(f['journal']).split())})"] if f["journal"] else []
    ask += [f"bibjson.year:[{f['from'] or 1400} TO {f['to'] or 2100}]"] if f["from"] or f["to"] else []
    def go(parts):
        r = _get("https://doaj.org/api/search/articles/" + quote(" AND ".join(parts), safe=""), {"pageSize": PER_INDEX})
        return [x for x in map(_doaj_item, (r.json().get("results") or []) if r is not None else []) if x["title"]]
    got = go(ask) if ask else []
    return got or (go(ask[:2]) if len(f["ideas"]) > 2 and not (f["author"] or f["journal"]) else [])


def _doaj_item(w: dict) -> dict:
    b = w.get("bibjson") or {}
    j, a, z = b.get("journal") or {}, text(b.get("start_page"), 20), text(b.get("end_page"), 20)
    free = next((link(x.get("url")) for x in b.get("link") or [] if x.get("type") == "fulltext"), "")
    return _rec("doaj", title=text(b.get("title")), authors=[_name(x.get("name") or "") for x in (b.get("author") or [])[:60] if x.get("name")], year=_year(b.get("year")),
                container=text(j.get("title"), 300), volume=text(j.get("volume"), 30), issue=text(j.get("number"), 30), pages=f"{a}-{z}" if a and z and a != z else a,
                publisher=text(j.get("publisher"), 200), type="article", doi=next((doi(x.get("id")) for x in b.get("identifier") or [] if x.get("type") == "doi"), ""),
                abstract=text(b.get("abstract"), 5000), free_url=free, url="" if any(x.get("type") == "doi" for x in b.get("identifier") or []) else free)


def _openalex(q, f):
    p = {"search": " ".join(c["label"] for c in f["ideas"]) or q, "per-page": PER_INDEX, "api_key": Config.OPENALEX_KEY}
    flt = [x for x in (f["from"] and f"from_publication_date:{f['from']}-01-01", f["to"] and f"to_publication_date:{f['to']}-12-31",
                       "type:dataset" if f["what"] == "data" else "type:!dataset") if x]
    p["filter"] = ",".join(flt)
    return [r for r in map(_openalex_item, _get("https://api.openalex.org/works", p).json().get("results") or []) if r["title"]]


def _openalex_item(w: dict) -> dict:
    loc, bib, best = w.get("primary_location") or {}, w.get("biblio") or {}, w.get("best_oa_location") or {}
    words = sorted((i, t) for t, at in (w.get("abstract_inverted_index") or {}).items() for i in at)
    a, b = bib.get("first_page"), bib.get("last_page")
    pm = str((w.get("ids") or {}).get("pmid") or "").rstrip("/").rsplit("/", 1)[-1]
    return _rec("openalex", title=text(w.get("title")), authors=[_name((x.get("author") or {}).get("display_name") or "") for x in (w.get("authorships") or [])[:60]],
                    year=_year(w.get("publication_year")), container=text((loc.get("source") or {}).get("display_name"), 300), volume=text(bib.get("volume"), 30),
                    issue=text(bib.get("issue"), 30), pages=text(f"{a}-{b}" if a and b and a != b else a, 40), type=TYPES.get(w.get("type"), "other"), doi=doi(w.get("doi")),
                    pmid=pm if pm.isdigit() else "", url=link(loc.get("landing_page_url")), free_url=link(best.get("landing_page_url") or best.get("pdf_url")),
                    abstract=text(" ".join(t for _, t in words), 5000), retracted=bool(w.get("is_retracted")))


def extras(d: str, pmid: str) -> list[dict]:
    """More about a record we already have: the abstract, a free copy, a retraction. Best effort, never an error."""
    out = []
    def doaj():
        r = _get("https://doaj.org/api/search/articles/" + quote(f'doi:"{d}"', safe=""), {"pageSize": 1})
        return [x for x in map(_doaj_item, r.json().get("results") or []) if x["doi"] == d]
    for go in ([lambda: _pubmed_records([pmid])] if pmid else []) + ([doaj] if d and '"' not in d else []) + \
              ([lambda: [_openalex_item(_get(f"https://api.openalex.org/works/doi:{quote(d, safe='/')}", {"api_key": Config.OPENALEX_KEY}).json())]] if d and Config.OPENALEX_KEY else []):
        try:
            out += go()
        except Exception as exc:
            logger.warning("scholar: extra details failed (%s)", type(exc).__name__)
    return out


def _datacite_item(d: dict) -> dict:
    a = d.get("attributes") or {}
    desc = next((x.get("description") for x in a.get("descriptions") or [] if x.get("descriptionType") == "Abstract"),
                next((x.get("description") for x in a.get("descriptions") or []), ""))
    people = [{"family": text(c.get("familyName") or c.get("name"), 160), "given": text(c.get("givenName"), 80), **({} if c.get("givenName") else {"group": True})}
              for c in (a.get("creators") or [])[:60] if c.get("familyName") or c.get("name")]
    pub = a.get("publisher")
    kind = str((a.get("types") or {}).get("resourceTypeGeneral") or "").lower()
    return _rec("datacite", title=text(((a.get("titles") or [{}])[0]).get("title")), authors=people, year=_year(a.get("publicationYear")),
                publisher=text(pub.get("name") if isinstance(pub, dict) else pub, 200),
                type={"dataset": "dataset", "dissertation": "thesis", "report": "report", "preprint": "preprint", "journalarticle": "article",
                      "book": "book", "bookchapter": "chapter", "conferencepaper": "conference"}.get(kind, "other"),
                doi=doi(a.get("doi")), abstract=text(desc, 5000), licence=text(next((x.get("rightsIdentifier") or x.get("rights") for x in a.get("rightsList") or []), ""), 80))


def _wide(f, ask) -> list[dict]:
    """Datasets that mention every idea, then, when there are few, any that mention some. The ranking says which is which."""
    groups = _all_of(f, lambda t: f'"{t}"')
    got = ask(" AND ".join(groups)) if groups else []
    if len(got) < 5 and len(groups) > 1:
        try:
            got += [r for r in ask(" OR ".join(groups)) if r["doi"] not in {x["doi"] for x in got}]
        except Exception:
            if not got:
                raise
    return got


def _person(v) -> dict:
    """'Ezeh, Ada' is a person. Without the comma it may be an organisation, so it's kept whole."""
    v = text(v, 160)
    return _name(v) if "," in v else {"family": v, "given": "", "group": True}


def _datacite(q, f):
    years = f" AND publicationYear:[{f['from'] or 1400} TO {f['to'] or 2100}]" if f["from"] or f["to"] else ""
    def ask(term):
        r = _get("https://api.datacite.org/dois", {"query": f"({term}){years}", "resource-type-id": "dataset", "page[size]": 25, "disable-facets": "true"}, 14)
        return [x for x in (_datacite_item(d) for d in (r.json().get("data") or [] if r is not None else [])) if x["title"]]
    return _wide(f, ask)


def _zenodo_item(j: dict) -> dict:
    m = j.get("metadata") or {}
    lic = m.get("license")
    return _rec("zenodo", title=text(m.get("title") or j.get("title")), authors=[_person(c.get("name")) for c in (m.get("creators") or [])[:60] if c.get("name")],
                year=_year(m.get("publication_date")), publisher="Zenodo", type="dataset", doi=doi(j.get("doi") or m.get("doi")),
                abstract=text(m.get("description"), 5000), licence=text(lic.get("id") if isinstance(lic, dict) else lic, 80))


def _zenodo(q, f):
    years = f" AND publication_date:[{f['from'] or 1400}-01-01 TO {f['to'] or 2100}-12-31]" if f["from"] or f["to"] else ""
    def ask(term):
        r = _get("https://zenodo.org/api/records", {"q": f"({term}){years}", "type": "dataset", "size": 25, "sort": "bestmatch"})
        return [x for x in map(_zenodo_item, ((r.json().get("hits") or {}).get("hits") or []) if r is not None else []) if x["title"] and x["doi"]]
    return _wide(f, ask)


def _dataverse_item(d: dict) -> dict:
    return _rec("dataverse", title=text(d.get("name")), authors=[_person(a) for a in (d.get("authors") or [])[:60] if a], year=_year(d.get("published_at")),
                publisher=text(d.get("name_of_dataverse") or d.get("publisher") or "Harvard Dataverse", 200), type="dataset", doi=doi(d.get("global_id")), abstract=text(d.get("description"), 5000))


def _dataverse(q, f):
    def ask(term):
        r = _get("https://dataverse.harvard.edu/api/search", {"q": term, "type": "dataset", "per_page": 25})
        got = [x for x in map(_dataverse_item, ((r.json().get("data") or {}).get("items") or []) if r is not None else []) if x["title"] and x["doi"]]
        return [x for x in got if not (f["from"] or f["to"]) or (x["year"] and (f["from"] or 0) <= x["year"] <= (f["to"] or 9999))]
    return _wide(f, ask)


INDEXES = {"crossref": _crossref, "pubmed": _pubmed, "openalex": _openalex, "datacite": _datacite, "doaj": _doaj, "zenodo": _zenodo, "dataverse": _dataverse}


# ---------------------------------------------------------------- one answer from several indexes

def _same(r: dict) -> list[str]:
    t = re.sub(r"\W+", "", r["title"].lower())
    fam = re.sub(r"\W+", "", r["authors"][0]["family"].lower()) if r["authors"] else ""
    keys = [f"d:{r['doi']}"] if r["doi"] else []
    keys += [f"p:{r['pmid']}"] if r["pmid"] else []
    return keys + ([f"t:{t}:{r['year']}:{fam}"] if len(t) > 20 and fam else [])


def _merge(lists: list[list[dict]]) -> list[dict]:
    """Joins the same work found twice, fills blanks from the second copy, and ranks by how high each index put it."""
    out, seen = [], {}
    for rows in lists:
        for pos, r in enumerate(rows):
            score = 1 / (10 + pos)
            hit = next((seen[k] for k in _same(r) if k in seen), None)
            # two different DOIs are two different works, however alike the titles
            if hit is not None and hit["doi"] and r["doi"] and hit["doi"] != r["doi"]:
                hit = None
            if hit is None:
                hit = dict(r, _score=0.0)
                out.append(hit)
            else:
                for k, v in r.items():
                    if k == "found_in":
                        hit[k] = hit[k] + [x for x in v if x not in hit[k]]
                    elif k == "retracted":
                        hit[k] = hit[k] or v
                    elif not hit.get(k) and v:
                        hit[k] = v
            hit["_score"] += score
            for k in _same(hit):
                seen.setdefault(k, hit)
    out.sort(key=lambda r: -r["_score"])
    for r in out:
        r.pop("_score")
    return out


_mem: dict = {}


def _cached(key: str, make):
    r, now = redis_client.get_redis(), time.time()
    rk = "omx:scholar:" + key
    try:
        if r is not None and (v := r.get(rk)):
            return json.loads(v)
    except Exception as exc:
        redis_client.note_failure("scholar", exc)
    if key in _mem and now - _mem[key][0] < CACHE_SECONDS:
        return json.loads(_mem[key][1])
    value, keep = make()
    if keep:
        blob = json.dumps(value)
        if len(_mem) > 200:
            for k in sorted(_mem, key=lambda k: _mem[k][0])[:100]:
                _mem.pop(k, None)
        _mem[key] = (now, blob)
        try:
            if r is not None:
                r.set(rk, blob, ex=CACHE_SECONDS)
        except Exception as exc:
            redis_client.note_failure("scholar", exc)
    return value


def search(q: str, what: str = "papers", year_from=None, year_to=None, author: str = "", journal: str = "", sense: str = "") -> dict:
    """{'results': [... each with 'match'], 'used': ['Crossref', ...], 'failed': [...], 'ideas': [...], 'ask': a word with several meanings}"""
    q, author, journal = text(q, 300), text(author, 80), text(journal, 120)
    what = "data" if what == "data" else "papers"
    if what == "data":
        author = journal = ""
    if len(q) < 3 and not (len(author) > 1 or len(journal) > 2):
        raise ScholarError("Type a few words to search for, or an author or journal.")
    ideas, picked = relevance.concepts(q, place=what == "data"), relevance.pick(sense)
    f = {"from": _year(year_from), "to": _year(year_to), "what": what, "author": author, "journal": journal, "ideas": ideas, "sense": picked}
    if f["from"] and f["to"] and f["from"] > f["to"]:
        raise ScholarError("The first year has to come before the last one.")
    names = (["datacite", "zenodo", "dataverse"] if f["what"] == "data" else ["crossref", "pubmed", "doaj"]) + (["openalex"] if Config.OPENALEX_KEY else [])
    key = hashlib.sha256(json.dumps(["3", q.lower(), f, names]).encode()).hexdigest()[:32]

    def make():
        got, failed = {}, []
        pool, end = ThreadPoolExecutor(max_workers=len(names)), time.monotonic() + WAIT
        jobs = {n: pool.submit(INDEXES[n], q, f) for n in names}
        for n, j in jobs.items():
            try:
                got[n] = j.result(timeout=max(0.0, end - time.monotonic()))
            except Exception as exc:
                # the message can hold the full address, and with it a key: log the kind of failure only
                logger.warning("scholar: %s failed (%s)", n, exc if isinstance(exc, ScholarError) else type(exc).__name__)
                failed.append(NAMES[n])
        pool.shutdown(wait=False, cancel_futures=True)       # a slow one isn't waited for
        if not got:
            if what == "data":
                raise ScholarError("None of the data libraries answered. Try again in a few minutes. If you need yearly figures for a country, use the World Bank figures.")
            raise ScholarError("The research databases aren’t answering right now. Try again in a few minutes.")
        order = [n for n in ("openalex", "pubmed", "doaj", "crossref", "datacite", "zenodo", "dataverse") if n in got]
        rows = _merge([got[n] for n in order])
        if author:
            rows = [r for r in rows if relevance.author_is(r, author)]
        if journal:
            rows = [r for r in rows if relevance.journal_is(r, journal)]
        rows = relevance.order(rows, ideas, picked)
        if f["what"] == "data":                 # the ones Omixa can open come first, each group still in order of match
            from research.library import can_open
            for r in rows:
                r["can_open"] = can_open(r["doi"])
            rows.sort(key=lambda r: (not r["match"]["close"], not r["can_open"]))
        rows = rows[:40]
        return {"results": rows, "used": [NAMES[n] for n in names if n in got], "failed": failed, "ideas": [{"label": c["label"], "also": [t for t in c["terms"][1:] if relevance.words(t) != c["stems"][0]][:5]} for c in ideas],
                "ask": None if picked or what == "data" else relevance.senses(q, ideas)}, not failed
    return _cached(key, make)


def by_doi(value: str) -> dict | None:
    """The registered record for a DOI, from Crossref or else DataCite. None when neither has it."""
    d = doi(value)
    if not d:
        raise ScholarError("That doesn’t look like a DOI. It should start with 10. and have a slash in it.")

    def make():
        down = 0
        for url, read in ((f"https://api.crossref.org/works/{quote(d, safe='')}", lambda j: _crossref_item(j["message"])),
                          (f"https://api.datacite.org/dois/{quote(d, safe='')}", lambda j: _datacite_item(j["data"]))):
            try:
                r = _get(url, {"mailto": Config.SUPPORT_EMAIL} if "crossref" in url else None)
                if r is not None:
                    rec = read(r.json())
                    if rec["title"] and rec["doi"] == d:
                        return rec, True
            except Exception as exc:
                logger.warning("scholar: DOI lookup failed (%s)", type(exc).__name__)
                down += 1
        if down:
            raise ScholarError("Omixa couldn’t reach the DOI register just now. Try again in a few minutes.")
        return None, True
    return _cached("doi:" + hashlib.sha256(d.encode()).hexdigest()[:32], make)
