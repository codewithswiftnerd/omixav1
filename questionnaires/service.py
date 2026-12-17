"""Storage and plan rules for questionnaires. Questionnaires are per-user documents (kind "questionnaires");
each has a random public id that points back to it through a top-level link, which also holds the response count."""
from __future__ import annotations

import secrets
import time

from accounts import entitlements
from config import Config
from questionnaires import model

KIND = "questionnaires"
DRAFT, LIVE, CLOSED = "draft", "live", "closed"
META_KEYS = ("status", "public_id", "published_at", "closed_at", "version", "created_from")


class QError(Exception):
    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.message, self.status, self.extra = message, status, extra


def limits(user: dict | None) -> dict:
    pro = entitlements.effective(user)["is_pro"]
    return {"is_pro": pro,
            "max_forms": Config.QNR_PRO_MAX_FORMS if pro else Config.QNR_FREE_MAX_FORMS,
            "max_responses": Config.QNR_PRO_MAX_RESPONSES if pro else Config.QNR_FREE_MAX_RESPONSES}


def _summary(doc: dict, link: dict | None) -> dict:
    qs = doc.get("questions") or []
    return {"id": doc["id"], "title": doc.get("title"), "status": doc.get("status", DRAFT), "public_id": doc.get("public_id"),
            "questions": sum(1 for q in qs if q["type"] not in model.NO_ANSWER),
            "responses": (link or {}).get("response_count", 0), "last_response_at": (link or {}).get("last_response_at"),
            "created_at": doc.get("created_at"), "updated_at": doc.get("updated_at"), "published_at": doc.get("published_at")}


def list_for(store, user: dict) -> dict:
    docs = store.list_docs(KIND, user["uid"])
    links = store.get_form_links([d["public_id"] for d in docs if d.get("public_id")])
    return {"questionnaires": [_summary(d, links.get(d.get("public_id"))) for d in docs], "limits": limits(user)}


def get_owned(store, uid: str, qid: str) -> dict:
    doc = store.get_doc(KIND, uid, qid) if qid and len(qid) <= 40 else None
    if not doc:
        raise QError("That questionnaire doesn't exist or isn't yours.", 404)
    return doc


def with_counts(store, doc: dict) -> dict:
    link = store.get_form_link(doc["public_id"]) or {}
    return {**doc, "responses": link.get("response_count", 0), "last_response_at": link.get("last_response_at")}


def _save(store, uid, qid, doc):
    data = {k: v for k, v in doc.items() if k not in ("id", "created_at", "updated_at", "uid", "responses", "last_response_at")}
    return store.save_doc(KIND, uid, qid, data)


def create(store, user: dict, raw: dict | None = None) -> dict:
    lim = limits(user)
    if len(store.list_docs(KIND, user["uid"])) >= lim["max_forms"]:
        msg = (f"Free accounts can have {lim['max_forms']} questionnaires. Delete one, or upgrade to Pro for more."
               if not lim["is_pro"] else f"You can have up to {lim['max_forms']} questionnaires.")
        raise QError(msg, 402 if not lim["is_pro"] else 400, upgrade_required=not lim["is_pro"])
    defn = model.clean_definition(raw or {"title": "Untitled questionnaire", "questions": []})
    public_id = secrets.token_urlsafe(9)
    doc = _save(store, user["uid"], None, {**defn, "status": DRAFT, "public_id": public_id, "version": 1,
                                           "published_at": None, "closed_at": None})
    store.put_form_link(public_id, user["uid"], doc["id"])
    return with_counts(store, doc)


def save(store, uid: str, qid: str, raw: dict) -> dict:
    doc = get_owned(store, uid, qid)
    try:
        defn = model.clean_definition(raw)
    except model.DefinitionError as exc:
        raise QError(str(exc))
    version = doc.get("version", 1)
    if doc.get("status") != DRAFT and defn["questions"] != doc.get("questions"):
        version += 1                           # responses keep the version they were answered against
    saved = _save(store, uid, qid, {**{k: doc.get(k) for k in META_KEYS}, **defn, "version": version})
    return with_counts(store, saved)


def set_status(store, uid: str, qid: str, status: str) -> dict:
    doc = get_owned(store, uid, qid)
    if status == LIVE:
        problems = model.publish_problems(doc)
        if problems:
            raise QError(problems[0], 400, problems=problems)
        doc.update(status=LIVE, published_at=doc.get("published_at") or time.time(), closed_at=None)
    elif status == CLOSED:
        if doc.get("status") != LIVE:
            raise QError("Only a live questionnaire can be closed.")
        doc.update(status=CLOSED, closed_at=time.time())
    elif status == DRAFT:
        doc.update(status=DRAFT)
    else:
        raise QError("Unknown status.")
    return with_counts(store, _save(store, uid, qid, doc))


def duplicate(store, user: dict, qid: str) -> dict:
    doc = get_owned(store, user["uid"], qid)
    raw = {"title": f"{doc.get('title')} (copy)"[:200], "description": doc.get("description"),
           "questions": doc.get("questions"), "settings": doc.get("settings")}
    return create(store, user, raw)


def delete(store, uid: str, qid: str) -> None:
    doc = get_owned(store, uid, qid)
    store.delete_all_responses(uid, qid, doc["public_id"])
    store.delete_form_link(doc["public_id"])
    store.delete_doc(KIND, uid, qid)


# ------------------------------------------------------------------------------------------------ respondents

def load_public(store, public_id: str):
    """-> (link, questionnaire, owner) or raises QError(404)."""
    link = store.get_form_link(public_id) if public_id and len(public_id) <= 40 else None
    doc = store.get_doc(KIND, link["uid"], link["qid"]) if link else None
    if not doc:
        raise QError("This questionnaire doesn't exist.", 404)
    return link, doc, store.get_user(link["uid"]) or {}


def closed_reason(link: dict, doc: dict, owner: dict, now: float | None = None) -> str | None:
    now = now or time.time()
    s = doc.get("settings") or {}
    if doc.get("status") == DRAFT:
        return "This questionnaire hasn't been published yet."
    if doc.get("status") == CLOSED or (s.get("close_at") and now >= s["close_at"]):
        return "This questionnaire is closed and no longer accepting responses."
    if (owner.get("account_status") or "active") != "active":
        return "This questionnaire isn't accepting responses right now."
    count = link.get("response_count", 0)
    if s.get("max_responses") and count >= s["max_responses"]:
        return "This questionnaire has reached its response limit."
    if count >= limits(owner)["max_responses"]:
        return "This questionnaire isn't accepting more responses right now."
    return None


def submit(store, public_id: str, body: dict, user_agent: str = "") -> dict:
    link, doc, owner = load_public(store, public_id)
    reason = closed_reason(link, doc, owner)
    if reason:
        raise QError(reason, 409, closed=True)
    answers, errors = model.clean_answers(doc["questions"], body.get("answers"))
    if errors:
        raise QError("Some answers need another look.", 400, errors=errors)
    if not answers:
        raise QError("Please answer at least one question before sending.", 400)
    now = time.time()
    started = body.get("started_at")
    duration = int(now - started / 1000) if isinstance(started, (int, float)) and 0 < now - started / 1000 < 86400 * 7 else None
    ua = (user_agent or "").lower()
    device = "phone" if any(k in ua for k in ("iphone", "android", "mobile")) else ("tablet" if "ipad" in ua or "tablet" in ua else "computer")
    store.add_response(link["uid"], link["qid"], public_id, {
        "submitted_at": now, "answers": answers, "version": doc.get("version", 1),
        "duration_s": duration, "device": device})
    return {"thank_you": (doc.get("settings") or {}).get("thank_you") or "Thank you. Your response has been recorded."}
