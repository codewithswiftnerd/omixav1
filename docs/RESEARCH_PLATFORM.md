# Research platform: audit and build plan (December 2026)

Audited against the live GitHub code (commit dadca26) and the working copy. This replaces assumptions in the product brief with what the code really does.

## What the brief assumes, and what is true

| Brief | Code |
|---|---|
| PostgreSQL is the main database | Firestore holds users, plans, payments, questionnaires, research and courses. PostgreSQL is optional (`DATABASE_URL`) and only holds cleaning jobs, logs and feedback. Without it, those sit in SQLite on the server's disk. |
| Background workers exist | `worker.py` and a job queue exist, but only for cleaning files, and only when `OMIXA_PROCESSING_MODE` is set to use them. |
| Research has to be built | Projects, datasets, four statistical tools, supervisor sharing and paid expert help were already there. |
| AI and journal search | None. No AI service or scholarly source is connected. |

## The seven engines

| Engine | Has | Still missing |
|---|---|---|
| Research intelligence | Versioned study details, title reading, open questions, checks, plan with approval | |
| Discovery | Crossref, PubMed, DataCite (OpenAlex with a key), saved sources, four reference styles, retraction warnings | |
| Data acquisition | Upload, Omixa Forms, Google Forms, KoboToolbox, open datasets from Figshare, Zenodo and Harvard Dataverse, World Bank figures, labelled simulated data | Nigerian government portals (no dependable way in) |
| Preparation | Cleaning round trip, summary kept with the version, check against the study | |
| Analysis | Frequencies, chi-square and Fisher, t-test, ANOVA with Tukey, paired tests, correlation, linear and logistic regression, Cronbach's alpha, checks, charts, saved runs | Repeated measures, factor analysis |
| Documentation | Proposal, methodology, results and full report in Word from the project's records, own words with earlier text kept | PDF export |
| Integrity | History, dataset versions with fingerprints, saved run settings and library versions, simulated label, data and analysis appendix | |

## Problems found and fixed

1. `python-docx` and `matplotlib` were not in `requirements.txt`, so the Pro Chapter 4 Word download fails on a server built from it.
2. Deleting an account left its research projects, comments and dataset files behind. They are now removed. Expert-help requests stay because they are payment records.
3. Deleting a project said comments were deleted but kept them.
4. Seven messages still showed the old support address.

## Not fixed, needs a decision or a check

- Research files are lost on a redeploy unless Google Drive is connected in Admin, System, File storage.
- GitHub holds a second full copy of the app in a folder called `omixa-backend`, plus a stray shortcut file. The server ignores it, but it invites edits in the wrong place.

## Data added

Firestore collections `research_specs`, `research_spec_versions`, `research_events`, `research_sources`, `research_runs`, `research_writeups`, `research_writeup_versions`. Nothing existing is changed or migrated. Older projects open with an empty set of study details.

## Build order

1. **Foundation** (done): study details, plan, approval, history.
2. **Discovery** (done): Crossref, PubMed and DataCite search, OpenAlex when `OMIXA_OPENALEX_KEY` is set; saved sources; APA, Harvard, MLA and Vancouver lists in Word and RIS.
3. **Data** (done): dataset versions and origin, cleaning summary attached to the version, check against the study, simulated data always labelled.
4. **Analysis** (done): saved and repeatable runs, assumption checks, regression, reliability, charts.
5. **Documents** (done): proposal, methodology, results and full report built from the project's own records, in Word.

Nothing in a project runs long enough to need a background job today: searches stop at 9 seconds per index and downloads at 10 MB or 60 seconds.

How the parts of Omixa connect is in [INVENTORY.md](INVENTORY.md).
