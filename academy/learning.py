"""Omixa Academy learning: enrolment (free, paid through Paystack, or included in Pro), progress, quizzes,
assignments, completion and certificates anyone can verify.

  academy_enrollments/<cid>__<uid>  course, uid, name, email, source (free|paid|pro|staff), payment,
                                    done [lesson ids], quizzes {lesson: {best, attempts, passed}}, completed_at, certificate
  academy_submissions/<id>          course, lesson, uid, name, text, file, status (submitted|approved|needs_work),
                                    feedback, graded_by
  academy_certificates/<id>         course, course_title, uid, name, instructors, issued_at, lessons

A course is complete when every lesson is done, every quiz is passed and every assignment is approved.
"""
from __future__ import annotations

import io
import secrets
import time
from typing import Optional

from academy import courses

ENROLL, SUBMIT, CERTS = "academy_enrollments", "academy_submissions", "academy_certificates"
MAX_QUIZ_ATTEMPTS = 10


class LearnError(Exception):
    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.message, self.status, self.extra = message, status, extra


def _store():
    from accounts.store import get_store
    return get_store()


def _audit(actor, action, target, **meta):
    try:
        import db as metadata_db
        metadata_db.audit(actor, action, target, meta=meta or None)
    except Exception:
        pass


def _eid(cid, uid):
    return f"{cid}__{uid}"


def enrollment(uid: str, cid: str) -> Optional[dict]:
    return _store().rec_get(ENROLL, _eid(cid, uid))


def my_courses(uid: str) -> list[dict]:
    out = []
    for e in _store().rec_find(ENROLL, {"uid": uid}, limit=500):
        try:
            c = courses.get(e["course"])
        except courses.CourseError:
            continue
        total = len(courses.lessons(c))
        out.append({**courses.card(c), "progress": progress_pct(c, e), "done": len(set(e.get("done") or []) & {l["id"] for l in courses.lessons(c)}),
                    "total": total, "completed_at": e.get("completed_at"), "certificate": e.get("certificate"), "enrolled_at": e.get("created_at")})
    return sorted(out, key=lambda r: -(r["enrolled_at"] or 0))


def progress_pct(c: dict, e: dict) -> int:
    ids = [l["id"] for l in courses.lessons(c)]
    return round(100 * len(set(e.get("done") or []) & set(ids)) / len(ids)) if ids else 0


# ---------------------------------------------------------------- enrolling

def _create(user: dict, c: dict, source: str, payment: Optional[dict] = None) -> dict:
    e = _store().rec_put(ENROLL, _eid(c["id"], user["uid"]), {
        "course": c["id"], "uid": user["uid"], "name": user.get("name"), "email": user.get("email"), "source": source,
        "payment": payment, "done": [], "quizzes": {}, "completed_at": None, "certificate": None})
    _audit(user["uid"], "academy.enrolled", c["id"], source=source)
    return e


def enroll(user: dict, cid: str) -> dict:
    """Free courses, and courses included in Pro for Pro members. Paid courses go through start_payment."""
    from accounts import features
    c = courses.get(cid)
    if c["status"] != "published":
        raise LearnError("This course isn't open yet.", 404)
    if enrollment(user["uid"], cid):
        raise LearnError("You’re already enrolled.", 409)
    if not c.get("price"):
        return _create(user, c, "free")
    if c.get("included_in_pro") and features.tier(user) == "pro":
        return _create(user, c, "pro")
    raise LearnError("This course is paid. Use Buy to enrol.", 402, price=c["price"])


def start_payment(user: dict, cid: str, client, callback_url: str) -> dict:
    import uuid
    c = courses.get(cid)
    if c["status"] != "published" or not c.get("price"):
        raise LearnError("This course can’t be bought.")
    if enrollment(user["uid"], cid):
        raise LearnError("You’re already enrolled.", 409)
    reference = "omxa_" + uuid.uuid4().hex
    kobo = int(c["price"]) * 100
    data = client.initialize_payment(email=user["email"], amount_kobo=kobo, reference=reference, callback_url=callback_url,
                                     metadata={"uid": user["uid"], "kind": "academy", "course": cid, "omixa": True})
    _store().put_payment(reference, {"uid": user["uid"], "kind": "academy", "course": cid, "amount_kobo": kobo,
                                     "currency": "NGN", "status": "initiated"})
    return {"authorization_url": data["authorization_url"], "reference": reference}


def apply_payment(store, data: dict) -> str:
    """Verified successful Paystack charge with metadata.kind == 'academy'. Idempotent; amount must match."""
    ref = data.get("reference")
    rec = store.get_payment(ref) if ref else None
    if not rec or rec.get("kind") != "academy":
        return "ignored: unknown academy payment"
    if rec.get("processed"):
        return "duplicate"
    if int(data.get("amount") or 0) != int(rec["amount_kobo"]) or str(data.get("currency") or "NGN").upper() != "NGN":
        store.put_payment(ref, {"status": "amount_mismatch", "seen_amount": data.get("amount")})
        _audit("paystack", "academy.payment_mismatch", rec.get("course"), reference=ref)
        return "ignored: amount does not match the price"
    if not store.claim_payment(ref):
        return "duplicate"
    user = store.get_user(rec["uid"]) or {"uid": rec["uid"]}
    if not enrollment(rec["uid"], rec["course"]):
        c = courses.get(rec["course"])
        _create(user, c, "paid", {"reference": ref, "amount": rec["amount_kobo"] / 100, "paid_at": time.time()})
    store.put_payment(ref, {"status": "success", "paid_at": time.time()})
    _audit("paystack", "academy.paid", rec["course"], reference=ref, amount=rec["amount_kobo"] / 100)
    return "academy enrolled"


def staff_enroll(actor: str, cid: str, email: str) -> dict:
    """Omixa staff add someone (a scholarship, a refund replacement, a partner)."""
    store = _store()
    user = store.find_user("email", (email or "").strip().lower())
    if not user:
        raise LearnError("No Omixa account with that email.", 404)
    c = courses.get(cid)
    if enrollment(user["uid"], cid):
        raise LearnError("They’re already enrolled.", 409)
    e = _create(user, c, "staff")
    _audit(actor, "academy.staff_enrolled", cid, email=user.get("email"))
    return e


# ---------------------------------------------------------------- learning

def _access(user: dict, cid: str) -> tuple[dict, dict]:
    c = courses.get(cid)
    e = enrollment(user["uid"], cid)
    if not e:
        raise LearnError("Enrol to open this lesson.", 403)
    return c, e


def _lesson(c: dict, lid: str) -> dict:
    lesson = next((l for l in courses.lessons(c) if l["id"] == lid), None)
    if not lesson:
        raise LearnError("Lesson not found.", 404)
    return lesson


def mark_done(user: dict, cid: str, lid: str) -> dict:
    c, e = _access(user, cid)
    lesson = _lesson(c, lid)
    if lesson["type"] in ("quiz", "assignment"):
        raise LearnError("Quizzes and assignments are marked done when you pass them.")
    return _add_done(user, c, e, lid)


def _add_done(user, c, e, lid) -> dict:
    done = list(dict.fromkeys(list(e.get("done") or []) + [lid]))
    e = _store().rec_put(ENROLL, e["id"], {"done": done}, merge=True)
    return _check_complete(user, c, e)


def answer_quiz(user: dict, cid: str, lid: str, answers: dict) -> dict:
    """Graded on the server. Returns the score, pass/fail and, for each question, whether it was right and why."""
    c, e = _access(user, cid)
    lesson = _lesson(c, lid)
    if lesson["type"] != "quiz":
        raise LearnError("That isn’t a quiz.")
    rec = dict((e.get("quizzes") or {}).get(lid) or {})
    if (rec.get("attempts") or 0) >= MAX_QUIZ_ATTEMPTS and not rec.get("passed"):
        raise LearnError(f"You’ve used all {MAX_QUIZ_ATTEMPTS} attempts. Write to support@getomixa.com to reset it.")
    qs = lesson["quiz"]["questions"]
    results, right = [], 0
    for q in qs:
        given = (answers or {}).get(q["id"])
        ok = isinstance(given, int) and given == q["answer"]
        right += 1 if ok else 0
        results.append({"id": q["id"], "correct": ok, "answer": q["answer"] if ok or rec.get("passed") else None, "why": q.get("why") if ok else None})
    score = round(100 * right / len(qs))
    passed = score >= lesson["quiz"]["pass_pct"]
    rec = {"best": max(score, rec.get("best") or 0), "attempts": (rec.get("attempts") or 0) + 1, "passed": bool(rec.get("passed") or passed)}
    quizzes = dict(e.get("quizzes") or {})
    quizzes[lid] = rec
    e = _store().rec_put(ENROLL, e["id"], {"quizzes": quizzes}, merge=True)
    if passed:
        e = _add_done(user, c, e, lid)
    return {"score": score, "passed": passed, "pass_pct": lesson["quiz"]["pass_pct"], "results": results,
            "attempts_left": MAX_QUIZ_ATTEMPTS - rec["attempts"] if not rec["passed"] else None, "enrollment": _summary(c, e)}


def submit_assignment(user: dict, cid: str, lid: str, text: str, file: Optional[dict] = None) -> dict:
    c, e = _access(user, cid)
    lesson = _lesson(c, lid)
    if lesson["type"] != "assignment":
        raise LearnError("That isn’t an assignment.")
    text = str(text or "").strip()[:20000]
    if len(text) < 20 and not file:
        raise LearnError("Write your answer, or attach a file.")
    store = _store()
    for old in store.rec_find(SUBMIT, {"course": cid, "lesson": lid, "uid": user["uid"]}, limit=20):
        if old["status"] == "approved":
            raise LearnError("This assignment is already approved.")
        if old["status"] == "submitted":
            raise LearnError("Your last answer is waiting for the instructor.")
    s = store.rec_put(SUBMIT, None, {"course": cid, "lesson": lid, "lesson_title": lesson["title"], "uid": user["uid"],
                                     "name": user.get("name") or user.get("email"), "text": text, "file": file,
                                     "status": "submitted", "feedback": None})
    for uid in c.get("instructors") or []:
        store.save_doc("notifications", uid, f"as_{s['id']}", {"kind": "academy_submission", "title": "New assignment to mark",
                                                                "message": f"{s['name']} · {lesson['title']}", "link": f"/academy/teach/{cid}", "read_at": None})
    return s


def my_submissions(uid: str, cid: str) -> list[dict]:
    keep = ("id", "lesson", "text", "status", "feedback", "created_at", "updated_at", "file")
    return [{k: s.get(k) for k in keep} for s in _store().rec_find(SUBMIT, {"course": cid, "uid": uid}, limit=200)]


def grade(user: dict, sid: str, status: str, feedback: str, staff_ok: bool = False) -> dict:
    store = _store()
    s = store.rec_get(SUBMIT, sid)
    if not s:
        raise LearnError("Not found.", 404)
    c = courses.editable(user, s["course"], staff_ok)
    if status not in ("approved", "needs_work"):
        raise LearnError("Approve it or ask for more work.")
    feedback = str(feedback or "").strip()[:4000]
    if status == "needs_work" and len(feedback) < 10:
        raise LearnError("Tell the learner what to improve.")
    s = store.rec_put(SUBMIT, sid, {"status": status, "feedback": feedback or None, "graded_by": user["uid"], "graded_at": time.time()}, merge=True)
    store.save_doc("notifications", s["uid"], f"ag_{sid}", {"kind": "academy_graded",
                   "title": "Assignment approved" if status == "approved" else "Your assignment needs more work",
                   "message": f"{s['lesson_title']}" + (f": {feedback[:160]}" if feedback else ""), "link": f"/academy/learn/{c['id']}", "read_at": None})
    if status == "approved":
        learner = store.get_user(s["uid"]) or {"uid": s["uid"]}
        e = enrollment(s["uid"], c["id"])
        if e:
            _add_done(learner, c, e, s["lesson"])
    return s


def to_mark(user: dict, cid: str, staff_ok: bool = False) -> list[dict]:
    courses.editable(user, cid, staff_ok)
    keep = ("id", "lesson", "lesson_title", "uid", "name", "text", "status", "feedback", "created_at", "file")
    return [{k: s.get(k) for k in keep} for s in _store().rec_find(SUBMIT, {"course": cid}, limit=2000)]


def learners(user: dict, cid: str, staff_ok: bool = False) -> list[dict]:
    c = courses.editable(user, cid, staff_ok)
    return [{"name": e.get("name"), "email": e.get("email"), "source": e.get("source"), "progress": progress_pct(c, e),
             "completed_at": e.get("completed_at"), "enrolled_at": e.get("created_at")} for e in _store().rec_find(ENROLL, {"course": cid}, limit=100000)]


# ---------------------------------------------------------------- completion and certificates

def _check_complete(user: dict, c: dict, e: dict) -> dict:
    if e.get("completed_at"):
        return e
    ls = courses.lessons(c)
    done = set(e.get("done") or [])
    if not ls or not all(l["id"] in done for l in ls):
        return e
    cert_id = "OMX-A-" + secrets.token_hex(4).upper()
    names = [(_store().get_user(u) or {}).get("name") for u in c.get("instructors") or []]
    _store().rec_put(CERTS, cert_id, {"course": c["id"], "course_title": c["title"], "uid": e["uid"],
                                      "name": user.get("name") or e.get("name") or user.get("email"),
                                      "instructors": [n for n in names if n], "issued_at": time.time(), "lessons": len(ls)})
    e = _store().rec_put(ENROLL, e["id"], {"completed_at": time.time(), "certificate": cert_id}, merge=True)
    _store().save_doc("notifications", e["uid"], f"cert_{cert_id}", {"kind": "academy_certificate", "title": "Course completed",
                      "message": f"Well done on finishing “{c['title']}”. Your certificate is ready.", "link": f"/academy/learn/{c['id']}", "read_at": None})
    _audit(e["uid"], "academy.completed", c["id"], certificate=cert_id)
    return e


def certificate(cert_id: str) -> dict:
    rec = _store().rec_get(CERTS, cert_id) if cert_id and len(cert_id) < 30 else None
    if not rec:
        raise LearnError("No certificate with that number.", 404)
    return rec


def certificate_pdf(rec: dict, verify_url: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    indigo, ink, mute, tint = colors.HexColor("#3b1a91"), colors.HexColor("#120a2a"), colors.HexColor("#5b5870"), colors.HexColor("#f4eefd")
    buf = io.BytesIO()
    w, h = landscape(A4)
    cv = canvas.Canvas(buf, pagesize=(w, h))
    cv.setTitle(f"Omixa Academy certificate {rec['id']}")
    cv.setFillColor(tint)
    cv.rect(0, 0, w, h, stroke=0, fill=1)
    cv.setFillColor(colors.white)
    cv.roundRect(14 * mm, 14 * mm, w - 28 * mm, h - 28 * mm, 6 * mm, stroke=0, fill=1)
    cv.setFillColor(indigo)
    cv.setFont("Helvetica-Bold", 13)
    cv.drawString(30 * mm, h - 34 * mm, "OMIXA ACADEMY")
    cv.setFillColor(ink)
    cv.setFont("Helvetica", 14)
    cv.drawString(30 * mm, h - 58 * mm, "This certifies that")
    cv.setFont("Helvetica-Bold", 30)
    cv.drawString(30 * mm, h - 76 * mm, str(rec.get("name") or "")[:60])
    cv.setFont("Helvetica", 14)
    cv.drawString(30 * mm, h - 92 * mm, "completed the course")
    cv.setFont("Helvetica-Bold", 20)
    title = str(rec.get("course_title") or "")
    cv.drawString(30 * mm, h - 106 * mm, title[:70])
    if len(title) > 70:
        cv.drawString(30 * mm, h - 115 * mm, title[70:140])
    cv.setFillColor(mute)
    cv.setFont("Helvetica", 11)
    issued = time.strftime("%d %B %Y", time.gmtime(rec["issued_at"]))
    by = ", ".join(rec.get("instructors") or [])
    cv.drawString(30 * mm, 46 * mm, f"Issued {issued}" + (f" · Taught by {by}" if by else "") + f" · {rec.get('lessons')} lessons")
    cv.drawString(30 * mm, 38 * mm, f"Certificate {rec['id']} · check it at {verify_url}")
    cv.showPage()
    cv.save()
    return buf.getvalue()


def _summary(c: dict, e: dict) -> dict:
    return {"done": list(e.get("done") or []), "quizzes": e.get("quizzes") or {}, "progress": progress_pct(c, e),
            "completed_at": e.get("completed_at"), "certificate": e.get("certificate"), "source": e.get("source")}


def learn_view(user: dict, cid: str) -> dict:
    """The course for the learn page: outline with content opened for enrolled learners (preview lessons for others)."""
    c = courses.get(cid)
    e = enrollment(user["uid"], cid) if user else None
    if c["status"] != "published" and not e and (not user or user["uid"] not in (c.get("instructors") or [])):
        raise LearnError("Course not found.", 404)
    out = courses.public_outline(c, {"*"} if e else set())
    out["enrolled"] = bool(e)
    out["enrollment"] = _summary(c, e) if e else None
    out["submissions"] = my_submissions(user["uid"], cid) if e else []
    return out
