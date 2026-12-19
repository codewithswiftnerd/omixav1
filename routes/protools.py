"""Pro tools on a cleaned file, plus the free one-click preview of all of them.

  GET  /api/pro/<job>/preview          free: what each Pro tool would give for THIS file (first table, sample answer...)
  GET  /api/pro/<job>/thesis.docx      Pro: thesis pack (Word)
  GET  /api/pro/<job>/codebook.xlsx    Pro: codebook
  GET  /api/pro/<job>/export.dta       Pro: Stata (opens in SPSS too)
  GET  /api/pro/<job>/spss.zip         Pro: SPSS bundle (data + syntax with labels)
  POST /api/pro/<job>/certificate      Pro: cleaning certificate (PDF)
  POST /api/pro/<job>/ask              Free: 2 questions per file; Pro: unlimited
  GET  /api/verify/<cert>              public: certificate record (counts + fingerprint, no data)
  GET  /verify/<cert>                  public page: drop the file in, the browser checks the fingerprint locally
"""
from __future__ import annotations

import io
import logging

from flask import Blueprint, jsonify, render_template, request, send_file, session

import db as metadata_db
from accounts import auth
from accounts.entitlements import effective
from accounts.store import get_store
from config import Config
from protools import ask as ask_mod
from protools import certificate, exports, thesis
from protools.loader import NotReady, cleaned_bytes, load_cleaned
from utils.file_handler import is_valid_job_id, job_owner_hash
from utils.session import current_session_hash, owns

protools_bp = Blueprint("protools", __name__)
verify_bp = Blueprint("verify", __name__)
logger = logging.getLogger("omixa.protools")
FREE_QUESTIONS_PER_FILE = 2

_NOT_FOUND = ({"error": "This file has expired or isn't yours. Clean it again to use this."}, 404)


def _is_pro() -> bool:
    uid = auth.current_uid()
    if not uid:
        return False
    try:
        store = get_store()
        user = store.get_user(uid) if store is not None else None
        return bool(user and effective(user)["is_pro"])
    except Exception:
        return False


def _owned(job_id: str) -> bool:
    if not is_valid_job_id(job_id):
        return False
    owner = job_owner_hash(job_id) or (metadata_db.get_job(job_id) or {}).get("session_hash")
    return owns(owner)


def _load(job_id):
    if not _owned(job_id):
        return None, (jsonify(_NOT_FOUND[0]), _NOT_FOUND[1])
    try:
        return load_cleaned(job_id), None
    except NotReady as exc:
        return None, (jsonify({"error": str(exc)}), 409)


def _feature_gate(feature: str):
    """For features that are free today: allowed unless a plan change has moved them to Pro (after 30 days'
    notice) and this account has no grace. Records first use, which decides grace if that ever happens."""
    from accounts import features
    uid = auth.current_uid()
    user = None
    if uid:
        try:
            user = get_store().get_user(uid)
        except Exception:
            user = None
    if not features.can(user, feature):
        return jsonify({"error": "This now comes with Omixa Pro.", "upgrade_required": True}), 402
    if user:
        features.use(user, feature)
    return None


def _pro_gate():
    if not _is_pro():
        return jsonify({"error": "This comes with Omixa Pro.", "upgrade_required": True}), 402
    return None


def _stem(job_id: str) -> str:
    name = metadata_db.get_job_filename(job_id) or "data"
    return name.rsplit(".", 1)[0][:60] or "data"


# ------------------------------------------------------------------ free one-click preview
@protools_bp.get("/<job_id>/preview")
def preview(job_id):
    df, err = _load(job_id)
    if err:
        return err
    pro = _is_pro()
    asker = ask_mod.Asker(df)
    sugg = asker.suggestions()
    sample = asker.answer(sugg[0]) if sugg else None
    rows = exports.codebook_rows(df)
    job = metadata_db.get_job(job_id) or {}
    plain = metadata_db.get_plain(job_id) or {}
    return jsonify({
        "is_pro": pro,
        "thesis": thesis.preview(df),
        "codebook": {"columns": exports.CODEBOOK_COLUMNS, "rows": rows[:3], "total": len(rows)},
        "ask": {"suggestions": sugg, "sample": {"question": sugg[0], **sample} if sample else None,
                "free_left": max(0, FREE_QUESTIONS_PER_FILE - session.get("asked", {}).get(job_id, 0)) if not pro else None},
        "certificate": {"rows_in": job.get("rows_in"), "rows_out": job.get("rows_out"),
                        "score_before": plain.get("before"), "score_after": plain.get("after"),
                        "fixed": [x.get("text") for x in plain.get("fixed", [])][:4]},
        "exports": {"free": ["SPSS (.sav)", "SPSS syntax (.sps + data)"], "pro": ["Stata (.dta)", "Codebook (.xlsx)"]},
    })


# ------------------------------------------------------------------ Pro downloads
def _download(data: bytes, name: str, mime: str):
    return send_file(io.BytesIO(data), as_attachment=True, download_name=name, mimetype=mime)


@protools_bp.get("/<job_id>/thesis.docx")
def thesis_docx(job_id):
    df, err = _load(job_id)
    if err:
        return err
    gate = _pro_gate()
    if gate:
        return gate
    return _download(thesis.build_docx(df, metadata_db.get_job_filename(job_id) or "dataset"),
                     f"{_stem(job_id)}_thesis_pack.docx",
                     "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@protools_bp.get("/<job_id>/codebook.xlsx")
def codebook(job_id):
    df, err = _load(job_id)
    if err:
        return err
    gate = _pro_gate()
    if gate:
        return gate
    return _download(exports.codebook_xlsx(df, metadata_db.get_job_filename(job_id) or "dataset"),
                     f"{_stem(job_id)}_codebook.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@protools_bp.get("/<job_id>/export.dta")
def stata(job_id):
    df, err = _load(job_id)
    if err:
        return err
    gate = _pro_gate()
    if gate:
        return gate
    return _download(exports.stata_dta(df), f"{_stem(job_id)}.dta", "application/x-stata-dta")


@protools_bp.get("/<job_id>/spss.sav")
def spss_file(job_id):
    """Free: a ready SPSS file with labels (accounts/features.py, "data.spss")."""
    df, err = _load(job_id)
    if err:
        return err
    gate = _feature_gate("data.spss")
    if gate:
        return gate
    return _download(exports.spss_sav(df, metadata_db.get_job_filename(job_id) or "dataset"),
                     f"{_stem(job_id)}.sav", "application/x-spss-sav")


@protools_bp.get("/<job_id>/spss.zip")
def spss(job_id):
    """Free: SPSS syntax file plus coded data, for people who prefer to run the import themselves."""
    df, err = _load(job_id)
    if err:
        return err
    gate = _feature_gate("data.spss")
    if gate:
        return gate
    return _download(exports.spss_bundle(df, metadata_db.get_job_filename(job_id) or "dataset"),
                     f"{_stem(job_id)}_spss.zip", "application/zip")


@protools_bp.post("/<job_id>/certificate")
def make_certificate(job_id):
    df, err = _load(job_id)
    if err:
        return err
    gate = _pro_gate()
    if gate:
        return gate
    data = cleaned_bytes(job_id)
    job = metadata_db.get_job(job_id) or {}
    cid = certificate.new_id()
    rec = certificate.record(cid, data, metadata_db.get_job_filename(job_id) or "dataset", job,
                             metadata_db.get_plain(job_id), len(df.columns), current_session_hash())
    metadata_db.save_certificate(rec)
    base = (Config.PUBLIC_BASE_URL or request.host_url).rstrip("/")
    pdf = certificate.build_pdf(rec, f"{base}/verify/{cid}")
    return _download(pdf, f"Omixa_certificate_{cid}.pdf", "application/pdf")


# ------------------------------------------------------------------ ask your data
@protools_bp.post("/<job_id>/ask")
def ask(job_id):
    df, err = _load(job_id)
    if err:
        return err
    q = (request.get_json(silent=True) or {}).get("question", "")
    if not isinstance(q, str) or len(q) > 300:
        return jsonify({"error": "Ask a short question (up to 300 characters)."}), 400
    pro = _is_pro()
    if not pro:
        asked = dict(session.get("asked", {}))
        if asked.get(job_id, 0) >= FREE_QUESTIONS_PER_FILE:
            return jsonify({"error": "You've used the free questions for this file. Ask as many as you like with Omixa Pro.",
                            "upgrade_required": True}), 402
        asked[job_id] = asked.get(job_id, 0) + 1
        session["asked"] = dict(list(asked.items())[-20:])
    out = ask_mod.Asker(df).answer(q)
    if not pro:
        out["free_left"] = FREE_QUESTIONS_PER_FILE - session["asked"][job_id]
    return jsonify(out)


# ------------------------------------------------------------------ public verification
@verify_bp.get("/api/verify/<cert_id>")
def verify_api(cert_id):
    rec = metadata_db.get_certificate(cert_id.upper()[:20])
    if not rec:
        return jsonify({"error": "No certificate with that ID."}), 404
    rec.pop("owner_hash", None)
    return jsonify(rec)


@verify_bp.get("/verify/<cert_id>")
def verify_page(cert_id):
    rec = metadata_db.get_certificate(cert_id.upper()[:20])
    if rec:
        rec.pop("owner_hash", None)
    return render_template("verify.html", cert=rec, cert_id=cert_id.upper()[:20]), (200 if rec else 404)
