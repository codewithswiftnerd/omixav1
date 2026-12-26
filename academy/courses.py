"""Omixa Academy courses: categories, instructors, course content and publishing.

  academy_categories/<id>   name, order
  academy_courses/<cid>     title, summary, description, category, level, price (NGN, 0 = free), included_in_pro,
                            instructors [uid], status (draft | review | published | archived),
                            sections [{id, title, lessons [lesson]}]
  lesson                    {id, type, title, minutes, preview, body, video_url, file, quiz, assignment}
                            type: video | reading | material | quiz | assignment
                            quiz: {pass_pct, questions [{id, text, options [str], answer (index), why}]}
                            assignment: {prompt}

Instructors are Omixa accounts with academy_instructor = True (given by Omixa staff). An instructor edits their
own courses and sends them for review; Omixa staff publish. Quiz answers never leave the server for learners.
"""
from __future__ import annotations

import re
import secrets
import time
from typing import Optional
from urllib.parse import parse_qs, urlparse

COURSES, CATEGORIES = "academy_courses", "academy_categories"
LEVELS = {"beginner": "Beginner", "intermediate": "Intermediate", "advanced": "Advanced"}
LESSON_TYPES = {"video": "Video", "reading": "Reading", "material": "Download", "quiz": "Quiz", "assignment": "Assignment"}
STATUSES = ("draft", "review", "published", "archived")
MAX_SECTIONS, MAX_LESSONS = 30, 200


class CourseError(Exception):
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


def _clean(t, n=200) -> str:
    return re.sub(r"[ \t]+", " ", str(t or "")).strip()[:n]


def _id() -> str:
    return secrets.token_hex(5)


# ---------------------------------------------------------------- categories (Omixa staff)

def categories() -> list[dict]:
    return sorted(_store().rec_find(CATEGORIES, limit=200), key=lambda c: (c.get("order", 0), c["name"].lower()))


def add_category(actor: str, name: str) -> dict:
    name = _clean(name, 60)
    if len(name) < 2:
        raise CourseError("Give the category a name.")
    if any(c["name"].lower() == name.lower() for c in categories()):
        raise CourseError("That category exists.", 409)
    c = _store().rec_put(CATEGORIES, None, {"name": name, "order": len(categories())})
    _audit(actor, "academy.category_added", c["id"], name=name)
    return c


def remove_category(actor: str, cid: str) -> None:
    if _store().rec_find(COURSES, {"category": cid}, limit=1):
        raise CourseError("Move the courses in this category first.")
    _store().rec_delete(CATEGORIES, cid)
    _audit(actor, "academy.category_removed", cid)


# ---------------------------------------------------------------- instructors (Omixa staff)

def set_instructor(actor: str, email: str, on: bool) -> dict:
    store = _store()
    user = store.find_user("email", (email or "").strip().lower())
    if not user:
        raise CourseError("No Omixa account with that email. Ask them to sign in once, then try again.", 404)
    store.upsert_user(user["uid"], {"academy_instructor": bool(on)})
    _audit(actor, "academy.instructor_added" if on else "academy.instructor_removed", user["uid"], email=user.get("email"))
    return {"uid": user["uid"], "email": user.get("email"), "name": user.get("name"), "instructor": bool(on)}


def instructors() -> list[dict]:
    return [{"uid": u["uid"], "email": u.get("email"), "name": u.get("name")} for u in _store().list_users() if u.get("academy_instructor")]


def is_instructor(user: Optional[dict]) -> bool:
    return bool(user and user.get("academy_instructor"))


# ---------------------------------------------------------------- courses

def get(cid: str) -> dict:
    c = _store().rec_get(COURSES, cid) if cid and len(cid) <= 40 else None
    if not c or c.get("deleted"):
        raise CourseError("Course not found.", 404)
    return c


def editable(user: dict, cid: str, staff_ok: bool = False) -> dict:
    c = get(cid)
    if staff_ok or user["uid"] in (c.get("instructors") or []):
        return c
    raise CourseError("Course not found.", 404)


def create(user: dict, title: str, category: str = "", price: int = 0) -> dict:
    if not is_instructor(user):
        raise CourseError("Only Omixa Academy instructors can create courses.", 403)
    title = _clean(title, 140)
    if len(title) < 5:
        raise CourseError("Give the course a clear title.")
    if category and not _store().rec_get(CATEGORIES, category):
        raise CourseError("Choose a category.")
    c = _store().rec_put(COURSES, None, {"title": title, "summary": "", "description": "", "category": category or None,
                                         "level": "beginner", "price": _price(price), "included_in_pro": False,
                                         "instructors": [user["uid"]], "status": "draft", "sections": [], "deleted": False,
                                         "created_by": user["uid"]})
    _audit(user["uid"], "academy.course_created", c["id"], title=title)
    return c


def _price(v) -> int:
    try:
        v = int(v or 0)
    except (TypeError, ValueError):
        raise CourseError("The price must be a whole number of naira.")
    if v != 0 and not 500 <= v <= 2_000_000:
        raise CourseError("Make it free, or between ₦500 and ₦2,000,000.")
    return v


def video_embed(url: str) -> Optional[str]:
    """YouTube (privacy-enhanced) and Vimeo links only, turned into their embed address."""
    u = urlparse((url or "").strip())
    host = (u.hostname or "").lower()
    vid = None
    if host in ("youtu.be",):
        vid = u.path.strip("/")
    elif host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        vid = (parse_qs(u.query).get("v") or [None])[0] or (u.path.split("/embed/")[-1] if "/embed/" in u.path else None) \
            or (u.path.split("/shorts/")[-1] if "/shorts/" in u.path else None)
    if vid and re.fullmatch(r"[A-Za-z0-9_-]{6,20}", vid):
        return f"https://www.youtube-nocookie.com/embed/{vid}"
    if host.endswith("vimeo.com"):
        m = re.search(r"(\d{6,12})", u.path)
        if m:
            return f"https://player.vimeo.com/video/{m.group(1)}"
    return None


# A lesson can send learners to the real tool to try what they've just learned. The sample file is made-up and says so.
PRACTICE = {"clean": ("Try it on a sample survey file", "/?sample=survey#tool"), "forms": ("Build a questionnaire", "/questionnaires"),
            "project": ("Start a research project", "/research?new=1"), "research": ("Open your research projects", "/research")}


def _clean_lesson(raw: dict, old: Optional[dict] = None) -> dict:
    t = raw.get("type")
    if t not in LESSON_TYPES:
        raise CourseError("Choose a lesson type.")
    title = _clean(raw.get("title"), 140)
    if len(title) < 2:
        raise CourseError("Every lesson needs a title.")
    lesson = {"id": str(raw["id"]) if re.fullmatch(r"[0-9a-f]{10}", str(raw.get("id") or "")) else _id(),
              "type": t, "title": title, "preview": bool(raw.get("preview")),
              "minutes": max(0, min(600, int(raw.get("minutes") or 0))) if str(raw.get("minutes") or "0").isdigit() else 0,
              "body": str(raw.get("body") or "")[:20000], "practice": raw["practice"] if raw.get("practice") in PRACTICE else ""}
    if t == "video":
        emb = video_embed(raw.get("video_url"))
        if not emb:
            raise CourseError(f"“{title}”: paste a YouTube or Vimeo link.")
        lesson["video_url"], lesson["embed"] = str(raw.get("video_url"))[:300], emb
    if t == "material":
        f = raw.get("file") or (old or {}).get("file")
        if not f:
            raise CourseError(f"“{title}”: add the file to download.")
        lesson["file"] = {k: f.get(k) for k in ("id", "ext", "name", "size")}
    if t == "quiz":
        qz = raw.get("quiz") or {}
        qs = []
        for q in (qz.get("questions") or [])[:50]:
            text = _clean(q.get("text"), 500)
            opts = [_clean(o, 300) for o in (q.get("options") or []) if _clean(o, 300)][:6]
            ans = q.get("answer")
            if not text or len(opts) < 2 or not isinstance(ans, int) or not 0 <= ans < len(opts):
                raise CourseError(f"“{title}”: each question needs text, 2 to 6 answers and the right one marked.")
            qs.append({"id": q.get("id") if re.fullmatch(r"[0-9a-f]{10}", str(q.get("id") or "")) else _id(),
                       "text": text, "options": opts, "answer": ans, "why": _clean(q.get("why"), 600)})
        if not qs:
            raise CourseError(f"“{title}”: add at least one question.")
        pp = qz.get("pass_pct", 70)
        lesson["quiz"] = {"pass_pct": pp if isinstance(pp, int) and 10 <= pp <= 100 else 70, "questions": qs}
    if t == "assignment":
        prompt = str((raw.get("assignment") or {}).get("prompt") or "").strip()[:4000]
        if len(prompt) < 20:
            raise CourseError(f"“{title}”: write what learners should hand in.")
        lesson["assignment"] = {"prompt": prompt}
    if t == "reading" and len(lesson["body"].strip()) < 20:
        raise CourseError(f"“{title}”: a reading lesson needs some text.")
    return lesson


def save(user: dict, cid: str, raw: dict, staff_ok: bool = False) -> dict:
    c = editable(user, cid, staff_ok)
    patch = {}
    if "title" in raw:
        t = _clean(raw["title"], 140)
        if len(t) < 5:
            raise CourseError("Give the course a clear title.")
        patch["title"] = t
    for k, n in (("summary", 300), ("description", 8000)):
        if k in raw:
            patch[k] = str(raw[k] or "").strip()[:n]
    if "level" in raw:
        if raw["level"] not in LEVELS:
            raise CourseError("Choose a level.")
        patch["level"] = raw["level"]
    if "category" in raw:
        if raw["category"] and not _store().rec_get(CATEGORIES, raw["category"]):
            raise CourseError("Choose a category.")
        patch["category"] = raw["category"] or None
    if "price" in raw:
        patch["price"] = _price(raw["price"])
    if "included_in_pro" in raw:
        patch["included_in_pro"] = bool(raw["included_in_pro"])
    if "sections" in raw:
        old = {l["id"]: l for s in c.get("sections") or [] for l in s.get("lessons") or []}
        sections, count = [], 0
        for s in (raw["sections"] or [])[:MAX_SECTIONS]:
            st = _clean(s.get("title"), 140) or "Section"
            lessons = []
            for l in s.get("lessons") or []:
                count += 1
                if count > MAX_LESSONS:
                    raise CourseError(f"A course can have up to {MAX_LESSONS} lessons.")
                lessons.append(_clean_lesson(l, old.get(l.get("id"))))
            sections.append({"id": s.get("id") if re.fullmatch(r"[0-9a-f]{10}", str(s.get("id") or "")) else _id(),
                             "title": st, "lessons": lessons})
        patch["sections"] = sections
    # Published courses can be improved; learners keep their progress because lesson ids stay the same.
    return _store().rec_put(COURSES, c["id"], patch, merge=True)


def lessons(c: dict) -> list[dict]:
    return [l for s in c.get("sections") or [] for l in s.get("lessons") or []]


def submit_for_review(user: dict, cid: str) -> dict:
    c = editable(user, cid)
    if c["status"] not in ("draft",):
        raise CourseError("Only a draft can be sent for review.")
    problems = publish_problems(c)
    if problems:
        raise CourseError("Fix these first: " + "; ".join(problems))
    c = _store().rec_put(COURSES, cid, {"status": "review", "review_requested_at": time.time()}, merge=True)
    _audit(user["uid"], "academy.review_requested", cid)
    return c


def publish_problems(c: dict) -> list[str]:
    p = []
    if len((c.get("summary") or "").strip()) < 20:
        p.append("write a one-line summary")
    if not c.get("category"):
        p.append("choose a category")
    if len(lessons(c)) < 1:
        p.append("add at least one lesson")
    return p


def set_status(actor: str, cid: str, status: str, note: str = "") -> dict:
    """Omixa staff: publish, send back to draft (with a note), or archive."""
    c = get(cid)
    if status not in STATUSES:
        raise CourseError("Unknown status.")
    if status == "published":
        problems = publish_problems(c)
        if problems:
            raise CourseError("Not ready: " + "; ".join(problems))
    patch = {"status": status, "review_note": _clean(note, 600) or None}
    if status == "published" and not c.get("published_at"):
        patch["published_at"] = time.time()
    c = _store().rec_put(COURSES, cid, patch, merge=True)
    for uid in c.get("instructors") or []:
        _store().save_doc("notifications", uid, f"ac_{cid}_{int(time.time())}", {
            "kind": "academy_course", "title": {"published": "Your course is live", "draft": "Your course needs changes",
                                                "archived": "Your course was archived"}.get(status, "Course updated"),
            "message": f"“{c['title']}”" + (f": {note}" if note else ""), "link": f"/academy/teach/{cid}", "read_at": None})
    _audit(actor, f"academy.course_{status}", cid, title=c["title"])
    return c


def all_courses() -> list[dict]:
    return [c for c in _store().rec_find(COURSES, limit=2000) if not c.get("deleted")]


def catalogue(category: Optional[str] = None) -> list[dict]:
    rows = [c for c in _store().rec_find(COURSES, {"status": "published"}, limit=2000) if not c.get("deleted")]
    if category:
        rows = [c for c in rows if c.get("category") == category]
    return [card(c) for c in rows]


def card(c: dict) -> dict:
    store = _store()
    ls = lessons(c)
    names = [(store.get_user(u) or {}).get("name") for u in c.get("instructors") or []]
    return {"id": c["id"], "title": c["title"], "summary": c.get("summary"), "category": c.get("category"), "level": c.get("level"),
            "price": c.get("price", 0), "included_in_pro": bool(c.get("included_in_pro")), "status": c.get("status"),
            "lessons": len(ls), "minutes": sum(l.get("minutes") or 0 for l in ls),
            "instructors": [n for n in names if n], "learners": len(store.rec_find("academy_enrollments", {"course": c["id"]}, limit=100000))}


def public_outline(c: dict, show_content_for: Optional[set] = None) -> dict:
    """The course as a learner sees it. Quiz answers are never included; locked lessons have no content."""
    out = {**card(c), "description": c.get("description")}
    secs = []
    for s in c.get("sections") or []:
        ls = []
        for l in s.get("lessons") or []:
            base = {k: l.get(k) for k in ("id", "type", "title", "minutes", "preview")}
            open_ = show_content_for is not None and (l["id"] in show_content_for or l.get("preview") or "*" in show_content_for)
            if open_:
                base["body"] = l.get("body")
                if l.get("practice") in PRACTICE:
                    base["practice"] = dict(zip(("label", "href"), PRACTICE[l["practice"]]))
                if l["type"] == "video":
                    base["embed"] = l.get("embed")
                if l["type"] == "material":
                    base["file"] = {"name": (l.get("file") or {}).get("name")}
                if l["type"] == "quiz":
                    base["quiz"] = {"pass_pct": l["quiz"]["pass_pct"],
                                    "questions": [{"id": q["id"], "text": q["text"], "options": q["options"]} for q in l["quiz"]["questions"]]}
                if l["type"] == "assignment":
                    base["assignment"] = l.get("assignment")
            ls.append(base)
        secs.append({"id": s["id"], "title": s["title"], "lessons": ls})
    out["sections"] = secs
    return out
