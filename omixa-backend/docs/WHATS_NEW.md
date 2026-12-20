# What's new (December 2026)

## Score engine (v4)
- Phone numbers are checked against the country on the same row (a Kenyan number next to "Kenya" is valid).
- A 10-digit national number with no country is "unclear", not "wrong" (080/081 still read as a broken Nigerian number).
- Only filler-looking phone numbers (1234567, the same number 3+ times) are flagged, and never as "critical".
- Cells that are correct but written in another style cost a quarter, not a half.
- Every finding has `plain_title`, `plain_text`, `who_fixes`; every report has `status` ("Good to use", "Almost there", ...).
- Cleaning results include `quality_comparison.plain`: what Omixa fixed vs what is left for you.

## Daily free cleans + invite a friend
One free tier for everyone, no account needed: `OMIXA_CREDITS_FREE_PER_DAY` (2), then "upgrade to Pro". Invite a friend: both get `OMIXA_CREDITS_REFERRAL_BONUS` extra cleans. `OMIXA_CREDITS_PRO_FAIR_USE_PER_DAY` (300),
`OMIXA_CREDITS_ANON_PER_IP_PER_DAY` (20), `OMIXA_CREDITS_REFERRAL_BONUS` (3), `OMIXA_CREDITS_TIMEZONE` (Africa/Lagos).
A credit is spent only when a NEW file is cleaned; re-runs are free; failed cleans are refunded. `GET /api/credits/`.

## Pro tools (on a cleaned file; free users get a one-tap preview)
Thesis pack (Word), ask your data, cleaning certificate + public `/verify/<id>`, codebook, SPSS bundle, Stata .dta,
recipes ("clean it the same way again"), undo one column, Nigeria-first cleaning (`nigeria_pack` rule),
merge look-alike records (`near_duplicate_merge` rule). The cleaned copy now stays until the normal 30-minute expiry
when downloaded from the app (`?keep=1`), so the tools still work after download.

## Google Forms / KoboToolbox live cleaning (Pro)
1. Google Cloud: create an OAuth client (Web application). Enable Google Sheets API, Google Drive API, Google Picker API.
   Authorised redirect URI: `https://getomixa.com/api/connect/google/callback`. Scope used: `drive.file` only.
2. Set `OMIXA_GOOGLE_CLIENT_ID`, `OMIXA_GOOGLE_CLIENT_SECRET`, `OMIXA_GOOGLE_API_KEY` (browser key for the Picker),
   `OMIXA_GOOGLE_APP_ID` (Cloud project number), and optionally `OMIXA_CONNECTOR_KEY` (Fernet key for stored tokens).
3. Railway cron every 5 minutes: `python scripts/sync_connections.py` (auto-clean every `OMIXA_CONNECTOR_SYNC_MINUTES`).
Kobo needs nothing on the server: users paste their Kobo API token. Practice accounts: `OMIXA_DEMO_CONNECTORS=1`
(never in production).

## Team plan
`PAYSTACK_PLAN_TEAM`, `OMIXA_PRICE_USD_TEAM` (45), `OMIXA_TEAM_SEATS` (5). Invite by email; members join at sign-in.

## Local demo
`OMIXA_SECRET_KEY=dev FLASK_ENV=development python scripts/demo_server.py` (practice accounts, anyone can sign in;
development only).
