"""
Omixa backend entry point.

Free cleaning needs no account: each job is scoped to the browser session that created it
(utils/session.py) and removed automatically after JOB_TTL_SECONDS. Omixa Pro (signed-in,
server-verified subscription) adds batch processing (routes/batches.py, jobs/batches.py), Quality
Profiles and saved history. Job API: routes/upload.py, process.py, download.py, report.py.
Admin dashboard: routes/admin.py. See docs/ARCHITECTURE.md.
"""

import hashlib
import logging
import os
import secrets
import time

from flask import Flask, Request, g, jsonify, render_template, request, send_from_directory

from config import Config
import db as metadata_db

from routes.upload import upload_bp
from routes.process import process_bp
from routes.download import download_bp
from routes.report import report_bp
from routes.validation import validation_bp
from routes.auth_routes import auth_bp
from routes.billing import billing_bp
from routes.profiles import profiles_bp
from routes.sessions import sessions_bp
from routes.pages import pages_bp
from routes.workspace import workspace_bp
from routes.admin import admin_bp
from routes.jobs import jobs_bp
from routes.cleaning import cleaning_bp
from routes.batches import batches_bp
from routes.guides import guides_bp
from routes.contact import contact_bp
from routes.feedback import feedback_bp
from routes.seo import seo_bp, seo_context, is_indexable_path
from utils.security import check_rate_limit
from utils import mailer, observability, redis_client
from utils.session import ensure_session


def _configure_logging():
    level = logging.DEBUG if not Config.IS_PRODUCTION else logging.INFO
    observability.configure_logging(level, Config.LOG_FORMAT)


class OmixaRequest(Request):
    """Same as Flask's Request, except that the batch upload endpoint may carry several files:
    its body limit is the configured batch total (+ multipart overhead), not the single-file
    limit. Per-file and per-batch limits are enforced again, server-side, in routes/batches.py."""

    @property
    def max_content_length(self):
        if self.path == "/api/batches/" or self.path == "/api/batches":
            return (Config.BATCH_MAX_TOTAL_MB + 2) * 1024 * 1024
        # Research and Academy files have their own 25 MB limit, checked in their routes after sign-in.
        if self.method == "POST" and self.path.startswith(("/api/research/", "/api/academy/", "/admin/api/research/")):
            return max(super().max_content_length or 0, 27 * 1024 * 1024)
        return super().max_content_length


def create_app():
    _configure_logging()
    logger = logging.getLogger("omixa.app")

    if Config.IS_PRODUCTION and Config.PROCESSING_MODE == "queue" \
            and os.environ.get("OMIXA_ALLOW_SINGLE_NODE", "").strip() != "1":
        missing = []
        if Config.STORAGE_BACKEND != "s3":
            missing.append("OMIXA_STORAGE_BACKEND=s3 (+ OMIXA_S3_BUCKET and credentials)")
        if not Config.DATABASE_URL:
            missing.append("DATABASE_URL (PostgreSQL)")
        if missing:
            raise RuntimeError(
                "Production queue mode runs the API and several workers on different machines, so files and job "
                "state must live in shared services, not on one machine's disk. Missing: " + "; ".join(missing)
                + ". For a deliberate single-machine deployment set OMIXA_ALLOW_SINGLE_NODE=1.")

    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.request_class = OmixaRequest
    app.config.from_object(Config)

    if Config.TRUSTED_PROXY_HOPS > 0:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=Config.TRUSTED_PROXY_HOPS, x_proto=1, x_host=0)

    os.makedirs(Config.TEMP_DIR, exist_ok=True)
    metadata_db.init_db()

    if not Config.ADMIN_USERNAME or not (Config.ADMIN_PASSWORD or Config.ADMIN_PASSWORD_HASH):
        logger.warning(
            "OMIXA_ADMIN_USERNAME / OMIXA_ADMIN_PASSWORD (or _HASH) not set — "
            "the /admin dashboard is unreachable (login always fails "
            "closed) until both are configured."
        )

    # One safe line about email at boot. Never fatal: the site must run without SMTP, and the message
    # names missing variables only, never values.
    (logger.info if mailer.is_configured() else logger.warning)(mailer.status_line())

    # API blueprints (JSON, session-scoped)
    app.register_blueprint(upload_bp, url_prefix="/api/upload")
    app.register_blueprint(process_bp, url_prefix="/api/process")
    app.register_blueprint(download_bp, url_prefix="/api/download")
    app.register_blueprint(report_bp, url_prefix="/api/report")
    app.register_blueprint(validation_bp, url_prefix="/api/validate")
    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(billing_bp, url_prefix="/api/billing")
    app.register_blueprint(profiles_bp, url_prefix="/api/profiles")
    app.register_blueprint(sessions_bp, url_prefix="/api/sessions")
    app.register_blueprint(jobs_bp, url_prefix="/api/jobs")
    app.register_blueprint(cleaning_bp, url_prefix="/api/cleaning")
    app.register_blueprint(batches_bp, url_prefix="/api/batches")
    from routes.credits import credits_bp
    app.register_blueprint(credits_bp, url_prefix="/api/credits")
    from routes.protools import protools_bp, verify_bp
    app.register_blueprint(protools_bp, url_prefix="/api/pro")
    app.register_blueprint(verify_bp)
    from routes.recipes import recipes_bp
    app.register_blueprint(recipes_bp, url_prefix="/api/recipes")
    from routes.connect import connect_bp, pages_connect_bp
    app.register_blueprint(connect_bp, url_prefix="/api/connect")
    app.register_blueprint(pages_connect_bp)
    from routes.team import team_bp, team_pages_bp
    app.register_blueprint(team_bp, url_prefix="/api/team")
    app.register_blueprint(team_pages_bp)
    from routes.questionnaires import form_api, qnr_api, qnr_pages
    from routes.institutions import inst_api, inst_pages
    app.register_blueprint(inst_api, url_prefix="/api/institution")
    app.register_blueprint(inst_pages)
    from routes.research import research_api, research_pages
    app.register_blueprint(research_api, url_prefix="/api/research")
    app.register_blueprint(research_pages)
    from routes.academy import academy_api, academy_pages
    app.register_blueprint(academy_api, url_prefix="/api/academy")
    app.register_blueprint(academy_pages)
    from routes.overview import overview_bp
    app.register_blueprint(overview_bp, url_prefix="/api/overview")
    from routes.notifications import notifications_bp
    app.register_blueprint(notifications_bp, url_prefix="/api/notifications")
    app.register_blueprint(qnr_api, url_prefix="/api/questionnaires")
    app.register_blueprint(form_api, url_prefix="/api/f")
    app.register_blueprint(qnr_pages)

    # Page blueprints (server-rendered HTML)
    app.register_blueprint(pages_bp)
    app.register_blueprint(workspace_bp)
    app.register_blueprint(contact_bp)   # /contact page + POST /api/contact
    app.register_blueprint(feedback_bp)  # /feedback page + POST /api/feedback
    app.register_blueprint(guides_bp)   # /<guide-slug>, /about
    app.register_blueprint(seo_bp)   # /robots.txt, /sitemap.xml

    # Admin command center (its own session-gated auth, see routes/admin.py)
    app.register_blueprint(admin_bp, url_prefix="/admin")

    from utils import canonical_host
    canonical_host.init_app(app)   # before every other before_request hook

    # Every script and style link carries a short fingerprint of the file (?v=ab12cd34ef). When a file changes its address
    # changes, so nobody keeps running yesterday's script from their browser's or Cloudflare's saved copy after a deploy.
    fingerprints: dict = {}

    @app.url_defaults
    def _static_version(endpoint, values):
        name = values.get("filename")
        if endpoint != "static" or not name or "v" in values or not name.endswith((".js", ".css")):
            return
        if name not in fingerprints or app.debug:
            try:
                with open(os.path.join(app.static_folder, *name.split("/")), "rb") as f:
                    fingerprints[name] = hashlib.sha256(f.read()).hexdigest()[:10]
            except OSError:
                fingerprints[name] = None
        if fingerprints[name]:
            values["v"] = fingerprints[name]

    # Correlation ID: honoured from the edge/load balancer when well-formed, else generated.
    # Stored on the job at creation so API and worker logs for one job can be joined.
    @app.before_request
    def _request_id():
        rid = observability.new_request_id(request.headers.get("X-Request-ID"))
        g.request_id = rid
        observability.set_request_id(rid)
        return None

    # TEMPORARY pre-launch access gate (utils/access_gate.py). Off unless OMIXA_ACCESS_GATE_ENABLED=true. Registered
    # before sessions, rate limits and every route so an unauthorised request is refused before any work is done.
    # To remove it after launch: delete these two lines (see docs/ACCESS_GATE_AND_FX.md).
    from utils import access_gate
    access_gate.init_app(app)

    # Assign an anonymous session cookie before anything else runs.
    @app.before_request
    def _assign_session():
        if request.path.startswith("/static/") or request.path in ("/robots.txt", "/sitemap.xml", "/googlef87d1a0bfb7e854c.html", "/favicon.ico"):
            return None   # crawlers and assets never need (or should receive) a session cookie
        ensure_session()
        return None

    # Once-a-day reminders, run by the web app itself (utils/daily_jobs.py), so no paid cron service is needed.
    @app.before_request
    def _daily_jobs():
        if Config.DAILY_JOBS_IN_WEB and not app.testing and not request.path.startswith("/static/"):
            try:
                from utils import daily_jobs
                daily_jobs.maybe_run()
            except Exception:
                pass
        return None

    @app.before_request
    def _security_gate():
        # /api/* rate limit, no-op unless configured. Admin login has
        # its own stricter limiter, see routes/admin.py.
        return check_rate_limit()

    # Manual CORS (no flask-cors): auth is cookies now, and a wildcard
    # origin can never get Access-Control-Allow-Credentials, so that
    # combination is refused rather than silently allowed. See
    # config.Config.allowed_origins_list().
    @app.before_request
    def _cors_preflight():
        if request.method == "OPTIONS" and request.path.startswith("/api/"):
            resp = app.make_default_options_response()
            return _apply_cors(resp)
        return None

    def _apply_cors(response):
        if not request.path.startswith("/api/"):
            return response
        origin = request.headers.get("Origin")
        if not origin:
            return response

        allowed = Config.allowed_origins_list()
        if allowed is None:
            response.headers["Access-Control-Allow-Origin"] = "*"
        elif origin in allowed:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers.add("Vary", "Origin")
        else:
            return response  # not an allowed origin, no CORS headers at all

        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
        response.headers["Access-Control-Expose-Headers"] = "Content-Disposition, Retry-After"
        return response

    # Cross-site request forgery for the cookie-authenticated JSON API: a state-changing request
    # (POST) that carries an Origin header must come from this app itself or from an origin the
    # operator explicitly listed in ALLOWED_ORIGINS. Browsers always send Origin on cross-site
    # POSTs, so this holds even when the session cookie is SameSite=None for a split deploy.
    @app.before_request
    def _origin_check():
        if request.method not in ("POST", "PUT", "PATCH", "DELETE") or not request.path.startswith("/api/"):
            return None
        origin = request.headers.get("Origin")
        if not origin:
            return None  # non-browser clients (curl, server-to-server) send no Origin
        if origin.rstrip("/") == request.host_url.rstrip("/"):
            return None
        allowed = Config.allowed_origins_list()
        if allowed and origin in allowed:
            return None
        return jsonify({"error": "Cross-origin request not allowed"}), 403

    # Security headers on every response. CSP script-src uses a
    # per-request nonce instead of 'unsafe-inline'; style-src still
    # allows 'unsafe-inline' for a few templates' inline style="" (see
    # README's Security section).
    @app.before_request
    def _csp_nonce():
        g.csp_nonce = secrets.token_urlsafe(16)

    @app.context_processor
    def _inject_csp_nonce():
        return {"csp_nonce": getattr(g, "csp_nonce", "")}

    @app.context_processor
    def _inject_seo():
        return seo_context()

    @app.after_request
    def _security_headers(response):
        response = _apply_cors(response)

        # Indexing directives: only the registered public pages (routes/seo.py) may be indexed, and only when
        # they answer 200. Everything else (app pages, /api, /admin, errors, non-production hosts) is noindex.
        path = request.path
        if not (path.startswith("/static/") or path in ("/robots.txt", "/sitemap.xml", "/googlef87d1a0bfb7e854c.html", "/favicon.ico")):
            if not is_indexable_path(path) or response.status_code >= 400:
                response.headers["X-Robots-Tag"] = "noindex, nofollow"
        # Brand images/icons change rarely: let browsers reuse them for a day (css/js keep revalidating).
        if path.startswith("/static/") and path.rsplit(".", 1)[-1].lower() in ("png", "jpg", "ico", "webp", "svg") \
                and response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=86400"

        response.headers["X-Request-ID"] = getattr(g, "request_id", "-")
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Public questionnaires (/f/<id>) may be embedded on other sites; everything else refuses framing.
        embeddable = request.path.startswith("/f/")
        if not embeddable:
            response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"

        nonce = getattr(g, "csp_nonce", "")
        # Firebase Auth's web SDK is only allowed on the sign-in page.
        on_login = request.path == "/login"
        # apis.google.com: Firebase's popup sign-in (Google button) loads its helper script from there.
        fb_script = " https://www.gstatic.com https://apis.google.com" if on_login else ""
        fb_connect = (" https://identitytoolkit.googleapis.com https://securetoken.googleapis.com"
                      " https://*.googleapis.com https://*.firebaseapp.com") if on_login else ""
        fb_frame = "frame-src https://*.firebaseapp.com https://accounts.google.com https://apis.google.com; " if on_login else ""
        fb_img = " https://*.googleusercontent.com" if on_login else ""
        # Google's file picker (Connect Google Forms page only): its loader script, its iframe and its API calls.
        if request.path == "/connect":
            fb_script += " https://apis.google.com"
            fb_connect += " https://*.googleapis.com"
            fb_frame = "frame-src https://docs.google.com https://drive.google.com https://accounts.google.com; "
            fb_img += " https://*.googleusercontent.com https://ssl.gstatic.com"
        # Omixa Academy lessons: video players from YouTube (privacy mode) and Vimeo only.
        if request.path.startswith("/academy/learn/") or request.path.startswith("/academy/teach"):
            fb_frame = "frame-src https://www.youtube-nocookie.com https://player.vimeo.com; "
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            f"script-src 'self' 'nonce-{nonce}'{fb_script}; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            f"img-src 'self' data:{fb_img}; "
            f"connect-src 'self'{fb_connect}; "
            f"{fb_frame}"
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            + ("frame-ancestors *" if embeddable else "frame-ancestors 'none'")
        )

        if Config.FORCE_HTTPS:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        return response

    # Request logging: method, path, status, duration only — never
    # headers or bodies (could carry session tokens or file contents).
    @app.before_request
    def _start_timer():
        g._start_time = time.monotonic()

    @app.after_request
    def _log_request(response):
        started = getattr(g, "_start_time", None)
        duration_ms = round((time.monotonic() - started) * 1000, 1) if started else None
        # request.path is attacker-controlled and URL-decoded: escape control characters so a
        # request for "/x%0AINFO fake log line" cannot forge log entries.
        safe_path = request.path.encode("unicode_escape").decode("ascii")[:300]
        logger.info(
            "%s %s -> %s (%sms)",
            request.method, safe_path, response.status_code, duration_ms,
        )
        if started and not request.path.startswith("/static/"):
            observability.observe_request(
                observability.route_group(request.path), response.status_code, time.monotonic() - started)
        return response

    def _wants_json() -> bool:
        return request.path.startswith("/api/")

    @app.errorhandler(413)
    def too_large(e):
        mb = Config.MAX_CONTENT_LENGTH // (1024 * 1024)
        message = f"File too large, the limit is {mb}MB."
        if _wants_json():
            return jsonify({"error": message}), 413
        return render_template("errors/error.html", code=413, message=message), 413

    @app.errorhandler(404)
    def not_found(e):
        if _wants_json():
            return jsonify({"error": "Not found"}), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(429)
    def too_many(e):
        message = "Too many requests. Please slow down and try again shortly."
        if _wants_json():
            return jsonify({"error": message}), 429
        return render_template("errors/error.html", code=429, message=message), 429

    @app.errorhandler(500)
    def server_error(e):
        logging.exception("Unhandled server error")
        if _wants_json():
            return jsonify({"error": "Something went wrong on our end. Please try again."}), 500
        return render_template(
            "errors/error.html", code=500, message="Something went wrong on our end. Please try again."
        ), 500

    @app.get("/api/health")
    def health():
        checks = {"temp_dir_writable": False, "db_reachable": False}
        try:
            probe = os.path.join(Config.TEMP_DIR, ".healthcheck")
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
            checks["temp_dir_writable"] = True
        except OSError:
            pass
        try:
            metadata_db.stats_summary(window_seconds=1)
            checks["db_reachable"] = True
        except Exception:
            pass

        healthy = all(checks.values())
        body = {"status": "ok" if healthy else "degraded", "service": "omixa-backend", "checks": checks}
        return jsonify(body), (200 if healthy else 503)

    @app.get("/healthz")
    def healthz():
        """Liveness: the process is up. Deliberately touches nothing else, so a database or
        Redis blip never makes the orchestrator kill healthy API instances."""
        return jsonify({"status": "ok"}), 200

    @app.get("/readyz")
    def readyz():
        """Readiness: can this instance serve traffic? Only the database is required; Redis is
        optional (the app degrades without it) and is reported, not enforced."""
        db_ms = metadata_db.ping()
        redis_ms = redis_client.ping() if Config.REDIS_URL else None
        ready = db_ms is not None
        body = {
            "status": "ready" if ready else "not_ready",
            "database_ms": db_ms,
            "redis": ("n/a" if not Config.REDIS_URL else ("ok" if redis_ms is not None else "degraded")),
            "redis_ms": redis_ms,
            "processing_mode": Config.PROCESSING_MODE,
            "storage": Config.STORAGE_BACKEND,
        }
        return jsonify(body), (200 if ready else 503)

    @app.get("/api/metrics")
    def metrics():
        """Prometheus text. Disabled unless OMIXA_METRICS_TOKEN is set; requires
        `Authorization: Bearer <token>`. Per-process request metrics plus fleet-wide gauges."""
        import hmac
        supplied = (request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        if not Config.METRICS_TOKEN or not hmac.compare_digest(supplied, Config.METRICS_TOKEN):
            return jsonify({"error": "Not found"}), 404
        gauges = {}
        try:
            import jobs.service as job_service
            gauges["omixa_queue_depth"] = job_service.queue_depth()
            gauges["omixa_jobs_queued"] = metadata_db.count_by_status("queued")
            gauges["omixa_jobs_running"] = metadata_db.count_by_status("running")
            gauges["omixa_jobs_dead_lettered"] = metadata_db.count_dead_letters()
            gauges["omixa_database_latency_ms"] = metadata_db.ping() or -1
        except Exception:
            pass
        if Config.REDIS_URL:
            gauges["omixa_redis_latency_ms"] = redis_client.ping() or -1
        return app.response_class(observability.render_prometheus(gauges), mimetype="text/plain; version=0.0.4")

    @app.get("/favicon.ico")
    def favicon():
        return send_from_directory(app.static_folder, "favicon.ico")

    return app


app = create_app()

if __name__ == "__main__":
    # Debug mode enables Werkzeug's debugger (RCE risk) — dev only.
    debug = os.environ.get("FLASK_DEBUG") == "1" and not Config.IS_PRODUCTION
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=debug, port=port)
