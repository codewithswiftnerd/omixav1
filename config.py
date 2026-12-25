import hashlib
import os
import secrets
import warnings

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_IS_PRODUCTION = os.environ.get("FLASK_ENV", "production").strip().lower() == "production"


def _env_flag(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    """Integer env var. A malformed value must not stop the app booting (email is optional), so it
    becomes 0 and utils/mailer.py reports it by name when someone tries to send."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return 0


def _env_float(name: str, default: float) -> float:
    """Float env var; a malformed value falls back to the default rather than stopping the app booting."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


# SHA-256 fingerprints (never the values) of credentials that were committed to
# the repository in the past. They must be treated as public: the app refuses to
# boot in production with any of them, so a forgotten Railway variable cannot
# silently keep a compromised secret alive.
_COMPROMISED_SECRET_SHA256 = {
    "60b8f3b77b815291ce00c38b687a632c080d7867b34a446dd21fecbcb936b5f6",
}
_MIN_PRODUCTION_SECRET_LENGTH = 32


def _secret_key() -> str:
    """Signs the session cookie and CSRF tokens. Must be stable across
    restarts and shared by every gunicorn worker. Required in
    production; a random key is generated for local dev only."""
    key = os.environ.get("OMIXA_SECRET_KEY")
    if key:
        if _IS_PRODUCTION:
            if hashlib.sha256(key.encode("utf-8")).hexdigest() in _COMPROMISED_SECRET_SHA256:
                raise RuntimeError(
                    "OMIXA_SECRET_KEY is a value that was previously committed to the "
                    "repository and must be treated as compromised. Generate a new one "
                    "with `python scripts/generate_secrets.py` and update your host's variables."
                )
            if len(key) < _MIN_PRODUCTION_SECRET_LENGTH:
                raise RuntimeError(
                    f"OMIXA_SECRET_KEY is too short for production "
                    f"(need at least {_MIN_PRODUCTION_SECRET_LENGTH} characters)."
                )
        return key
    if _IS_PRODUCTION:
        raise RuntimeError(
            "OMIXA_SECRET_KEY is not set. Generate one with:\n"
            "  python -c \"import secrets; print(secrets.token_urlsafe(48))\"\n"
            "and set it in the environment before running in production "
            "(FLASK_ENV=production). Refusing to start with a random "
            "per-process key in production: sessions/CSRF tokens would "
            "silently stop validating on every restart and disagree "
            "between gunicorn workers."
        )
    warnings.warn(
        "OMIXA_SECRET_KEY is not set — using a random key for this "
        "process only. Fine for local dev; set OMIXA_SECRET_KEY before "
        "deploying anywhere public.",
        RuntimeWarning,
    )
    return secrets.token_urlsafe(48)


class Config:
    IS_PRODUCTION = _IS_PRODUCTION

    # Where uploaded/cleaned files live temporarily, see utils/file_handler.py
    TEMP_DIR = os.environ.get("OMIXA_TEMP_DIR", os.path.join(BASE_DIR, "temp"))

    # SQLite database for operational metadata only (job records, admin
    # login attempts, error log) — never the uploaded/cleaned dataset
    # contents themselves. See db.py.
    DB_PATH = os.environ.get("OMIXA_DB_PATH", os.path.join(BASE_DIR, "data", "omixa.db"))

    # Hard ceiling for any single request body (the per-plan limits FREE/PRO_MAX_UPLOAD_MB are enforced
    # below it). The batch endpoint has its own, larger body limit: see app.OmixaRequest.
    # Kept just above the largest plan limit (Pro, 5 MB) so multipart overhead never trips it before the
    # friendly per-plan message in routes/upload.py does.
    MAX_CONTENT_LENGTH = int(os.environ.get("OMIXA_MAX_UPLOAD_MB", "6")) * 1024 * 1024

    ALLOWED_EXTENSIONS = {"csv", "xlsx", "xls"}


    # Comma-separated origins allowed to call the API cross-origin.
    # "*" (default) fine for local dev / same-origin deploys; session
    # cookies need an explicit list, see README's "Cross-origin deploys".
    ALLOWED_ORIGINS = os.environ.get("ALLOWED_ORIGINS", "*")

    @classmethod
    def allowed_origins_list(cls):
        """None means "*" (any origin, no credentials). Otherwise the
        explicit allow-list, cookies are only ever sent back for an
        origin on this list."""
        raw = cls.ALLOWED_ORIGINS.strip()
        if raw == "*" or not raw:
            return None
        return [o.strip() for o in raw.split(",") if o.strip()]

    # Requests per IP per rolling 60s window on /api/*. In-memory,
    # per-worker-process (see README). 0 disables.
    RATE_LIMIT_PER_MINUTE = int(os.environ.get("RATE_LIMIT_PER_MINUTE", "30"))

    # Separate, stricter limit for admin login attempts.
    LOGIN_RATE_LIMIT_PER_MINUTE = int(os.environ.get("LOGIN_RATE_LIMIT_PER_MINUTE", "8"))

    # --- Sessions ---------------------------------------------------
    SECRET_KEY = _secret_key()
    SESSION_COOKIE_NAME = "omixa_session"
    SESSION_COOKIE_HTTPONLY = True
    # A split frontend needs SameSite=None + HTTPS, see README.
    SESSION_COOKIE_SAMESITE = os.environ.get("OMIXA_SESSION_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE = _env_flag("OMIXA_SESSION_SECURE", _IS_PRODUCTION)
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 12  # 12 hours
    # Only send the cookie when the session changes. With Flask's default (refresh on every response), a request
    # that was already in flight when someone signed in could write the old signed-out cookie back and silently
    # sign them out. Activity still extends the session: utils/session.ensure_session touches it once an hour.
    SESSION_REFRESH_EACH_REQUEST = False

    # --- Admin --------------------------------------------------------
    # Single operator account. With either unset, /admin fails closed
    # rather than falling open.
    #   python -c "from werkzeug.security import generate_password_hash as g; print(g('your-password'))"
    ADMIN_USERNAME = (os.environ.get("OMIXA_ADMIN_USERNAME") or "").strip() or None
    ADMIN_PASSWORD_HASH = (os.environ.get("OMIXA_ADMIN_PASSWORD_HASH") or "").strip() or None
    # Simpler alternative to the hash: the admin password itself, kept as a secret variable on the host.
    # When set it is used instead of OMIXA_ADMIN_PASSWORD_HASH (so an old hash left behind can't block it).
    # Only leading/trailing line breaks are removed, so a password may still start or end with a space.
    ADMIN_PASSWORD = (os.environ.get("OMIXA_ADMIN_PASSWORD") or "").strip("\r\n") or None
    # Staff access (accounts/staff.py). These Omixa accounts are always Super Admin, signing in with their normal
    # Omixa login (verified email required). Comma-separated, e.g. "you@gmail.com, cofounder@gmail.com".
    # Other staff are given roles from the admin dashboard by a Super Admin.
    SUPER_ADMIN_EMAILS = tuple(e.strip().lower() for e in os.environ.get("OMIXA_SUPER_ADMIN_EMAILS", "").split(",") if e.strip())

    # Questionnaires (Omixa Forms). Free stays useful for a whole thesis survey: unlimited drafts, 10 live forms,
    # 2,000 responses a month across all forms. Costs behind these numbers: docs (Forms business model, section 3).
    QNR_FREE_MAX_LIVE = int(os.environ.get("OMIXA_QNR_FREE_MAX_LIVE", "10"))
    QNR_FREE_RESPONSES_PER_MONTH = int(os.environ.get("OMIXA_QNR_FREE_RESPONSES_PER_MONTH", "2000"))
    QNR_PRO_MAX_LIVE = int(os.environ.get("OMIXA_QNR_PRO_MAX_LIVE", "200"))
    QNR_PRO_RESPONSES_PER_MONTH = int(os.environ.get("OMIXA_QNR_PRO_RESPONSES_PER_MONTH", "50000"))
    QNR_MAX_FORMS_TOTAL = int(os.environ.get("OMIXA_QNR_MAX_FORMS_TOTAL", "500"))      # drafts included; abuse ceiling only
    QNR_SUBMITS_PER_10_MIN = int(os.environ.get("OMIXA_QNR_SUBMITS_PER_10_MIN", "30"))   # per respondent address

    # Number of reverse proxies in front of the app whose X-Forwarded-For entry
    # may be trusted (Railway/Render/Heroku add exactly one). 0 = trust nothing
    # and use the socket address. Client-supplied X-Forwarded-For values are
    # never used directly: they are trivially spoofable and would let an
    # attacker dodge the login rate limit by sending a fresh fake IP per try.
    TRUSTED_PROXY_HOPS = int(os.environ.get("OMIXA_TRUSTED_PROXY_HOPS", "1" if _IS_PRODUCTION else "0"))

    # Hard ceilings so a small-on-disk upload cannot balloon in memory
    # (zip bombs, million-column CSVs).
    MAX_ROWS = int(os.environ.get("OMIXA_MAX_ROWS", "500000"))
    MAX_COLUMNS = int(os.environ.get("OMIXA_MAX_COLUMNS", "500"))
    MAX_XLSX_UNCOMPRESSED_MB = int(os.environ.get("OMIXA_MAX_XLSX_UNCOMPRESSED_MB", "200"))

    # Force HTTPS cookies/HSTS outside FLASK_ENV=production too (e.g.
    # behind a TLS-terminating proxy).
    FORCE_HTTPS = _env_flag("OMIXA_FORCE_HTTPS", _IS_PRODUCTION)

    # When on, password (email + password) sign-ins are refused until Firebase reports the address as verified.
    # Off by default: the sign-in page must first send the verification email (Firebase sendEmailVerification),
    # otherwise nobody with a password account could ever get in. Google sign-in is unaffected.
    REQUIRE_VERIFIED_EMAIL = _env_flag("OMIXA_REQUIRE_VERIFIED_EMAIL", False)

    # --- Plans -----------------------------------------------------------
    # Free users get the whole cleaning engine; the limits below are the only caps.
    FREE_MAX_UPLOAD_MB = int(os.environ.get("OMIXA_FREE_MAX_UPLOAD_MB", "2"))
    PRO_MAX_UPLOAD_MB = int(os.environ.get("OMIXA_PRO_MAX_UPLOAD_MB", "5"))
    # Daily cleaning credits (reset at midnight in CREDITS_TIMEZONE). One "Clean my data" on a new file = 1 credit;
    # re-running the same file with different choices is free. Pro has a generous fair-use ceiling, not a meter.
    # One free tier for everyone (no account needed): FREE_PER_DAY cleans a day, then upgrade to Pro.
    CREDITS_FREE_PER_DAY = _env_int("OMIXA_CREDITS_FREE_PER_DAY", 5)
    CREDITS_ANON_PER_DAY = CREDITS_FREE_PER_DAY   # kept for older code paths: same as everyone
    CREDITS_PRO_FAIR_USE_PER_DAY = _env_int("OMIXA_CREDITS_PRO_FAIR_USE_PER_DAY", 300)
    CREDITS_ANON_PER_IP_PER_DAY = _env_int("OMIXA_CREDITS_ANON_PER_IP_PER_DAY", 20)   # shared campus Wi-Fi
    CREDITS_REFERRAL_BONUS = _env_int("OMIXA_CREDITS_REFERRAL_BONUS", 3)
    CREDITS_TIMEZONE = os.environ.get("OMIXA_CREDITS_TIMEZONE", "Africa/Lagos")
    # Google Forms / Sheets live cleaning (Omixa Pro). Create an OAuth client (type: Web application) in Google Cloud,
    # enable the Google Sheets API, Google Drive API and Google Picker API, add <base>/api/connect/google/callback as
    # an authorised redirect URI. Scope used: drive.file (only the sheets the user picks), so no broad access.
    # Omixa Research journal search. Crossref, PubMed and DataCite need no key; a free OpenAlex key widens the search.
    OPENALEX_KEY = os.environ.get("OMIXA_OPENALEX_KEY", "").strip()
    RATE_LIMIT_SCHOLAR_PER_HOUR = _env_int("OMIXA_RATE_LIMIT_SCHOLAR_PER_HOUR", 60)      # searches and DOI lookups, per person
    GOOGLE_CLIENT_ID = os.environ.get("OMIXA_GOOGLE_CLIENT_ID", "").strip()
    GOOGLE_CLIENT_SECRET = os.environ.get("OMIXA_GOOGLE_CLIENT_SECRET", "").strip()
    GOOGLE_API_KEY = os.environ.get("OMIXA_GOOGLE_API_KEY", "").strip()          # browser key for the Picker
    GOOGLE_APP_ID = os.environ.get("OMIXA_GOOGLE_APP_ID", "").strip()            # Cloud project NUMBER (Picker)
    # Encrypts stored Google refresh tokens / Kobo API tokens. Defaults to a key derived from SECRET_KEY.
    CONNECTOR_KEY = os.environ.get("OMIXA_CONNECTOR_KEY", "").strip()
    # Demo connectors: a built-in practice Google account + Kobo server so the feature can be tried (and filmed)
    # without credentials. Never enable in production.
    DEMO_CONNECTORS = os.environ.get("OMIXA_DEMO_CONNECTORS", "").strip() == "1"
    CONNECTOR_SYNC_MINUTES = _env_int("OMIXA_CONNECTOR_SYNC_MINUTES", 15)
    CONNECTOR_MAX_ROWS = _env_int("OMIXA_CONNECTOR_MAX_ROWS", 50000)

    # --- Firebase (server side: Admin SDK; secrets never reach the browser) -------
    # Either FIREBASE_SERVICE_ACCOUNT_JSON (the JSON itself) or GOOGLE_APPLICATION_CREDENTIALS (a path).
    FIREBASE_PROJECT_ID = os.environ.get("FIREBASE_PROJECT_ID", "").strip()
    FIREBASE_SERVICE_ACCOUNT_JSON = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    # PUBLIC web config (apiKey, authDomain, projectId, appId ...) as JSON. Safe to expose.
    FIREBASE_WEB_CONFIG_JSON = os.environ.get("FIREBASE_WEB_CONFIG_JSON", "").strip()
    # Local development / tests only: keep accounts in memory instead of Firestore.
    ALLOW_MEMORY_STORE = _env_flag("OMIXA_ALLOW_MEMORY_STORE", False)

    # --- Paystack ---------------------------------------------------------
    PAYSTACK_SECRET_KEY = os.environ.get("PAYSTACK_SECRET_KEY", "").strip()
    PAYSTACK_PLAN_MONTHLY = os.environ.get("PAYSTACK_PLAN_MONTHLY", "").strip()  # PLN_xxx, created in the dashboard
    PAYSTACK_PLAN_ANNUAL = os.environ.get("PAYSTACK_PLAN_ANNUAL", "").strip()
    PAYSTACK_PLAN_TEAM = os.environ.get("PAYSTACK_PLAN_TEAM", "").strip()        # Team plan (monthly, TEAM_SEATS seats)
    # Prices are set in USD. The naira amount is derived from the live USD->NGN rate (utils/fx.py), so it follows the
    # dollar without a code change. PRICE_NGN_* are now only a last-resort fallback for when no rate can be fetched
    # (and the whole source of truth when OMIXA_FX_MODE=fixed). Leave them empty to rely on the live rate.
    # Pro is sold as one-off naira passes (accounts/prices.py). Monthly/yearly auto-renew is off unless switched on
    # here or in the admin dashboard (Plans > Prices).
    # Daily reminders run inside the web app (utils/daily_jobs.py); set 0 if you use a cron service instead.
    DAILY_JOBS_IN_WEB = os.environ.get("OMIXA_DAILY_JOBS_IN_WEB", "1").strip().lower() not in ("0", "false", "no")
    SUBSCRIPTIONS_ON = os.environ.get("OMIXA_SUBSCRIPTIONS_ON", "0").strip().lower() in ("1", "true", "yes")
    PRICE_USD_MONTHLY = float(os.environ.get("OMIXA_PRICE_USD_MONTHLY", "5"))
    PRICE_USD_ANNUAL = float(os.environ.get("OMIXA_PRICE_USD_ANNUAL", "50"))
    PRICE_USD_TEAM = float(os.environ.get("OMIXA_PRICE_USD_TEAM", "45"))        # per month, for TEAM_SEATS people
    TEAM_SEATS = _env_int("OMIXA_TEAM_SEATS", 5)
    PRICE_NGN_MONTHLY = _env_int("OMIXA_PRICE_NGN_MONTHLY", 0)
    PRICE_NGN_ANNUAL = _env_int("OMIXA_PRICE_NGN_ANNUAL", 0)

    # --- Live USD -> NGN conversion (utils/fx.py, docs/ACCESS_GATE_AND_FX.md) ---------------------------------
    FX_MODE = os.environ.get("OMIXA_FX_MODE", "auto").strip().lower()           # auto | fixed
    FX_URL = os.environ.get("OMIXA_FX_URL", "https://open.er-api.com/v6/latest/USD").strip()
    FX_CACHE_SECONDS = max(300, _env_int("OMIXA_FX_CACHE_SECONDS", 6 * 3600))    # how long a fetched rate is reused
    FX_TIMEOUT_SECONDS = max(1, _env_int("OMIXA_FX_TIMEOUT_SECONDS", 3))
    FX_FALLBACK_USD_NGN = _env_float("OMIXA_FX_FALLBACK_USD_NGN", 0.0)           # used only if no live rate was ever obtained
    FX_BUFFER_PERCENT = max(0.0, min(25.0, _env_float("OMIXA_FX_BUFFER_PERCENT", 0.0)))  # optional cushion added to the rate
    FX_ROUND_TO_NGN = max(1, _env_int("OMIXA_FX_ROUND_TO_NGN", 100))             # round the naira price to this step
    FX_MIN_RATE = _env_float("OMIXA_FX_MIN_RATE", 100.0)                         # sanity bounds: a rate outside is rejected
    FX_MAX_RATE = _env_float("OMIXA_FX_MAX_RATE", 20000.0)
    # Keep the NGN amount Paystack actually charges (the plan) in step with the displayed price. New subscribers only:
    # existing subscriptions keep the amount they signed up at (update_existing_subscriptions=false).
    PAYSTACK_AUTO_PRICE = _env_flag("OMIXA_PAYSTACK_AUTO_PRICE", True)
    PAYSTACK_AUTO_PRICE_TOLERANCE_PERCENT = max(0.0, _env_float("OMIXA_PAYSTACK_AUTO_PRICE_TOLERANCE_PERCENT", 2.0))

    # --- Temporary pre-launch access gate (utils/access_gate.py, docs/ACCESS_GATE_AND_FX.md) ------------------
    # Off unless OMIXA_ACCESS_GATE_ENABLED=true. When on, EVERY page and API route needs the team password (checked on
    # the server), except health checks, the Paystack webhook and the metrics endpoint, which have their own
    # authentication. Both secrets come from the environment only. Misconfiguration fails CLOSED (site stays private).
    ACCESS_GATE_ENABLED = _env_flag("OMIXA_ACCESS_GATE_ENABLED", False)
    ACCESS_GATE_PASSWORD = os.environ.get("OMIXA_ACCESS_GATE_PASSWORD", "").strip("\r\n")
    ACCESS_GATE_SECRET = os.environ.get("OMIXA_ACCESS_GATE_SECRET", "").strip()
    ACCESS_GATE_SESSION_HOURS = max(1, min(24 * 30, _env_int("OMIXA_ACCESS_GATE_SESSION_HOURS", 12)))
    # Optional: the instant the gate switches itself off, e.g. 2026-11-13T00:00:00+01:00. Unset = stays on until disabled.
    ACCESS_GATE_OPEN_AT = os.environ.get("OMIXA_ACCESS_GATE_OPEN_AT", "").strip()
    # "app" (default): the pages search engines index (routes/seo.py PUBLIC_PAGES), the sitemap and static files stay
    # public and behave exactly as before, so SEO is untouched; the working app and every API are locked.
    # "site": everything is locked and robots.txt says Disallow: / (maximum privacy, hides the site from Google).
    ACCESS_GATE_SCOPE = os.environ.get("OMIXA_ACCESS_GATE_SCOPE", "app").strip().lower()
    ACCESS_GATE_ATTEMPTS_PER_MINUTE = _env_int("OMIXA_ACCESS_GATE_ATTEMPTS_PER_MINUTE", 6)
    ACCESS_GATE_ATTEMPTS_PER_HOUR = _env_int("OMIXA_ACCESS_GATE_ATTEMPTS_PER_HOUR", 40)
    PUBLIC_BASE_URL = os.environ.get("OMIXA_PUBLIC_BASE_URL", "").strip().rstrip("/")
    # Hostnames that serve this same app but must not be public: GET/HEAD requests to them get a permanent redirect to
    # PUBLIC_BASE_URL (see utils/canonical_host.py). An allowlist, never derived from the request. Only active when
    # PUBLIC_BASE_URL is set. Override with OMIXA_REDIRECT_HOSTS (comma-separated hostnames, no scheme).
    REDIRECT_HOSTS = tuple(h.strip().lower() for h in os.environ.get(
        "OMIXA_REDIRECT_HOSTS",
        "omixaa.up.railway.app,web-production-888aa.up.railway.app,web-production-01c985.up.railway.app",
    ).split(",") if h.strip())


    # ===================================================================
    # Scalability settings. Every default below reproduces the previous
    # single-instance behaviour, so nothing changes until you opt in.
    # ===================================================================

    # --- Processing mode -------------------------------------------------
    # "inline": the web process cleans the file inside the request (old behaviour).
    # "queue":  the API only creates a job; dedicated workers (worker.py) clean it.
    PROCESSING_MODE = os.environ.get("OMIXA_PROCESSING_MODE", "inline").strip().lower()

    # --- Shared infrastructure -------------------------------------------
    REDIS_URL = os.environ.get("REDIS_URL", "").strip()
    # Empty = SQLite at DB_PATH (dev / single instance). postgres://... = Postgres.
    DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
    DB_POOL_MAX = int(os.environ.get("OMIXA_DB_POOL_MAX", "10"))

    # --- Object storage (S3-compatible: AWS S3, Cloudflare R2, Backblaze B2, MinIO) ---
    STORAGE_BACKEND = os.environ.get("OMIXA_STORAGE_BACKEND", "local").strip().lower()
    S3_BUCKET = os.environ.get("OMIXA_S3_BUCKET", "").strip()
    S3_ENDPOINT_URL = os.environ.get("OMIXA_S3_ENDPOINT_URL", "").strip()
    S3_REGION = os.environ.get("OMIXA_S3_REGION", "auto").strip()
    S3_ACCESS_KEY_ID = os.environ.get("OMIXA_S3_ACCESS_KEY_ID", "").strip()
    S3_SECRET_ACCESS_KEY = os.environ.get("OMIXA_S3_SECRET_ACCESS_KEY", "").strip()
    S3_PREFIX = os.environ.get("OMIXA_S3_PREFIX", "jobs").strip().strip("/")
    S3_SSE = os.environ.get("OMIXA_S3_SSE", "AES256").strip()  # "" to disable (some providers reject it)
    SIGNED_URL_TTL_SECONDS = int(os.environ.get("OMIXA_SIGNED_URL_TTL_SECONDS", "300"))

    # --- Memory guard ----------------------------------------------------
    # Row and column limits alone allow 250M cells. This caps rows x columns.
    MAX_CELLS = int(os.environ.get("OMIXA_MAX_CELLS", "3000000"))

    # --- Job queue protection --------------------------------------------
    QUEUE_SOFT_LIMIT = int(os.environ.get("OMIXA_QUEUE_SOFT_LIMIT", "200"))   # above: "high traffic" message
    QUEUE_HARD_LIMIT = int(os.environ.get("OMIXA_QUEUE_HARD_LIMIT", "5000"))  # above: 503 + Retry-After
    MAX_ACTIVE_JOBS_ANON = int(os.environ.get("OMIXA_MAX_ACTIVE_JOBS_ANON", "2"))
    MAX_ACTIVE_JOBS_USER = int(os.environ.get("OMIXA_MAX_ACTIVE_JOBS_USER", "3"))
    MAX_ACTIVE_JOBS_PRO = int(os.environ.get("OMIXA_MAX_ACTIVE_JOBS_PRO", "8"))
    GLOBAL_MAX_RUNNING = int(os.environ.get("OMIXA_GLOBAL_MAX_RUNNING", "50"))
    # Independent worker processes one `python worker.py` container supervises. Each runs ONE job at a time in
    # its own isolated child, so total concurrency = replicas x this. Default 1 keeps the old behaviour.
    # Size by memory: peak usage is roughly WORKER_PROCESSES x OMIXA_JOB_MEMORY_LIMIT_MB per container.
    WORKER_PROCESSES = max(1, min(16, int(os.environ.get("OMIXA_WORKER_PROCESSES", "1") or 1)))
    JOB_TIMEOUT_SECONDS = int(os.environ.get("OMIXA_JOB_TIMEOUT_SECONDS", "900"))
    JOB_MEMORY_LIMIT_MB = int(os.environ.get("OMIXA_JOB_MEMORY_LIMIT_MB", "1536"))  # 0 disables
    JOB_MAX_ATTEMPTS = int(os.environ.get("OMIXA_JOB_MAX_ATTEMPTS", "3"))
    JOB_RETRY_BASE_SECONDS = int(os.environ.get("OMIXA_JOB_RETRY_BASE_SECONDS", "5"))
    JOB_LEASE_SECONDS = int(os.environ.get("OMIXA_JOB_LEASE_SECONDS", "90"))
    QUEUED_STALE_SECONDS = int(os.environ.get("OMIXA_QUEUED_STALE_SECONDS", "120"))
    # Finished/abandoned job data is deleted by the worker reaper after this long.
    JOB_TTL_SECONDS = int(os.environ.get("OMIXA_JOB_TTL_SECONDS", str(60 * 30)))
    # Omixa Research: projects per account (admin can change these in the dashboard)
    RESEARCH_FREE_PROJECTS = int(os.environ.get("OMIXA_RESEARCH_FREE_PROJECTS", "3"))
    RESEARCH_PRO_PROJECTS = int(os.environ.get("OMIXA_RESEARCH_PRO_PROJECTS", "50"))

    # ---- Pro batch processing (all server-enforced; every value is overridable by env) ----
    BATCH_MAX_FILES = int(os.environ.get("OMIXA_BATCH_MAX_FILES", "20"))
    BATCH_MAX_TOTAL_MB = int(os.environ.get("OMIXA_BATCH_MAX_TOTAL_MB", "5"))
    # 0 = fall back to the Pro per-file upload limit (PRO_MAX_UPLOAD_MB)
    BATCH_MAX_FILE_MB = int(os.environ.get("OMIXA_BATCH_MAX_FILE_MB", "0"))
    # 0 = fall back to MAX_CELLS
    BATCH_MAX_CELLS_PER_FILE = int(os.environ.get("OMIXA_BATCH_MAX_CELLS_PER_FILE", "0"))
    BATCH_MAX_TOTAL_CELLS = int(os.environ.get("OMIXA_BATCH_MAX_TOTAL_CELLS", "10000000"))
    # files of ONE batch that may be queued/running at the same time (the rest wait, un-queued)
    BATCH_MAX_CONCURRENT_FILES = int(os.environ.get("OMIXA_BATCH_MAX_CONCURRENT_FILES", "3"))
    # batches per user that may be unfinished at the same time
    BATCH_MAX_ACTIVE_PER_USER = int(os.environ.get("OMIXA_BATCH_MAX_ACTIVE_PER_USER", "2"))
    BATCH_TIMEOUT_SECONDS = int(os.environ.get("OMIXA_BATCH_TIMEOUT_SECONDS", str(60 * 60)))
    BATCH_RETENTION_SECONDS = int(os.environ.get("OMIXA_BATCH_RETENTION_SECONDS", str(60 * 60 * 24)))
    SWEEP_MIN_INTERVAL_SECONDS = float(os.environ.get("OMIXA_SWEEP_MIN_INTERVAL_SECONDS", "15"))

    # --- Distributed rate limits (requests per minute per principal) -----
    # principal = signed-in uid, else client IP. 0 disables that bucket.
    RATE_LIMIT_USER_PER_MINUTE = int(os.environ.get("RATE_LIMIT_USER_PER_MINUTE", "120"))
    RATE_LIMIT_PRO_PER_MINUTE = int(os.environ.get("RATE_LIMIT_PRO_PER_MINUTE", "300"))
    RATE_LIMIT_UPLOAD_PER_MINUTE = int(os.environ.get("RATE_LIMIT_UPLOAD_PER_MINUTE", "20"))
    RATE_LIMIT_PROCESS_PER_MINUTE = int(os.environ.get("RATE_LIMIT_PROCESS_PER_MINUTE", "10"))
    RATE_LIMIT_STATUS_PER_MINUTE = int(os.environ.get("RATE_LIMIT_STATUS_PER_MINUTE", "180"))
    RATE_LIMIT_PAYMENT_PER_MINUTE = int(os.environ.get("RATE_LIMIT_PAYMENT_PER_MINUTE", "10"))
    RATE_LIMIT_ADMIN_PER_MINUTE = int(os.environ.get("RATE_LIMIT_ADMIN_PER_MINUTE", "120"))

    # --- Observability ---------------------------------------------------
    LOG_FORMAT = os.environ.get("OMIXA_LOG_FORMAT", "json" if _IS_PRODUCTION else "text").strip().lower()
    METRICS_TOKEN = os.environ.get("OMIXA_METRICS_TOKEN", "").strip()  # empty = /api/metrics disabled
    ENTITLEMENT_CACHE_SECONDS = int(os.environ.get("OMIXA_ENTITLEMENT_CACHE_SECONDS", "60"))

    # --- Email (Namecheap Private Email over SMTP; see utils/mailer.py and docs/EMAIL.md) -------------
    # Everything is optional: with SMTP unset the site works exactly as before, the contact form says it
    # is unavailable, and no email is claimed to have been sent. SMTP_USERNAME / SMTP_PASSWORD /
    # MAIL_DEFAULT_SENDER are set in Railway Variables, never in code or git.
    # Port 465 = implicit SSL (SMTP_USE_SSL=true, SMTP_USE_TLS=false).
    # Port 587 = STARTTLS     (SMTP_USE_SSL=false, SMTP_USE_TLS=true). Never both.
    SUPPORT_EMAIL = os.environ.get("OMIXA_SUPPORT_EMAIL", "omixa.team@gmail.com").strip()
    SMTP_HOST = os.environ.get("SMTP_HOST", "mail.privateemail.com").strip()
    SMTP_PORT = _env_int("SMTP_PORT", 465)
    SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "").strip()
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "").strip("\r\n")
    SMTP_USE_SSL = _env_flag("SMTP_USE_SSL", True)
    SMTP_USE_TLS = _env_flag("SMTP_USE_TLS", False)
    MAIL_DEFAULT_SENDER = os.environ.get("MAIL_DEFAULT_SENDER", "").strip()
    # Resend (resend.com) sends over HTTPS. Set this on hosts that block SMTP (Railway Trial/Hobby); SMTP_* are then
    # not needed. MAIL_DEFAULT_SENDER must use a domain verified in Resend, for example "Omixa <hello@getomixa.com>".
    RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
    SMTP_TIMEOUT_SECONDS = max(3, _env_int("SMTP_TIMEOUT_SECONDS", 10))
    # Background emails (welcome, reset, billing) retry transient failures only: timeouts, dropped connections,
    # 4xx server replies. Total attempts include the first; the wait doubles each time (base, 2x base, ...).
    MAIL_RETRY_ATTEMPTS = max(1, min(6, _env_int("MAIL_RETRY_ATTEMPTS", 3)))
    MAIL_RETRY_BASE_SECONDS = max(0, _env_int("MAIL_RETRY_BASE_SECONDS", 5))
    # scripts/send_expiry_reminders.py: how many days before expiry the reminder goes out.
    MAIL_EXPIRY_REMINDER_DAYS = max(1, min(30, _env_int("MAIL_EXPIRY_REMINDER_DAYS", 3)))
    # Where contact-form messages are delivered (defaults to the support address).
    CONTACT_FORM_RECIPIENT = os.environ.get("CONTACT_FORM_RECIPIENT", "").strip() or SUPPORT_EMAIL
    # Contact form / reset-email abuse limits (all server-enforced; 0 disables a bucket).
    RATE_LIMIT_CONTACT_PER_MINUTE = _env_int("RATE_LIMIT_CONTACT_PER_MINUTE", 3)
    RATE_LIMIT_CONTACT_PER_HOUR = _env_int("RATE_LIMIT_CONTACT_PER_HOUR", 10)
    RATE_LIMIT_CONTACT_GLOBAL_PER_HOUR = _env_int("RATE_LIMIT_CONTACT_GLOBAL_PER_HOUR", 60)  # whole site, protects the inbox
    # Feedback / reviews form (same idea as the contact limits; the global cap protects the database).
    RATE_LIMIT_FEEDBACK_PER_MINUTE = _env_int("RATE_LIMIT_FEEDBACK_PER_MINUTE", 3)
    RATE_LIMIT_FEEDBACK_PER_HOUR = _env_int("RATE_LIMIT_FEEDBACK_PER_HOUR", 10)
    RATE_LIMIT_FEEDBACK_GLOBAL_PER_HOUR = _env_int("RATE_LIMIT_FEEDBACK_GLOBAL_PER_HOUR", 300)
    RATE_LIMIT_RESET_EMAIL_PER_MINUTE = _env_int("RATE_LIMIT_RESET_EMAIL_PER_MINUTE", 5)
    RATE_LIMIT_RESET_EMAIL_PER_ADDRESS_HOUR = _env_int("RATE_LIMIT_RESET_EMAIL_PER_ADDRESS_HOUR", 3)
