"""Existing data for a project: opens public datasets from open repositories, and builds tables from World Bank figures.

  look(doi)               what files a dataset holds, its licence, and which ones Omixa can open
  peek(doi, file)         the columns and first rows, before anything is added
  add(user, pid, ...)     puts the file in the project with its values unchanged, records where it came from,
                          and saves the dataset as a source so it's cited
  world_bank(...)         yearly figures by country, as published

Values are never altered here. Work on somebody else's data is a normal kind of study (secondary data analysis) as long
as it says so, which is why the origin is recorded by Omixa and the reference is saved in the same step.

Downloads: only https, only from the hosts below, every redirect checked against the same list, size capped while reading.
"""
from __future__ import annotations

import csv
import io
import logging
import re
import time
from urllib.parse import quote, urljoin, urlsplit

import requests

from config import Config
from research import datasets, files, history, scholar, sources
from research.projects import MAX_DATASETS, PROJECTS, ProjectError, _frame, _store, owned

logger = logging.getLogger(__name__)
MAX_FILE = 10 * 1024 * 1024
OPENS = ("csv", "xlsx", "xls", "tab", "tsv")
HOSTS = re.compile(r"^(?:zenodo\.org|(?:[a-z0-9-]+\.)*figshare\.com|dataverse\.harvard\.edu|[a-z0-9.-]*\bs3[a-z0-9.-]*\.amazonaws\.com)$")
WHERE = {"zenodo": "Zenodo", "figshare": "Figshare", "dataverse": "Harvard Dataverse"}


def _repo(d: str):
    """(repository, its own id) from a DOI, or (None, None) when it's one Omixa can't open files from."""
    if m := re.fullmatch(r"10\.5281/zenodo\.(\d{1,12})", d):
        return "zenodo", m.group(1)
    if m := re.fullmatch(r"10\.(?:6084/m9\.figshare|25\d{3,}/[a-z0-9.]+)\.(\d{1,12})(?:\.v\d+)?", d):
        return ("figshare", m.group(1)) if d.startswith("10.6084/") else (None, None)
    if re.fullmatch(r"10\.7910/dvn/[a-z0-9]{4,12}", d):
        return "dataverse", d.upper()
    return None, None


def can_open(d: str) -> bool:
    return _repo(scholar.doi(d))[0] is not None


def _json(url, params=None):
    try:
        r = scholar._get(url, params)
    except Exception as exc:
        logger.warning("library: %s failed (%s)", urlsplit(url).netloc, type(exc).__name__)
        raise ProjectError("The data library isn’t answering right now. Try again in a few minutes.", 503)
    if r is None:
        raise ProjectError("That dataset isn’t in the library any more.", 404)
    return r.json()


def look(value: str) -> dict:
    d = scholar.doi(value)
    if not d:
        raise ProjectError("That doesn’t look like a DOI. It should start with 10. and have a slash in it.")
    repo, rid = _repo(d)
    if not repo:
        return {"doi": d, "repository": None, "files": [], "licence": "", "url": f"https://doi.org/{d}"}
    rows, licence, closed = [], "", False
    if repo == "zenodo":
        j = _json(f"https://zenodo.org/api/records/{rid}")
        meta = j.get("metadata") or {}
        lic = meta.get("license")
        licence, closed = (lic.get("id") if isinstance(lic, dict) else lic) or "", (meta.get("access_right") or "open") != "open"
        for f in j.get("files") or []:
            name = str(f.get("key") or f.get("filename") or "")
            rows.append((name, name, f.get("size") or f.get("filesize"), f"https://zenodo.org/api/records/{rid}/files/{quote(name, safe='')}/content", False))
    elif repo == "figshare":
        j = _json(f"https://api.figshare.com/v2/articles/{rid}")
        licence = (j.get("license") or {}).get("name") or ""
        for f in j.get("files") or []:
            rows.append((str(f.get("id")), str(f.get("name") or ""), f.get("size"), f.get("download_url") or "", bool(f.get("is_link_only"))))
    else:
        j = _json("https://dataverse.harvard.edu/api/datasets/:persistentId/", {"persistentId": f"doi:{rid}"})
        v = (j.get("data") or {}).get("latestVersion") or {}
        lic = v.get("license")
        licence = (lic.get("name") if isinstance(lic, dict) else lic) or ""
        for f in v.get("files") or []:
            x = f.get("dataFile") or {}
            if str(x.get("id") or "").isdigit():
                rows.append((str(x["id"]), str(x.get("filename") or ""), x.get("filesize"), f"https://dataverse.harvard.edu/api/access/datafile/{x['id']}", bool(f.get("restricted"))))
    out = []
    for fid, name, size, url, blocked in rows[:200]:
        ext = files.ext_of(name)
        why = "Not open to everyone" if closed or blocked else "Not a table Omixa can open" if ext not in OPENS else "Too big (10 MB at most)" if (size or 0) > MAX_FILE else ""
        out.append({"id": fid, "name": scholar.text(name, 160), "size": size, "why_not": why, "_url": url, "_ext": ext})
    out.sort(key=lambda f: bool(f["why_not"]))
    return {"doi": d, "repository": WHERE[repo], "files": out, "licence": scholar.text(licence, 80), "url": f"https://doi.org/{d}"}


def public_look(x: dict) -> dict:
    return {**x, "files": [{k: v for k, v in f.items() if not k.startswith("_")} for f in x["files"]][:40]}


def _download(url: str) -> bytes:
    for _ in range(5):
        p = urlsplit(url)
        if p.scheme != "https" or p.port not in (None, 443) or p.username or not HOSTS.match(p.hostname or ""):
            raise ProjectError("That file is kept somewhere Omixa can’t open. Download it yourself, then upload it here.")
        try:
            with requests.get(url, timeout=(9, 25), stream=True, allow_redirects=False,
                              headers={"User-Agent": f"Omixa/1.0 (https://getomixa.com; mailto:{Config.SUPPORT_EMAIL})"}) as r:
                if r.status_code in (301, 302, 303, 307, 308):
                    url = urljoin(url, r.headers.get("Location") or "")
                    continue
                if r.status_code != 200:
                    raise ProjectError("The data library didn’t send the file. Try again, or download it yourself and upload it here.", 503)
                buf, end = io.BytesIO(), time.time() + 60
                for part in r.iter_content(65536):
                    buf.write(part)
                    if buf.tell() > MAX_FILE:
                        raise ProjectError("That file is bigger than 10 MB. Download it yourself, then upload the part you need.", 413)
                    if time.time() > end:
                        raise ProjectError("The file took too long to arrive. Try again, or download it yourself and upload it here.", 503)
                return buf.getvalue()
        except requests.RequestException as exc:
            logger.warning("library: download failed (%s)", type(exc).__name__)
            raise ProjectError("The file didn’t arrive. Try again in a few minutes.", 503)
    raise ProjectError("The data library didn’t send the file. Download it yourself, then upload it here.", 503)


def _table(data: bytes, ext: str) -> tuple[bytes, str]:
    """Bytes the rest of Omixa can read. A normal CSV or Excel file is kept exactly as it came; other separators and
    encodings are rewritten as CSV with every value as it was."""
    if ext in ("xlsx", "xls"):
        return data, ext
    try:
        words = data.decode("utf-8-sig")
        clean = True
    except UnicodeDecodeError:
        words, clean = data.decode("cp1252", errors="replace"), False
    first = words.split("\n", 1)[0]
    sep = "\t" if ext in ("tab", "tsv") else max(",;\t|", key=first.count) if first.count(",") == 0 else ","
    if sep == "," and clean:
        return data, "csv"
    try:
        rows = list(csv.reader(io.StringIO(words, newline=""), delimiter=sep))
    except csv.Error:
        raise ProjectError("That file couldn’t be read as a table.")
    buf = io.StringIO(newline="")
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8"), "csv"


def _fetch(value: str, fid: str) -> tuple[dict, dict, bytes, str]:
    x = look(value)
    f = next((f for f in x["files"] if f["id"] == str(fid)), None)
    if not f:
        raise ProjectError("That file isn’t in the dataset.", 404)
    if f["why_not"]:
        raise ProjectError(f"{f['why_not']}. Open the dataset’s own page instead.")
    data, ext = _table(_download(f["_url"]), f["_ext"])
    return x, f, data, ext


def peek(value: str, fid: str) -> dict:
    x, f, data, ext = _fetch(value, fid)
    df = _frame(data, ext)
    return {"name": f["name"], "rows": len(df), "columns": [str(c)[:120] for c in df.columns][:300], "licence": x["licence"],
            "sample": [[str(v)[:60] for v in r] for r in df.iloc[:5, :12].values.tolist()]}


def _room(p):
    if len(p.get("datasets") or []) >= MAX_DATASETS:
        raise ProjectError(f"A project can hold up to {MAX_DATASETS} datasets. Remove one first.")


def _keep(user, p, name, source, data, ext, note, said) -> dict:
    d = datasets.new_record(p, name[:120], source, data, ext)
    if d["origin"] != "simulated":
        d["origin"], d["origin_note"] = "existing", note[:300]
    now = _store().rec_get(PROJECTS, p["id"])
    _store().rec_put(PROJECTS, p["id"], {"datasets": list(now.get("datasets") or []) + [d]}, merge=True)
    history.add(p["id"], user, "dataset", said + f" ({d['rows']:,} rows)", dataset=d["id"], version=1)
    return d


def add(user: dict, pid: str, value: str, fid: str) -> dict:
    p = owned(user["uid"], pid)
    _room(p)
    x, f, data, ext = _fetch(value, fid)
    _frame(data, ext)                                 # refuse before anything is saved
    title = f["name"]
    try:
        title = sources.add_found(user, pid, {"doi": x["doi"]})["title"]
    except ProjectError as exc:                       # already saved, or the register is down: the data still comes in
        if exc.status == 409:
            title = next((s["title"] for s in sources.rows(pid) if s.get("doi") == x["doi"]), title)
    return _keep(user, p, f["name"].rsplit(".", 1)[0], {"kind": "library", "doi": x["doi"], "file": f["name"], "repository": x["repository"], "licence": x["licence"], "got_at": time.time()},
                 data, ext, f"{title[:200]} ({x['repository']}, doi {x['doi']})", f"Existing data added from {x['repository']}: {f['name']}")


# ---------------------------------------------------------------- World Bank

INDICATORS = {
    "Health": {"SH.MLR.INCD.P3": "Malaria cases per 1,000 people at risk", "SH.DYN.MORT": "Deaths of children under 5, per 1,000 births", "SP.DYN.IMRT.IN": "Deaths of infants, per 1,000 births",
               "SH.STA.MMRT": "Deaths of mothers, per 100,000 births", "SP.DYN.LE00.IN": "Life expectancy at birth", "SH.DYN.AIDS.ZS": "HIV, % of people aged 15 to 49", "SH.TBS.INCD": "Tuberculosis cases per 100,000 people",
               "SH.IMM.MEAS": "Measles vaccination, % of children", "SH.IMM.IDPT": "DPT vaccination, % of children", "SH.XPD.CHEX.GD.ZS": "Health spending, % of GDP", "SH.STA.STNT.ZS": "Stunting, % of children under 5"},
    "Water and living conditions": {"SH.H2O.BASW.ZS": "Basic drinking water, % of people", "SH.STA.BASS.ZS": "Basic sanitation, % of people", "EG.ELC.ACCS.ZS": "Access to electricity, % of people",
                                    "IT.NET.USER.ZS": "Internet users, % of people", "IT.CEL.SETS.P2": "Mobile lines per 100 people", "SP.URB.TOTL.IN.ZS": "People living in towns, %"},
    "Education": {"SE.PRM.ENRR": "Primary school enrolment, % gross", "SE.SEC.ENRR": "Secondary school enrolment, % gross", "SE.TER.ENRR": "University-level enrolment, % gross",
                  "SE.ADT.LITR.ZS": "Adults who can read, %", "SE.XPD.TOTL.GD.ZS": "Government spending on education, % of GDP"},
    "Economy": {"NY.GDP.MKTP.CD": "GDP, current US$", "NY.GDP.MKTP.KD.ZG": "GDP growth, % a year", "NY.GDP.PCAP.CD": "GDP per person, current US$", "FP.CPI.TOTL.ZG": "Inflation, % a year", "PA.NUS.FCRF": "Official exchange rate to the US$",
                "SL.UEM.TOTL.ZS": "Unemployment, %", "SL.UEM.1524.ZS": "Youth unemployment, %", "SI.POV.DDAY": "People in extreme poverty, %", "BX.KLT.DINV.WD.GD.ZS": "Foreign direct investment, % of GDP",
                "BX.TRF.PWKR.DT.GD.ZS": "Money sent home from abroad, % of GDP", "NE.EXP.GNFS.ZS": "Exports, % of GDP"},
    "Farming and land": {"AG.LND.AGRI.ZS": "Farmland, % of land", "AG.LND.FRST.ZS": "Forest, % of land", "AG.YLD.CREL.KG": "Cereal yield, kg per hectare", "NV.AGR.TOTL.ZS": "Agriculture, % of GDP"},
    "Population": {"SP.POP.TOTL": "Total population", "SP.POP.GROW": "Population growth, % a year", "SP.DYN.TFRT.IN": "Births per woman"},
}
COUNTRIES = {"NGA": "Nigeria", "GHA": "Ghana", "BEN": "Benin", "CMR": "Cameroon", "TCD": "Chad", "NER": "Niger", "TGO": "Togo", "CIV": "Côte d’Ivoire", "SEN": "Senegal", "SLE": "Sierra Leone", "LBR": "Liberia", "GMB": "Gambia",
             "MLI": "Mali", "BFA": "Burkina Faso", "KEN": "Kenya", "UGA": "Uganda", "TZA": "Tanzania", "RWA": "Rwanda", "ETH": "Ethiopia", "ZAF": "South Africa", "ZMB": "Zambia", "EGY": "Egypt", "MYS": "Malaysia", "IDN": "Indonesia", "IND": "India"}
_CODES = {c: n for g in INDICATORS.values() for c, n in g.items()}


def world_bank_options() -> dict:
    return {"indicators": [[g, list(x.items())] for g, x in INDICATORS.items()], "countries": list(COUNTRIES.items()), "to": time.gmtime().tm_year - 1}


def world_bank(user: dict, pid: str, raw: dict) -> dict:
    p = owned(user["uid"], pid)
    _room(p)
    want = [c for c in dict.fromkeys(raw.get("indicators") if isinstance(raw.get("indicators"), list) else []) if c in _CODES][:8]
    where = [c for c in dict.fromkeys(raw.get("countries") if isinstance(raw.get("countries"), list) else []) if c in COUNTRIES][:len(COUNTRIES)]
    if not want or not where:
        raise ProjectError("Choose at least one figure and one country.")
    a, b = scholar._year(raw.get("from")) or 2000, scholar._year(raw.get("to")) or time.gmtime().tm_year - 1
    if not 1960 <= a <= b:
        raise ProjectError("The years should run from 1960 onwards, earliest first.")
    cells, names, updated = {}, {}, ""
    for code in want:
        j = _json(f"https://api.worldbank.org/v2/country/{';'.join(where)}/indicator/{code}", {"format": "json", "per_page": 3000, "date": f"{a}:{b}"})
        if not isinstance(j, list) or len(j) < 2:
            raise ProjectError("The World Bank didn’t send those figures. Try again, or choose different ones.", 503)
        updated = max(updated, str((j[0] or {}).get("lastupdated") or ""))
        for r in j[1] or []:
            c, y = r.get("countryiso3code"), str(r.get("date") or "")
            if c in where and y.isdigit():
                names[code] = scholar.text((r.get("indicator") or {}).get("value"), 160) or _CODES[code]
                if r.get("value") is not None:
                    cells[(c, int(y), code)] = r["value"]
    if not cells:
        raise ProjectError("The World Bank has no figures for that choice. Try other years or countries.")
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(["Country", "Year"] + [names.get(c, _CODES[c]) for c in want])
    for c in where:
        for y in range(a, b + 1):
            v = [cells.get((c, y, k), "") for k in want]
            if any(x != "" for x in v):
                w.writerow([COUNTRIES[c], y] + v)
    try:
        sources.add_typed(user, pid, {"title": "World Development Indicators", "type": "dataset", "authors": "World Bank", "year": updated[:4], "publisher": "World Bank", "url": "https://databank.worldbank.org/source/world-development-indicators"})
    except ProjectError:
        pass                                          # already in the sources
    return _keep(user, p, "World Bank figures", {"kind": "library", "repository": "World Bank", "file": ", ".join(want), "licence": "CC BY 4.0", "got_at": time.time()}, buf.getvalue().encode("utf-8"), "csv",
                 f"World Bank, World Development Indicators (last updated {updated or 'date not given'})", f"World Bank figures added: {', '.join(_CODES[c] for c in want)}")
