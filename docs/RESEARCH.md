# Omixa Research

Research has two parts that are kept apart on purpose:

1. **Automated tools.** These run instantly and are labelled "Automated" on every result.
2. **Expert help from people.** This is quoted, paid and tracked.

## Projects

Students create a project for a final-year project, MSc or PhD. It holds the title, subject, level, stage and summary, plus up to 10 datasets. A dataset can come from:

- **Omixa Forms:** a copy of a questionnaire's responses.
- **Omixa Data:** "Add to a research project" on a cleaned file. Cleaning jobs expire, so this keeps a copy.
- **An upload:** CSV or Excel, up to 25 MB.

The number of projects is set in the admin dashboard: 3 on Free and 50 on Pro by default.

## Study details, plan and history

- **Study details** (`research/spec.py`): objectives, variables, population, sample and design. Every save is a new version. `research/topic.py` reads the title with fixed rules and suggests a start.
- **Plan** (`research/plan.py`): steps are done only on evidence, or when the owner ticks one that happens outside Omixa. Changing the details after approval asks for approval again.
- **History** (`research/history.py`): what changed, when and by whom. No rows of data are stored in it.

Supervisors can read all three. Only the owner can change them. All of it is free.

## Sources and references

- **Search** (`research/scholar.py`): Crossref and PubMed for papers, DataCite for datasets. No keys needed. A free OpenAlex key in `OMIXA_OPENALEX_KEY` widens it. Answers are kept for a day; each person can do 60 lookups an hour (`OMIXA_RATE_LIMIT_SCHOLAR_PER_HOUR`).
- **Saving** (`research/sources.py`): the browser sends only the DOI or PubMed number and Omixa fetches the record again, so saved details are the registered ones. Typed or edited details are marked as not checked.
- **References** (`research/cite.py`): APA 7, Harvard, MLA 9, Vancouver. Missing parts are listed, never filled in.

## Datasets (`research/datasets.py`, `research/simulate.py`)

- **Versions:** a newer file, the latest responses or a cleaned copy is added as a new version, up to 15. Older ones can be downloaded or used again. Data added before versions existed counts as version 1.
- **Cleaning:** "Clean it" opens the file in Omixa Data. Adding the result to the same project brings it back as a new version with the cleaner's summary.
- **Check:** compares columns and row count with the study details and lists unusual values. It never changes the file.
- **Simulated data:** made from the study's variables with a stored seed. Every row says SIMULATED, the label is recognised if the file is uploaded again, it can't be mixed with real data, and it never completes a step in the plan.

## Existing data (`research/library.py`)

Opens public files by DOI from Figshare, Zenodo and Harvard Dataverse, and builds tables from World Bank figures. Values are never changed. The origin, licence and reference are recorded in the same step. Downloads go only to a fixed list of hosts, and every redirect is checked against it.

## Saved results and the write-up (`research/runs.py`, `charts.py`, `writeup.py`)

- A run stores its choices, the data version and fingerprint, and library versions. Running the same thing again updates one record.
- The write-up uses only what's on record. Anything missing is marked "[To write: ...]". Simulated data and results from an older data version are left out.
- Proposal and methodology are free. The results chapter and full report need `data.thesis_pack` (Pro).

## Automated analysis (`research/analysis.py`)

| Tool | Test | Plan |
|---|---|---|
| Frequencies | Counts and percentages | Free |
| Cross-tab | Chi-square test of independence, Cramér's V, small-cell warning | Free |
| Compare groups | 2 groups: Welch's t-test, Cohen's d, Mann-Whitney U. 3 or more: one-way ANOVA, η², Kruskal-Wallis | Pro |
| Correlation | Pearson r and Spearman ρ | Pro |

Each result gives the statistics a supervisor expects and a plain-English reading. It says what the result doesn't show (association isn't cause), and reminds the student to check it with their supervisor.

This uses **scipy**, which is now in `requirements.txt`. It's installed when Railway builds the app.

## Supervisors

The owner shares a project by email. The person needs an Omixa account. If the student's university lists a supervisor, that person is suggested.

A supervisor can:

- read the project;
- see each dataset's columns;
- run analyses;
- download specialist deliverables;
- comment.

They can't download raw data or change anything.

## Expert help (`research/services.py`)

1. The client describes what they need and chooses which datasets, if any, to share.
2. Omixa staff send a quote (price and days) or decline with a reason.
3. The client pays through Paystack as a one-off payment. The payment is checked with Paystack, must match the quote exactly, and is processed only once.
4. Staff assign a **Research Specialist**. This is a new staff role, given in Staff.
5. The specialist starts work, uploads deliverables and delivers.
6. The client approves, or asks for changes (up to 2 rounds).
7. Refunds are made in Paystack, then recorded in the request.

**Who sees what:**

- A specialist sees only requests assigned to them, and only the datasets the client shared with that request.
- Every time staff open a file or dataset, it's recorded in the audit log.
- Clients and supervisors are told of each step in the app.

**Academic integrity:** every screen says specialists help students understand, check and improve their own work, and don't write it for them.

**Pricing:** there's no price list yet. Each request is quoted by staff, from ₦1,000 to ₦10,000,000. A fixed price list is a business decision still to make.

## Storage: Google Drive (free)

Research files and Academy files must survive redeploys. This covers research datasets, briefs and deliverables, plus Academy downloads and assignment files. They go to Google Drive:

1. Railway needs `OMIXA_GOOGLE_CLIENT_ID` and `OMIXA_GOOGLE_CLIENT_SECRET`. This is the same Google sign-in used for Google Forms.
2. In Google Cloud, on the **OAuth consent screen**, set publishing status to **In production**. In "Testing", Google ends access after 7 days. The permission used, drive.file, is non-sensitive, so Google doesn't need to review the app.
3. Sign in to /admin as Super Admin. Go to **System**, then **File storage**, then **Connect Google Drive**, and choose the Google account that should own the files.
4. Omixa creates a folder called **Omixa storage (do not delete)** in that Drive. It can see only the files it creates, nothing else. The access is stored encrypted.

**Limits:** the free 15 GB is shared with Gmail and Photos. The System page shows how much is used. If it fills up, buy Google One storage or move to S3 or R2.

**Before Drive is connected:** files go to the normal backend (S3 if set, otherwise the server's disk). They still open after Drive is connected, because Omixa checks Drive first and then the old place.

**Cleaning jobs** are temporary and never go to Drive.

## Data

Stored in Firestore: `research_projects`, `research_comments`, `research_shares`, `research_requests`, and `payments` for research payments.

## Tests

`tests/test_research.py`


## Literature search (`research/scholar.py`, `research/relevance.py`)

Crossref, PubMed and DOAJ (OpenAlex too, with `OMIXA_OPENALEX_KEY`). The search is split into ideas, each with its usual other names, and results are placed by how many ideas the title and abstract mention. Each result says what it mentions and what it doesn't. This is word matching: the screen never says a paper supports anything. Words with several meanings ("emergence", "resistance", "stress") ask which one is meant. The lists of names and meanings are at the top of `relevance.py` and are meant to grow.

Saving the same work twice is refused, also when it was typed by hand first; the registered record then fills in the typed one and the notes stay.

## The writing area (`research/writeup.py`, `research/prose.py`, `static/js/research-editor.js`)

- Text is stored as plain text with a few marks (`prose.py`), so older sections open unchanged.
- Each section has its own revision. Autosave sends one section; a clash returns 409 and the person picks, with the other kept under Earlier text (30 kept per section).
- What's typed is also kept on the device until the server has it.
- A section remembers what the objectives, design and results were when it was last worked on, and says so if they change. Nothing is rewritten for the researcher.
- Parts filled in from the record can be reworded. From then on they're the researcher's, with a proposal and a report version kept apart.
- Citations are stored as `[@source]` and turned into words for the chosen style. References list what the document cites, or every saved source when nothing is cited.

## Records added in this round

- `research_specs.spec`: `aim`, `collection`, `instruments`, `criteria`, `treatments`, `searched`
- `research_writeups`: `edited`, `revs`, `based`, `finished`, `kept`, `noted`, `at`
- `research_sources.theme`; `research_events.meta.change` (before and after, cut at 300 characters)

No migration. Older code ignores the new fields; it would show the formatting marks and `[@...]` in text written in the new editor.

## Dataset search

DataCite, Zenodo and Harvard Dataverse are asked together, for at most 22 seconds (`WAIT` in `scholar.py`). Whatever has answered by then is shown, so one being down or slow doesn't end the search. Every word is asked for first, then any of them when that finds fewer than 5. Country names count here. When one fails, the log has `scholar: <name> failed (status …)` or the kind of error.

## Typed citations, new design fields and number summaries

- `research/typed.py` reads citations typed by hand and matches them to saved sources by first author and year. When two fit, the owner's choice is kept in `research_writeups.picks`. When none fits, the page and the Word file say so.
- `research_specs.spec` has `area` and `sample_basis`, both optional.
- The `describe` tool gives count, missing, mean, SD, median, lowest and highest. Rows are called records unless an Omixa questionnaire collected them.
- Nothing to migrate. Older code ignores the new fields; a saved `describe` result would need that code to be run again.
