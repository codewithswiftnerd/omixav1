"""Live sources (Omixa Pro): Google Forms (through the responses Google Sheet) and KoboToolbox.

  GET    /api/connect/status                 what is connected + every connection with its last sync
  GET    /api/connect/google/start           -> Google consent screen (drive.file)
  GET    /api/connect/google/callback        <- Google; stores the refresh token encrypted
  GET    /api/connect/google/picker          access token + keys for Google's file picker (or demo file list)
  POST   /api/connect/google/sheets          {spreadsheet_id}  connect a picked responses sheet (and sync it)
  POST   /api/connect/kobo                   {server, token}   connect KoboToolbox (token stored encrypted)
  GET    /api/connect/kobo/forms             forms on the connected Kobo account
  POST   /api/connect/kobo/forms             {form_id}         connect a Kobo form (and sync it)
  POST   /api/connect/<id>/sync              clean now
  POST   /api/connect/sync-all               clean every connection now (batch)
  PATCH  /api/connect/<id>                   {auto, email_summary, recipe_id, name}
  DELETE /api/connect/<id>
  GET    /api/connect/<id>/download          Kobo: latest clean copy (CSV)
  POST   /api/connect/demo/<id>/responses    demo only: simulate new form responses
  DELETE /api/connect/integrations/<google|kobo>   disconnect an account
"""
from __future__ import annotations

import os
import secrets

from flask import Blueprint, jsonify, redirect, render_template, request, send_file, session

from accounts import auth
from accounts.entitlements import effective, pro_required
from accounts.store import get_store
from config import Config
from connectors import google, kobo, sync
from connectors.secret import seal

connect_bp = Blueprint("connect", __name__)
pages_connect_bp = Blueprint("connect_pages", __name__)
MAX_CONNECTIONS = 25


def _uid():
    return auth.current_uid()


def _public(conn: dict) -> dict:
    c = {k: v for k, v in conn.items() if not k.endswith("_enc")}
    if c.get("provider") == "google":
        c["open_url"] = (google.DemoGoogle().sheet_url(c["source_id"]) if google.demo()
                         else f"https://docs.google.com/spreadsheets/d/{c['source_id']}/edit")
    elif c.get("provider") == "kobo":
        c["download_url"] = f"/api/connect/{c['id']}/download"
    return c


@connect_bp.get("/status")
@pro_required
def status():
    store, uid = get_store(), _uid()
    g = store.get_doc(sync.INTEGRATIONS, uid, "google") or {}
    k = store.get_doc(sync.INTEGRATIONS, uid, "kobo") or {}
    return jsonify({
        "google": {"connected": google.demo() or bool(g.get("refresh_enc")), "email": google.DemoGoogle.email if google.demo() else g.get("email"),
                   "configured": google.configured(), "demo": google.demo(),
                   "picker": {"api_key": Config.GOOGLE_API_KEY, "app_id": Config.GOOGLE_APP_ID, "client_id": Config.GOOGLE_CLIENT_ID}},
        "kobo": {"connected": bool(k.get("token_enc") or k.get("demo")), "server": k.get("server"), "demo_available": Config.DEMO_CONNECTORS},
        "connections": [_public(c) for c in store.list_docs(sync.KIND, uid)],
        "sync_minutes": Config.CONNECTOR_SYNC_MINUTES,
    })


# ------------------------------------------------------------------ Google
@connect_bp.get("/google/start")
@pro_required
def google_start():
    if google.demo():
        return redirect("/connect?connected=google")
    if not google.configured():
        return jsonify({"error": "Google connection isn't set up on this server yet."}), 503
    session["g_state"] = secrets.token_urlsafe(24)
    return redirect(google.auth_url(session["g_state"], request.host_url))


@connect_bp.get("/google/callback")
def google_callback():
    """One Google callback (one redirect address to register with Google) for two flows: a person connecting
    Google Forms, and a Super Admin connecting Google Drive as Omixa's file storage (state starts with "st_")."""
    state = request.args.get("state") or ""
    if state.startswith("st_"):
        return _storage_callback(state)
    return _forms_callback()


def _storage_callback(state: str):
    from accounts import staff
    from storage import gdrive
    admin = staff.current_admin()
    if not admin or admin["role"] != staff.SUPER_ADMIN or state != session.pop("storage_state", None) or not request.args.get("code"):
        return redirect("/admin/#system")
    try:
        tok = google.GoogleClient.exchange_code(request.args["code"], request.host_url)
        gdrive.connect(admin["actor"], tok["refresh_token"], tok.get("email"))
    except (google.GoogleError, gdrive.DriveError):
        return redirect("/admin/?storage=error#system")
    return redirect("/admin/?storage=connected#system")


@pro_required
def _forms_callback():
    if request.args.get("state") != session.pop("g_state", None) or not request.args.get("code"):
        return redirect("/connect?error=google")
    try:
        tok = google.GoogleClient.exchange_code(request.args["code"], request.host_url)
    except google.GoogleError:
        return redirect("/connect?error=google")
    get_store().save_doc(sync.INTEGRATIONS, _uid(), "google", {"provider": "google", "email": tok.get("email"),
                                                                "refresh_enc": seal(tok["refresh_token"])})
    return redirect("/connect?connected=google")


@connect_bp.get("/google/picker")
@pro_required
def google_picker():
    if google.demo():
        return jsonify({"demo": True, "files": google.DemoGoogle.files()})
    try:
        cli = sync.google_client(_uid())
        return jsonify({"demo": False, "access_token": cli.access_token(), "api_key": Config.GOOGLE_API_KEY,
                        "app_id": Config.GOOGLE_APP_ID, "client_id": Config.GOOGLE_CLIENT_ID})
    except google.GoogleError as exc:
        return jsonify({"error": str(exc)}), 409


def _too_many(store, uid):
    return len(store.list_docs(sync.KIND, uid)) >= MAX_CONNECTIONS


@connect_bp.post("/google/sheets")
@pro_required
def google_sheet():
    body = request.get_json(silent=True) or {}
    sid = str(body.get("spreadsheet_id") or "").strip()
    if not sid or len(sid) > 200:
        return jsonify({"error": "Pick a Google Sheet first."}), 400
    store, uid = get_store(), _uid()
    if _too_many(store, uid):
        return jsonify({"error": f"You can connect up to {MAX_CONNECTIONS} forms."}), 400
    try:
        cli = sync.google_client(uid)
        meta = cli.spreadsheet(sid)
    except google.GoogleError as exc:
        return jsonify({"error": str(exc)}), 409
    tabs = [t for t in meta["tabs"] if t != google.CLEAN_TAB]
    tab = next((t for t in tabs if t.lower().startswith("form responses")), tabs[0] if tabs else None)
    if not tab:
        return jsonify({"error": "That sheet has no responses tab."}), 400
    conn = store.save_doc(sync.KIND, uid, None, {"provider": "google", "source_id": sid, "tab": tab,
                                                 "name": meta["title"].replace(" (Responses)", ""), "auto": True,
                                                 "email_summary": True, "recipe_id": None, "status": "new"})
    conn = sync.sync_one(uid, conn, True)
    return jsonify({"connection": _public(conn)}), 201


# ------------------------------------------------------------------ Kobo
@connect_bp.post("/kobo")
@pro_required
def kobo_connect():
    body = request.get_json(silent=True) or {}
    store, uid = get_store(), _uid()
    if body.get("demo") and Config.DEMO_CONNECTORS:
        store.save_doc(sync.INTEGRATIONS, uid, "kobo", {"provider": "kobo", "demo": True, "server": "demo"})
        return jsonify({"connected": True, "demo": True})
    token = str(body.get("token") or "").strip()
    try:
        server = kobo.normalise_server(body.get("server") or kobo.DEFAULT_SERVER)
        if not token or len(token) > 200:
            raise kobo.KoboError("Paste your Kobo API token (Account settings > Security).")
        kobo.KoboClient(server, token).forms()
    except kobo.KoboError as exc:
        return jsonify({"error": str(exc)}), 400
    store.save_doc(sync.INTEGRATIONS, uid, "kobo", {"provider": "kobo", "server": server, "token_enc": seal(token)})
    return jsonify({"connected": True})


@connect_bp.get("/kobo/forms")
@pro_required
def kobo_forms():
    try:
        return jsonify({"forms": sync.kobo_client(_uid()).forms()})
    except kobo.KoboError as exc:
        return jsonify({"error": str(exc)}), 409


@connect_bp.post("/kobo/forms")
@pro_required
def kobo_form_connect():
    fid = str((request.get_json(silent=True) or {}).get("form_id") or "").strip()
    store, uid = get_store(), _uid()
    if not fid or len(fid) > 100:
        return jsonify({"error": "Choose a form."}), 400
    if _too_many(store, uid):
        return jsonify({"error": f"You can connect up to {MAX_CONNECTIONS} forms."}), 400
    try:
        name = sync.kobo_client(uid).form_name(fid)
    except kobo.KoboError as exc:
        return jsonify({"error": str(exc)}), 409
    conn = store.save_doc(sync.KIND, uid, None, {"provider": "kobo", "source_id": fid, "name": name, "auto": True,
                                                 "email_summary": True, "recipe_id": None, "status": "new"})
    conn = sync.sync_one(uid, conn, True)
    return jsonify({"connection": _public(conn)}), 201


# ------------------------------------------------------------------ connections
def _get(cid):
    return get_store().get_doc(sync.KIND, _uid(), cid)


@connect_bp.post("/<cid>/sync")
@pro_required
def sync_now(cid):
    conn = _get(cid)
    if not conn:
        return jsonify({"error": "Connection not found"}), 404
    recipe = get_store().get_doc("recipes", _uid(), conn["recipe_id"]) if conn.get("recipe_id") else None
    return jsonify({"connection": _public(sync.sync_one(_uid(), conn, True, recipe))})


@connect_bp.post("/sync-all")
@pro_required
def sync_all():
    store, uid = get_store(), _uid()
    out = []
    for conn in store.list_docs(sync.KIND, uid):
        recipe = store.get_doc("recipes", uid, conn["recipe_id"]) if conn.get("recipe_id") else None
        out.append(_public(sync.sync_one(uid, conn, True, recipe)))
    return jsonify({"connections": out, "synced": len(out)})


@connect_bp.patch("/<cid>")
@pro_required
def update(cid):
    conn = _get(cid)
    if not conn:
        return jsonify({"error": "Connection not found"}), 404
    body = request.get_json(silent=True) or {}
    for k in ("auto", "email_summary"):
        if isinstance(body.get(k), bool):
            conn[k] = body[k]
    if "recipe_id" in body and (body["recipe_id"] is None or isinstance(body["recipe_id"], str)):
        conn["recipe_id"] = body["recipe_id"]
    if isinstance(body.get("name"), str) and body["name"].strip():
        conn["name"] = body["name"].strip()[:120]
    doc = get_store().save_doc(sync.KIND, _uid(), cid, {k: v for k, v in conn.items() if k not in ("id", "created_at", "updated_at")})
    return jsonify({"connection": _public(doc)})


@connect_bp.delete("/<cid>")
@pro_required
def remove(cid):
    from accounts.credits import _h
    ok = get_store().delete_doc(sync.KIND, _uid(), cid)
    try:
        os.unlink(sync.output_path(_h(_uid()), cid))
    except OSError:
        pass
    return (jsonify({"deleted": True}), 200) if ok else (jsonify({"error": "Connection not found"}), 404)


@connect_bp.delete("/integrations/<name>")
@pro_required
def disconnect(name):
    if name not in ("google", "kobo"):
        return jsonify({"error": "Unknown account"}), 404
    get_store().delete_doc(sync.INTEGRATIONS, _uid(), name)
    return jsonify({"disconnected": True})


@connect_bp.get("/<cid>/download")
@pro_required
def download(cid):
    from accounts.credits import _h
    conn = _get(cid)
    path = sync.output_path(_h(_uid()), cid) if conn else None
    if not conn or not os.path.exists(path):
        return jsonify({"error": "No clean copy yet. Press Clean now."}), 404
    return send_file(path, as_attachment=True, download_name=f"{conn['name'][:60]}_clean.csv", mimetype="text/csv")


@connect_bp.post("/demo/<cid>/responses")
@pro_required
def demo_responses(cid):
    if not google.demo():
        return jsonify({"error": "Demo only."}), 404
    conn = _get(cid)
    if not conn or conn.get("provider") != "google":
        return jsonify({"error": "Connection not found"}), 404
    added = google.DemoGoogle.add_responses(conn["source_id"], int((request.get_json(silent=True) or {}).get("n", 5)))
    return jsonify({"added": added})


# ------------------------------------------------------------------ pages
@pages_connect_bp.get("/connect")
def connect_page():
    return render_template("connect.html", demo=google.demo(), google_ready=google.configured() or google.demo())


@pages_connect_bp.get("/connect/demo-sheet/<sid>")
def demo_sheet(sid):
    if not google.demo():
        return jsonify({"error": "Not found"}), 404
    tab = request.args.get("tab", google.CLEAN_TAB)
    title, rows, tabs = google.DemoGoogle.tab(sid, tab)
    if title is None:
        return jsonify({"error": "Not found"}), 404
    return render_template("demo_sheet.html", title=title, rows=rows or [], tabs=tabs, tab=tab, sid=sid)
