# Deploying Omixa (Railway)

This is the checklist for putting this version live. Run it once after you upload the zip. Use it again whenever something looks wrong.

## 1. Railway variables

**Already set** (keep them):
- `OMIXA_SECRET_KEY`: use a new long random value, not the old one that was exposed.
- `FIREBASE_*` / `OMIXA_FIREBASE_*` service account and web config.
- Paystack keys and plan codes.
- `OMIXA_ADMIN_USERNAME` / password hash.
- `OMIXA_SUPER_ADMIN_EMAILS`.
- `OMIXA_PUBLIC_BASE_URL=https://getomixa.com`.

**Needed for the new parts:**

| Variable | Why |
|---|---|
| `OMIXA_GOOGLE_CLIENT_ID`, `OMIXA_GOOGLE_CLIENT_SECRET` | Google Forms connection **and** Google Drive file storage (same Google client) |
| `OMIXA_CONNECTOR_KEY` (optional) | Encrypts stored Google and Kobo access. If unset, it's derived from `OMIXA_SECRET_KEY`, so changing the secret key would make Drive need reconnecting |
| `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_DEFAULT_SENDER` | Plan-change emails, payment emails, password resets. Without these, people only get in-app notices |

**Optional limits.** All of these can also be changed in admin under **Plans and limits**:

- `OMIXA_QNR_FREE_MAX_LIVE` (10) and `OMIXA_QNR_PRO_MAX_LIVE` (200)
- `OMIXA_QNR_FREE_RESPONSES_PER_MONTH` (2000) and `OMIXA_QNR_PRO_RESPONSES_PER_MONTH` (50000)
- `OMIXA_RESEARCH_FREE_PROJECTS` (3) and `OMIXA_RESEARCH_PRO_PROJECTS` (50)
- `OMIXA_CREDITS_FREE_PER_DAY`, `OMIXA_FREE_MAX_UPLOAD_MB` and `OMIXA_PRO_MAX_UPLOAD_MB`

**Never set on production:**
- `OMIXA_DEMO_CONNECTORS`
- `OMIXA_DEMO_PAYSTACK`
- `FLASK_ENV=development`

## 2. Google Cloud (same project as the Google Forms connection)

1. On the OAuth consent screen, set the publishing status to **In production**. In "Testing", Google ends access after 7 days.
2. Authorized redirect URI: `https://getomixa.com/api/connect/google/callback`. This is the one address for both Google Forms and Drive storage.
3. Enable the **Google Drive API** and the **Google Sheets API**.

## 3. After the deploy

1. Open `https://getomixa.com/healthz` and check it says OK.
2. Sign in to /admin as Super Admin. Go to **System**, then **File storage**, then **Connect Google Drive**. Pick the Google account that should own the files.
3. Under **Plans and limits**, check the numbers.
4. Under **Institutions**, add the University of Port Harcourt, then appoint its admin (see `docs/INSTITUTIONS.md`).
5. Under **Academy**, add categories and your first instructor.
6. Under **Staff**, give your research specialists the **Research Specialist** role.
7. Make a ₦100 test course and buy it with a real card, to see a live Paystack payment go through. Then archive the course.

## 4. Backups and recovery

- **Firestore** holds accounts, plans, questionnaires, responses, institutions, research, the Academy and payments. Turn on daily backups:
  `gcloud firestore backups schedules create --database='(default)' --recurrence=daily --retention=7w`
  To restore, use `gcloud firestore databases restore`. This costs very little at your size.
- **Google Drive** ("Omixa storage (do not delete)" folder) holds research and Academy files. It's in your Google account, so Google keeps it. Don't delete the folder.
- **SQL database** holds cleaning-job history, the audit log and daily clean counts. On Railway without Postgres it's SQLite, and **a redeploy wipes it**. Nothing users own lives there, but the audit log is lost. Add a Railway Postgres (`DATABASE_URL`) when you can.
- **Cleaning files** are temporary by design and expire after 30 minutes.

## 5. Monitoring

- `/healthz` for an uptime checker, for example UptimeRobot (free). Have it alert you by email or WhatsApp.
- Admin, then **System**, shows recent errors.
- Admin, then **Audit log**, shows every staff action, plan change, payment, institution change and research or Academy step.
- Railway's logs are JSON lines with a request id on each line.

## 6. Paystack

- The webhook URL in the Paystack dashboard is `https://getomixa.com/api/billing/webhook`. It handles subscriptions, expert-help payments and course purchases.
- Every payment is checked twice: by the signed webhook and by a server-side check when the buyer returns. It's processed once per reference, and the amount must match.

## 7. Reminders and email, at no cost

- **Reminders run inside the web app** (`utils/daily_jobs.py`): the first visit after 08:00 Lagos time each day sends
  "your pass ends in 5 days / tomorrow" notices, subscription reminders and Paystack clean-ups. No cron service is
  needed. Each reminder is sent once per pass end date; buying again re-arms them.
- **In-app notices always work.** Emails go out once email is set up.
- **Railway Trial and Hobby block SMTP** (ports 25/465/587), so Gmail SMTP can't work there. Use **Resend** (free:
  100 emails a day, 3,000 a month), which sends over HTTPS:
  1. Sign up at resend.com, add the domain `getomixa.com`, and add the DNS records it shows in Cloudflare
     (DNS only, grey cloud). Wait until Resend says Verified.
  2. Create an API key (Sending access).
  3. Railway variables: `RESEND_API_KEY=<the key>` and `MAIL_DEFAULT_SENDER=Omixa <hello@getomixa.com>`.
     `SMTP_*` aren't needed and can be deleted.
  4. Test from the Railway console: `python scripts/send_test_email.py you@example.com`.
- To use a cron service instead, set `OMIXA_DAILY_JOBS_IN_WEB=0` and run `scripts/send_expiry_reminders.py` daily.
