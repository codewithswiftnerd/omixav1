# What exists, and how the parts connect (26 December 2026)

Checked by reading the code and running it, not from route names.

| Part | State | Works only when |
|---|---|---|
| Data: cleaning, quality, recipes, batches | Works | Background cleaning needs `PROCESSING_MODE=queue`, Redis and the worker |
| Forms: Omixa questionnaires | Works | |
| Forms: Google Forms, KoboToolbox | Works | Pro. Google needs its client keys. Timed syncing needs `scripts/sync_connections.py` on a schedule |
| Research | Works | Files survive a redeploy only with Google Drive or S3 connected |
| Academy | Works | Paid courses need Paystack |
| Institutions, teams, billing, referrals, expert help | Works | Paystack and email settings |

## Links added in this round

| From | To | How |
|---|---|---|
| Google Forms, KoboToolbox | Research | `research/intake.py` pulls responses as sent. The form is never written to |
| Any form | The same dataset, later | New, changed and deleted responses are listed before anything is added, then kept as a new version |
| Last cleaning | New responses | The choices are kept with the version and can be repeated in one step |
| Study design | Dataset | `research/mapping.py`: the owner confirms which column is which variable, and which variables answer which objective |
| Study design and dataset | Analysis | `research/advise.py` suggests a test from how the data is recorded, with reasons and assumptions |
| Changed dataset | Saved results | Old results stay, are marked, and are left out of the write-up until run again |
| Records | Document | On-screen preview that names the source of each part, with parts that can be left out |
| Academy lesson | The tool it teaches | A fixed list of links in `academy/courses.py` |

## Kept separate on purpose

- Institution admins see seats and counts, never projects, files or answers. A lecturer sees a project only when its owner shares it.
- The cleaner's own copy of a connected form (the "Omixa - Clean" tab) and the research dataset are different files. Changing one never changes the other.

## Records

Nothing existing was changed or moved. Added:

- `research_specs.maps`, `.aims`, `.glance`, `.saved_at`
- on a dataset version: `keys` (a file of response numbers and fingerprints), `cleaning.settings`, source kind `connection`
- collection `locks` (one-at-a-time work; an abandoned lock lets go after three minutes)
- on a lesson: `practice`

**Going back:** deploy the previous commit. Older code ignores the new fields. A dataset that came from Google Forms or KoboToolbox still opens, analyses and downloads, but shows no "bring in new responses".

`store.rec_update` reads and writes in one Firestore transaction. Use it, not `rec_put(merge=True)`, for anything two people or tabs might change together.

## Known limits

- Google's responses sheet has no response number, so an edited response counts as one gone and one new.
- Omixa doesn't pull new responses into a project by itself. The owner looks at what's new, then brings it in.
- Repeating a cleaning isn't available when cleaning runs in the background queue. "Clean" still works.

## Live bugs found on the way, and fixed

- Dates with a year before 1678 or after 2261 (a birth year typed as 2999) were treated as blank on the server's pandas version, so they were never reported.
- Research and Academy said files could be 25 MB, but the server stopped them at 6 MB.
- Two saves to one project at the same moment could drop one of them.
- A timed sync and a click could clean the same connected form twice at once.

`tests/test_missing_and_types.py` has 11 tests for a feature the app doesn't have (confirmed column types). They fail on the older code too.
