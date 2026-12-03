# UI/UX redesign (December 2026)

## What changed
- **One journey everywhere:** Upload → Inspect → Review → Clean → Download, shown as a step bar in the workspace.
- **Real upload progress:** the upload uses XHR progress events (bytes sent). Waiting steps say what is happening
  (and the queue position in queue mode) instead of showing a fake percentage.
- **Inspect:** new read-only endpoint `GET /api/preview/<job_id>` (routes/preview.py) returns the rows with every
  flagged cell, using the same classifier as the report. The workspace shows them in a table with colour-coded
  cells, clickable problem counts that filter the rows, search, a column filter and a row detail sheet.
- **Review:** findings grouped by who fixes them (Omixa / you / the source), each expandable with a "Show these
  rows" link. Values Omixa wasn't sure about are decided inline (Keep / Clear cell / Delete row).
- **Before and after:** after cleaning, the change log already returned by `/api/process` drives a compare table
  (After / Before views, filter by change type, removed rows shown struck through).
- **Navigation:** public header is Pricing · Guides · Sign in + "Clean a file". The signed-in sidebar is grouped
  (Clean / Library / Account); phones get a top bar, a drawer and a five-item tab bar. New pages: `/history`
  and `/profiles` (both use existing APIs).
- **Visual system:** app.css (tokens + components) and site.css (layouts) were rewritten; motion.css keeps only
  purposeful transitions. Decorative scripts (interactive.js, reveal and count-up) are no longer loaded.

## Unchanged
All API contracts, request bodies, auth, credits, plans, cleaning rules and Pro tools are unchanged.
