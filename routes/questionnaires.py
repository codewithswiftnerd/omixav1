"""Questionnaire builder: owner pages + JSON API (/api/questionnaires) and the public form (/f/<id>, /api/f/<id>).

Owners must be signed in. Respondents need no account. Response contents are only ever served to the owner;
the admin dashboard never reads them."""
from __future__ import annotations

import re
import time

from flask import Blueprint, Response, jsonify, render_template, request

from accounts import auth, features
from accounts.store import get_store, store_error
from questionnaires import export, model, service
from utils import security

qnr_api = Blueprint("questionnaires_api", __name__)
qnr_pages = Blueprint("questionnaires_pages", __name__)
form_api = Blueprint("form_api", __name__)

MAX_BODY = 400_000
SUMMARY_LIMIT = 5000


def _err(exc: service.QError):
    return jsonify({"error": exc.message, **exc.extra}), exc.status


def _owner():
    user, err = auth.current_user_record()
    return user, err


def _json_body():
    if (request.content_length or 0) > MAX_BODY:
        raise service.QError("That's too much to save at once.", 413)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise service.QError("Nothing to save.")
    return body


# ------------------------------------------------------------------------------------------------ pages

@qnr_pages.get("/questionnaires")
def list_page():
    return render_template("questionnaires.html")


@qnr_pages.get("/questionnaires/<qid>")
def edit_page(qid):
    return render_template("questionnaire_edit.html", qid=qid, types=model.TYPES)


@qnr_pages.get("/f/<public_id>")
def public_form(public_id):
    store = get_store()
    preview = request.args.get("preview") == "1"
    state, title, reason, branding = "open", "Questionnaire", None, True
    try:
        if store is None:
            raise service.QError(store_error(), 503)
        link, doc, owner = service.load_public(store, public_id)
        title = doc.get("title") or title
        reason = service.closed_reason(store, link, doc, owner)
        branding = not ((doc.get("settings") or {}).get("hide_branding") and features.can(owner, "forms.hide_branding"))
        if preview and auth.current_uid() == link["uid"]:
            state, reason = "preview", None
        elif reason:
            state = "closed"
        elif (doc.get("settings") or {}).get("one_per_device") and request.cookies.get(f"omx_f_{public_id}"):
            state, reason = "closed", "You've already answered this questionnaire on this device. Thank you."
    except service.QError as exc:
        state, reason = "missing", exc.message if exc.status != 404 else "This questionnaire doesn't exist, or the link is incomplete."
    resp = Response(render_template("form_public.html", public_id=public_id, state=state, reason=reason, title=title,
                                    branding=branding),
                    status=404 if state == "missing" else 200)
    resp.headers["X-Robots-Tag"] = "noindex"
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ------------------------------------------------------------------------------------------------ owner API

@qnr_api.get("/")
def list_mine():
    user, err = _owner()
    if err:
        return err
    return jsonify({**service.list_for(get_store(), user), "types": model.TYPES})


@qnr_api.post("/")
def create():
    user, err = _owner()
    if err:
        return err
    try:
        body = request.get_json(silent=True) or {}
        raw = {"title": body.get("title") or "Untitled questionnaire", "questions": []}
        return jsonify({"questionnaire": service.create(get_store(), user, raw)}), 201
    except service.QError as exc:
        return _err(exc)


@qnr_api.get("/<qid>")
def get_one(qid):
    user, err = _owner()
    if err:
        return err
    try:
        store = get_store()
        doc = service.with_counts(store, service.get_owned(store, user["uid"], qid))
        return jsonify({"questionnaire": doc, "url": public_url(doc["public_id"]),
                        "types": model.TYPES, "limits": service.limits(user, store),
                        "plan": features.plan_summary(user)})
    except service.QError as exc:
        return _err(exc)


@qnr_api.put("/<qid>")
def save(qid):
    user, err = _owner()
    if err:
        return err
    try:
        return jsonify({"questionnaire": service.save(get_store(), user, qid, _json_body())})
    except service.QError as exc:
        return _err(exc)


@qnr_api.post("/<qid>/status")
def status(qid):
    user, err = _owner()
    if err:
        return err
    try:
        to = (request.get_json(silent=True) or {}).get("status")
        return jsonify({"questionnaire": service.set_status(get_store(), user, qid, to)})
    except service.QError as exc:
        return _err(exc)


@qnr_api.post("/<qid>/duplicate")
def duplicate(qid):
    user, err = _owner()
    if err:
        return err
    try:
        return jsonify({"questionnaire": service.duplicate(get_store(), user, qid)}), 201
    except service.QError as exc:
        return _err(exc)


@qnr_api.delete("/<qid>")
def delete(qid):
    user, err = _owner()
    if err:
        return err
    try:
        service.delete(get_store(), user["uid"], qid)
        return jsonify({"deleted": True})
    except service.QError as exc:
        return _err(exc)


@qnr_api.get("/<qid>/responses")
def responses(qid):
    user, err = _owner()
    if err:
        return err
    try:
        limit = min(max(int(request.args.get("limit", 25)), 1), 100)
        offset = max(int(request.args.get("offset", 0)), 0)
    except ValueError:
        return jsonify({"error": "limit and offset must be numbers"}), 400
    store = get_store()
    try:
        doc = service.with_counts(store, service.get_owned(store, user["uid"], qid))
    except service.QError as exc:
        return _err(exc)
    items = store.list_responses(user["uid"], qid, limit=limit, offset=offset)
    qs = {q["id"]: q for q in doc["questions"]}
    for r in items:
        r["labels"] = {k: model.answer_label(qs[k], v) for k, v in (r.get("answers") or {}).items() if k in qs}
    return jsonify({"responses": items, "total": doc["responses"], "limit": limit, "offset": offset})


@qnr_api.get("/<qid>/summary")
def summary(qid):
    user, err = _owner()
    if err:
        return err
    store = get_store()
    try:
        doc = service.with_counts(store, service.get_owned(store, user["uid"], qid))
    except service.QError as exc:
        return _err(exc)
    try:
        tz = max(-900, min(900, int(request.args.get("tz", 0))))
    except ValueError:
        tz = 0
    items = store.list_responses(user["uid"], qid, limit=SUMMARY_LIMIT, offset=0)
    filtered, described = export.filter_responses(doc, items, request.args.get("filter_q"), request.args.get("filter_v"))
    return jsonify({"summary": export.summary(doc, filtered), "overview": export.overview(filtered, tz),
                    "based_on": len(items), "total": doc["responses"], "filter": described, "matched": len(filtered)})


@qnr_api.delete("/<qid>/responses/<rid>")
def delete_response(qid, rid):
    user, err = _owner()
    if err:
        return err
    store = get_store()
    try:
        doc = service.get_owned(store, user["uid"], qid)
    except service.QError as exc:
        return _err(exc)
    if not re.fullmatch(r"[a-f0-9]{8,40}", rid or "") or not store.delete_response(user["uid"], qid, doc["public_id"], rid):
        return jsonify({"error": "That response doesn't exist."}), 404
    return jsonify({"deleted": True})


@qnr_api.post("/<qid>/responses/delete-all")
def delete_all_responses(qid):
    user, err = _owner()
    if err:
        return err
    store = get_store()
    try:
        doc = service.get_owned(store, user["uid"], qid)
    except service.QError as exc:
        return _err(exc)
    body = request.get_json(silent=True) or {}
    if (body.get("confirm") or "").strip().lower() != "delete":
        return jsonify({"error": "Type DELETE to confirm."}), 400
    return jsonify({"deleted": store.delete_all_responses(user["uid"], qid, doc["public_id"])})


@qnr_api.get("/<qid>/export.<fmt>")
def download(qid, fmt):
    user, err = _owner()
    if err:
        return err
    if fmt not in ("csv", "xlsx", "sav"):
        return jsonify({"error": "Choose csv, xlsx or sav."}), 400
    store = get_store()
    try:
        doc = service.get_owned(store, user["uid"], qid)
    except service.QError as exc:
        return _err(exc)
    items = store.all_responses(user["uid"], qid)
    use_vars = request.args.get("headers") == "vars"
    safe = re.sub(r"[^A-Za-z0-9 _-]+", "", doc.get("title") or "responses").strip()[:60] or "responses"
    name = f"{safe} - responses {time.strftime('%Y-%m-%d')}.{fmt}"
    if fmt == "sav":
        if not features.can(user, "forms.spss"):
            return jsonify({"error": "SPSS files now come with Omixa Pro. CSV and Excel stay free.", "upgrade_required": True}), 402
        features.use(user, "forms.spss")
        from questionnaires import spss
        data, mime = spss.write_sav(doc, items), "application/x-spss-sav"
    elif fmt == "csv":
        data, mime = export.to_csv(doc, items, use_vars), "text/csv; charset=utf-8"
    else:
        data, mime = export.to_xlsx(doc, items, use_vars), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(data, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@qnr_api.post("/<qid>/to-data")
def to_data(qid):
    """Omixa Forms -> Omixa Data: the responses become a normal cleaning job (question titles as column names),
    so the cleaner, the daily allowance and every Data tool work on them as on an uploaded file."""
    user, err = _owner()
    if err:
        return err
    if not features.can(user, "forms.to_data"):
        return jsonify({"error": "Sending responses to Omixa Data now comes with Omixa Pro.", "upgrade_required": True}), 402
    features.use(user, "forms.to_data")
    store = get_store()
    try:
        doc = service.get_owned(store, user["uid"], qid)
    except service.QError as exc:
        return _err(exc)
    items = store.all_responses(user["uid"], qid)
    if not items:
        return jsonify({"error": "There are no responses to clean yet."}), 400
    data = export.to_csv(doc, items, meta=False, bom=False)
    from routes.upload import job_from_bytes
    safe = re.sub(r"[^A-Za-z0-9 _-]+", "", doc.get("title") or "responses").strip()[:60] or "responses"
    job_id = job_from_bytes(data, "csv", f"{safe} responses.csv", user["uid"])
    if not job_id:
        return jsonify({"error": "Could not prepare the responses for cleaning. Please try again."}), 503
    from urllib.parse import quote
    name = f"{safe} responses.csv"
    return jsonify({"job_id": job_id, "filename": name, "rows": len(items),
                    "url": f"/?job={job_id}&name={quote(name)}&size={len(data)}#tool"}), 201


def public_url(public_id: str) -> str:
    from config import Config
    base = (getattr(Config, "PUBLIC_BASE_URL", "") or request.host_url).rstrip("/")
    return f"{base}/f/{public_id}"


@qnr_api.get("/<qid>/qr.svg")
def qr_code(qid):
    user, err = _owner()
    if err:
        return err
    try:
        doc = service.get_owned(get_store(), user["uid"], qid)
    except service.QError as exc:
        return _err(exc)
    from utils import qr
    svg = qr.to_svg(public_url(doc["public_id"]))
    headers = {"Cache-Control": "private, max-age=3600"}
    if request.args.get("download") == "1":
        headers["Content-Disposition"] = 'attachment; filename="questionnaire-qr.svg"'
    return Response(svg, mimetype="image/svg+xml", headers=headers)


# ------------------------------------------------------------------------------------------------ respondents

@form_api.get("/<public_id>")
def form_definition(public_id):
    store = get_store()
    if store is None:
        return jsonify({"error": store_error()}), 503
    try:
        link, doc, owner = service.load_public(store, public_id)
    except service.QError as exc:
        return _err(exc)
    preview = request.args.get("preview") == "1" and auth.current_uid() == link["uid"]
    reason = None if preview else service.closed_reason(store, link, doc, owner)
    if reason:
        return jsonify({"error": reason, "closed": True}), 409
    resp = jsonify({"form": model.public_view(doc), "preview": preview})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@form_api.post("/<public_id>/responses")
def form_submit(public_id):
    store = get_store()
    if store is None:
        return jsonify({"error": store_error()}), 503
    if (request.content_length or 0) > MAX_BODY:
        return jsonify({"error": "That response is too large."}), 413
    allowed, retry = security.check_limit("form_submit", security.client_key(), _per_10_min(), 600)
    if not allowed:
        return jsonify({"error": "Too many responses from this connection. Please wait a few minutes."}), 429, {"Retry-After": str(retry)}
    body = request.get_json(silent=True) or {}
    if body.get("website"):            # hidden field people never see; bots fill it in
        return jsonify({"thank_you": "Thank you."}), 200
    try:
        link, doc, _ = service.load_public(store, public_id)
        if (doc.get("settings") or {}).get("one_per_device") and request.cookies.get(f"omx_f_{public_id}"):
            return jsonify({"error": "You've already answered this questionnaire on this device.", "closed": True}), 409
        result = service.submit(store, public_id, body, request.headers.get("User-Agent", ""))
    except service.QError as exc:
        return _err(exc)
    resp = jsonify(result)
    if (doc.get("settings") or {}).get("one_per_device"):
        resp.set_cookie(f"omx_f_{public_id}", "1", max_age=3600 * 24 * 365, httponly=True, samesite="Lax",
                        secure=request.is_secure, path="/")
    return resp, 201


def _per_10_min():
    from config import Config
    return Config.QNR_SUBMITS_PER_10_MIN
