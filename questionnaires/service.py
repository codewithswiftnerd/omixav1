"""Storage and plan rules for questionnaires. Questionnaires are per-user documents (kind "questionnaires");
each has a random public id that points back to it through a top-level link, which also holds the response count."""
from __future__ import annotations

import secrets
import time

from accounts import features
from questionnaires import model

KIND = "questionnaires"
DRAFT, LIVE, CLOSED = "draft", "live", "closed"
META_KEYS = ("status", "public_id", "published_at", "closed_at", "version", "created_from")


class QError(Exception):
    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.message, self.status, self.extra = message, status, extra


def usage_key() -> str:
    return f"qnr_responses_{features.month_key()}"


def limits(user: dict | None, store=None) -> dict:
    """What this owner may do, plus this month's use when a store is given (shown on the list page)."""
    out = {"is_pro": features.tier(user) == features.PRO,
           "max_live": features.limit(user, "forms.live"),
           "responses_per_month": features.limit(user, "forms.responses_per_month"),
           "max_total": features.limit(user, "forms.total"),
           "hide_branding": features.can(user, "forms.hide_branding"),
           "resets_at": features.next_reset()}
    if store is not None and user:
        out["responses_this_month"] = store.get_usage(user["uid"], usage_key())
    return out


def _summary(doc: dict, link: dict | None) -> dict:
    qs = doc.get("questions") or []
    return {"id": doc["id"], "title": doc.get("title"), "status": doc.get("status", DRAFT), "public_id": doc.get("public_id"),
            "questions": sum(1 for q in qs if q["type"] not in model.NO_ANSWER),
            "responses": (link or {}).get("response_count", 0), "last_response_at": (link or {}).get("last_response_at"),
            "created_at": doc.get("created_at"), "updated_at": doc.get("updated_at"), "published_at": doc.get("published_at")}


def list_for(store, user: dict) -> dict:
    docs = store.list_docs(KIND, user["uid"])
    links = store.get_form_links([d["public_id"] for d in docs if d.get("public_id")])
    lim = limits(user, store)
    lim["live_now"] = sum(1 for d in docs if d.get("status") == LIVE)
    return {"questionnaires": [_summary(d, links.get(d.get("public_id"))) for d in docs], "limits": lim}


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
    if len(store.list_docs(KIND, user["uid"])) >= lim["max_total"]:
        raise QError(f"You can keep up to {lim['max_total']} questionnaires. Delete some old drafts to make room.")
    defn = model.clean_definition(raw or {"title": "Untitled questionnaire", "questions": []})
    public_id = secrets.token_urlsafe(9)
    doc = _save(store, user["uid"], None, {**defn, "status": DRAFT, "public_id": public_id, "version": 1,
                                           "published_at": None, "closed_at": None})
    store.put_form_link(public_id, user["uid"], doc["id"])
    return with_counts(store, doc)


def save(store, user: dict, qid: str, raw: dict) -> dict:
    uid = user["uid"]
    doc = get_owned(store, uid, qid)
    try:
        defn = model.clean_definition(raw)
    except model.DefinitionError as exc:
        raise QError(str(exc))
    if not features.can(user, "forms.hide_branding"):
        defn["settings"]["hide_branding"] = False
    if any(q.get("show_if") or q.get("type") == "page_break" for q in defn["questions"]):
        if not features.can(user, "forms.logic"):
            raise QError("Skip logic and pages now come with Omixa Pro.", 402, upgrade_required=True)
        features.use(user, "forms.logic")
    version = doc.get("version", 1)
    if doc.get("status") != DRAFT and defn["questions"] != doc.get("questions"):
        version += 1                           # responses keep the version they were answered against
    saved = _save(store, uid, qid, {**{k: doc.get(k) for k in META_KEYS}, **defn, "version": version})
    return with_counts(store, saved)


def set_status(store, user: dict, qid: str, status: str) -> dict:
    uid = user["uid"]
    doc = get_owned(store, uid, qid)
    if status == LIVE:
        problems = model.publish_problems(doc)
        if problems:
            raise QError(problems[0], 400, problems=problems)
        if doc.get("status") != LIVE:
            live = sum(1 for d in store.list_docs(KIND, uid) if d.get("status") == LIVE and d["id"] != qid)
            lim = limits(user)
            if live >= lim["max_live"]:
                if lim["is_pro"]:
                    raise QError(f"You can have {lim['max_live']} questionnaires live at once. Close one first.")
                raise QError(f"Free accounts can have {lim['max_live']} questionnaires live at once. Close one you no longer "
                             "need, or upgrade to Pro for more.", 402, upgrade_required=True)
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


def closed_reason(store, link: dict, doc: dict, owner: dict, now: float | None = None) -> str | None:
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
    if store.get_usage(link["uid"], usage_key()) >= features.limit(owner, "forms.responses_per_month"):
        return "This questionnaire isn't accepting more responses right now."
    return None


def submit(store, public_id: str, body: dict, user_agent: str = "") -> dict:
    link, doc, owner = load_public(store, public_id)
    reason = closed_reason(store, link, doc, owner)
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
    store.incr_usage(link["uid"], usage_key())
    return {"thank_you": (doc.get("settings") or {}).get("thank_you") or "Thank you. Your response has been recorded."}
