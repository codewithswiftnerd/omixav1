"""Omixa Academy: catalogue, learning, instructor tools (/api/academy), the pages, certificate checks and the
Paystack return for course purchases."""
import io
import logging
import re

from flask import Blueprint, jsonify, redirect, render_template, request, send_file

from academy import courses, learning
from accounts import auth
from config import Config
from research import files

logger = logging.getLogger(__name__)
academy_api = Blueprint("academy_api", __name__)
academy_pages = Blueprint("academy_pages", __name__)


def _err(exc):
    return jsonify({"error": exc.message, **getattr(exc, "extra", {})}), exc.status


def _body():
    return request.get_json(silent=True) or {}


def _optional_user():
    uid = auth.current_uid()
    if not uid:
        return None
    user, err = auth.current_user_record()
    return None if err else user


def _base_url():
    return Config.PUBLIC_BASE_URL or request.host_url.rstrip("/")


def _client():
    from routes import billing
    return billing._client


# ------------------------------------------------------------------ catalogue and learning
@academy_api.get("/")
def catalogue():
    user = _optional_user()
    return jsonify({"courses": courses.catalogue(request.args.get("category") or None), "categories": courses.categories(),
                    "levels": list(courses.LEVELS.items()), "signed_in": bool(user),
                    "mine": learning.my_courses(user["uid"]) if user else [],
                    "is_instructor": courses.is_instructor(user)}), 200


@academy_api.get("/courses/<cid>")
def course(cid):
    user = _optional_user()
    try:
        if user:
            v = learning.learn_view(user, cid[:40])
        else:
            c = courses.get(cid[:40])
            if c["status"] != "published":
                raise courses.CourseError("Course not found.", 404)
            v = {**courses.public_outline(c, set()), "enrolled": False, "enrollment": None, "submissions": []}
        from accounts import features
        v["pro_member"] = bool(user and features.tier(user) == "pro")
        v["signed_in"] = bool(user)
        return jsonify({"course": v}), 200
    except (courses.CourseError, learning.LearnError) as exc:
        return _err(exc)


def _learner():
    return auth.current_user_record()


@academy_api.post("/courses/<cid>/enroll")
def enroll(cid):
    user, err = _learner()
    if err:
        return err
    try:
        learning.enroll(user, cid[:40])
        return jsonify({"ok": True}), 201
    except (courses.CourseError, learning.LearnError) as exc:
        return _err(exc)


@academy_api.post("/courses/<cid>/buy")
def buy(cid):
    user, err = _learner()
    if err:
        return err
    from accounts import paystack
    if not paystack.payments_configured():
        return jsonify({"error": "Payments are not available yet."}), 503
    if not user.get("email"):
        return jsonify({"error": "Your account needs an email address to pay."}), 400
    try:
        return jsonify(learning.start_payment(user, cid[:40], _client(), _base_url() + "/academy/pay/return")), 200
    except (courses.CourseError, learning.LearnError) as exc:
        return _err(exc)
    except Exception:
        logger.exception("Paystack initialize failed for a course")
        return jsonify({"error": "Could not start the payment. Please try again."}), 502


@academy_api.post("/courses/<cid>/lessons/<lid>/done")
def done(cid, lid):
    user, err = _learner()
    if err:
        return err
    try:
        e = learning.mark_done(user, cid[:40], lid[:20])
        return jsonify({"enrollment": learning._summary(courses.get(cid), e)}), 200
    except (courses.CourseError, learning.LearnError) as exc:
        return _err(exc)


@academy_api.post("/courses/<cid>/lessons/<lid>/quiz")
def quiz(cid, lid):
    user, err = _learner()
    if err:
        return err
    try:
        return jsonify(learning.answer_quiz(user, cid[:40], lid[:20], _body().get("answers") or {})), 200
    except (courses.CourseError, learning.LearnError) as exc:
        return _err(exc)


@academy_api.post("/courses/<cid>/lessons/<lid>/assignment")
def assignment(cid, lid):
    user, err = _learner()
    if err:
        return err
    try:
        meta = None
        f = request.files.get("file")
        text = request.form.get("text") if request.files or request.form else _body().get("text")
        if f and f.filename:
            ext = files.ext_of(f.filename)
            try:
                fid = files.put(cid[:16], ext, f.read(files.MAX_BYTES + 1))
            except ValueError as exc:
                raise learning.LearnError(str(exc))
            meta = {"id": fid, "ext": ext, "name": f.filename[:140]}
        s = learning.submit_assignment(user, cid[:40], lid[:20], text, meta)
        return jsonify({"submission": {k: s.get(k) for k in ("id", "status", "created_at")}}), 201
    except (courses.CourseError, learning.LearnError) as exc:
        return _err(exc)


@academy_api.get("/courses/<cid>/lessons/<lid>/file")
def material(cid, lid):
    user = _optional_user()
    try:
        c = courses.get(cid[:40])
        lesson = learning._lesson(c, lid[:20])
        if lesson["type"] != "material":
            raise learning.LearnError("Not found.", 404)
        allowed = lesson.get("preview") or (user and (learning.enrollment(user["uid"], cid) or user["uid"] in (c.get("instructors") or [])))
        if not allowed:
            raise learning.LearnError("Enrol to download this.", 403)
        f = lesson["file"]
        data = files.get(c["id"], f["id"], f["ext"])
    except (courses.CourseError, learning.LearnError) as exc:
        return _err(exc)
    return send_file(io.BytesIO(data), as_attachment=True, download_name=f["name"])


@academy_api.get("/certificates/<cert_id>")
def certificate(cert_id):
    try:
        rec = learning.certificate(cert_id[:30])
    except learning.LearnError as exc:
        return _err(exc)
    return jsonify({"certificate": {k: rec.get(k) for k in ("id", "name", "course_title", "instructors", "issued_at", "lessons")}}), 200


@academy_api.get("/certificates/<cert_id>.pdf")
def certificate_pdf(cert_id):
    try:
        rec = learning.certificate(cert_id[:30])
    except learning.LearnError as exc:
        return _err(exc)
    pdf = learning.certificate_pdf(rec, f"{_base_url()}/academy/certificate/{rec['id']}")
    return send_file(io.BytesIO(pdf), mimetype="application/pdf", as_attachment=True, download_name=f"Omixa Academy certificate {rec['id']}.pdf")


# ------------------------------------------------------------------ instructors
def _instructor():
    user, err = auth.current_user_record()
    if err:
        return None, err
    if not courses.is_instructor(user):
        return None, (jsonify({"error": "This is for Omixa Academy instructors.", "not_instructor": True}), 403)
    return user, None


@academy_api.get("/teach")
def teach_list():
    user, err = _instructor()
    if err:
        return err
    rows = [c for c in courses.all_courses() if user["uid"] in (c.get("instructors") or [])]
    return jsonify({"courses": [courses.card(c) | {"review_note": c.get("review_note")} for c in rows], "categories": courses.categories()}), 200


@academy_api.post("/teach")
def teach_create():
    user, err = _instructor()
    if err:
        return err
    b = _body()
    try:
        return jsonify({"course": courses.card(courses.create(user, b.get("title"), b.get("category") or "", b.get("price") or 0))}), 201
    except courses.CourseError as exc:
        return _err(exc)


@academy_api.get("/teach/<cid>")
def teach_get(cid):
    user, err = _instructor()
    if err:
        return err
    try:
        c = courses.editable(user, cid[:40])
    except courses.CourseError as exc:
        return _err(exc)
    keep = ("id", "title", "summary", "description", "category", "level", "price", "included_in_pro", "status", "sections", "review_note")
    return jsonify({"course": {k: c.get(k) for k in keep}, "categories": courses.categories(), "levels": list(courses.LEVELS.items()),
                    "lesson_types": list(courses.LESSON_TYPES.items()), "problems": courses.publish_problems(c)}), 200


@academy_api.post("/teach/<cid>")
def teach_save(cid):
    user, err = _instructor()
    if err:
        return err
    try:
        c = courses.save(user, cid[:40], _body())
        return jsonify({"course": {k: c.get(k) for k in ("id", "status", "sections")}, "problems": courses.publish_problems(c)}), 200
    except courses.CourseError as exc:
        return _err(exc)


@academy_api.post("/teach/<cid>/review")
def teach_review(cid):
    user, err = _instructor()
    if err:
        return err
    try:
        return jsonify({"course": courses.card(courses.submit_for_review(user, cid[:40]))}), 200
    except courses.CourseError as exc:
        return _err(exc)


@academy_api.post("/teach/<cid>/material")
def teach_material(cid):
    user, err = _instructor()
    if err:
        return err
    try:
        c = courses.editable(user, cid[:40])
        f = request.files.get("file")
        if not f or not f.filename:
            raise courses.CourseError("Choose a file.")
        ext = files.ext_of(f.filename)
        data = f.read(files.MAX_BYTES + 1)
        try:
            fid = files.put(c["id"], ext, data)
        except ValueError as exc:
            raise courses.CourseError(str(exc))
        return jsonify({"file": {"id": fid, "ext": ext, "name": f.filename[:140], "size": len(data)}}), 201
    except courses.CourseError as exc:
        return _err(exc)


@academy_api.get("/teach/<cid>/learners")
def teach_learners(cid):
    user, err = _instructor()
    if err:
        return err
    try:
        return jsonify({"learners": learning.learners(user, cid[:40]), "submissions": learning.to_mark(user, cid[:40])}), 200
    except courses.CourseError as exc:
        return _err(exc)


@academy_api.post("/teach/submissions/<sid>/grade")
def teach_grade(sid):
    user, err = _instructor()
    if err:
        return err
    b = _body()
    try:
        s = learning.grade(user, sid[:40], str(b.get("status") or ""), b.get("feedback"))
        return jsonify({"submission": {k: s.get(k) for k in ("id", "status", "feedback")}}), 200
    except (courses.CourseError, learning.LearnError) as exc:
        return _err(exc)


@academy_api.get("/teach/submissions/<sid>/file")
def teach_submission_file(sid):
    user, err = _instructor()
    if err:
        return err
    from accounts.store import get_store
    s = get_store().rec_get(learning.SUBMIT, sid[:40])
    try:
        if not s or not s.get("file"):
            raise learning.LearnError("Not found.", 404)
        courses.editable(user, s["course"])
        data = files.get(s["course"][:16], s["file"]["id"], s["file"]["ext"])
    except (courses.CourseError, learning.LearnError) as exc:
        return _err(exc)
    return send_file(io.BytesIO(data), as_attachment=True, download_name=s["file"]["name"])


# ------------------------------------------------------------------ pages
@academy_pages.get("/academy")
def page_catalogue():
    return render_template("academy.html")


@academy_pages.get("/academy/learn/<cid>")
def page_learn(cid):
    return render_template("academy_learn.html", cid=cid[:40])


@academy_pages.get("/academy/teach")
def page_teach():
    return render_template("academy_teach.html", cid="")


@academy_pages.get("/academy/teach/<cid>")
def page_teach_course(cid):
    return render_template("academy_teach.html", cid=cid[:40])


@academy_pages.get("/academy/certificate/<cert_id>")
def page_certificate(cert_id):
    return render_template("academy_certificate.html", cert_id=re.sub(r"[^A-Z0-9-]", "", cert_id.upper())[:30])


@academy_pages.get("/academy/pay/return")
def pay_return():
    from accounts.store import get_store
    reference = (request.args.get("reference") or request.args.get("trxref") or "").strip()
    uid = auth.current_uid()
    store = get_store()
    rec = store.get_payment(reference) if reference and store else None
    if not uid or not rec or rec.get("uid") != uid or rec.get("kind") != "academy":
        return redirect("/academy?payment=unknown")
    try:
        data = _client().verify(reference)
    except Exception:
        return redirect(f"/academy/learn/{rec['course']}?payment=pending")
    if (data.get("metadata") or {}).get("uid") != uid:
        return redirect("/academy?payment=unknown")
    if data.get("status") == "success":
        learning.apply_payment(store, data)
        return redirect(f"/academy/learn/{rec['course']}?payment=success")
    return redirect(f"/academy/learn/{rec['course']}?payment=failed")
