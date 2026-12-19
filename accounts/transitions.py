"""Plan changes that take something away from Free, done fairly.

A transition is the only way to move a free feature to Pro or lower a free limit. It:
  1. is announced the moment it is created, and takes effect no sooner than NOTICE_DAYS (30) later;
  2. works out who is affected: people who used the feature (or had an account) before the announcement;
  3. emails them and leaves an in-app notice; everyone on Free also sees a general notice;
  4. lets affected people keep the old terms until a grace date (or for good), recorded per account;
  5. never touches data: exports of your own data are protected and can't be the subject of a transition.

Nothing runs on a timer. A transition takes effect by date: features.can()/limit() compare effective_at with the
clock on every check, so there is no job that can fail to run. Grace is checked the same way.

Records:
  plan_transitions/<id>                        the change itself
  transition_notices/<id>_<uid>                who was told, when, whether email was accepted, when they read it
  users/<uid>.grace["feature:x" | "limit:y"]   {"until": ts or None (kept for good), "value": old limit, "transition": id}
  users/<uid>.used_features[x]                 first time this account used feature x (eligibility)
"""
from __future__ import annotations

import logging
import time
from typing import Optional

from accounts import plan_settings

logger = logging.getLogger(__name__)

COLL, NOTICES = "plan_transitions", "transition_notices"
NOTICE_DAYS = 30
DAY = 86400
FOREVER = None
_cache: dict = {"at": 0.0, "rows": None}


def _store():
    from accounts.store import get_store
    return get_store()


class TransitionError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


def clear_cache() -> None:
    _cache.update(at=0.0, rows=None)


def scheduled() -> list[dict]:
    """Transitions that are not cancelled, cached briefly (checked on every feature/limit decision)."""
    now = time.time()
    if _cache["rows"] is not None and now - _cache["at"] < plan_settings.CACHE_SECONDS:
        return _cache["rows"]
    try:
        rows = [t for t in _store().rec_find(COLL, {"status": "scheduled"}, limit=200)]
    except Exception:
        rows = _cache["rows"] or []
    _cache.update(at=now, rows=rows)
    return rows


def feature_removed_from_free(name: str, now: Optional[float] = None) -> Optional[dict]:
    now = now or time.time()
    for t in scheduled():
        if t.get("kind") == "feature" and t.get("feature") == name and t["effective_at"] <= now:
            return t
    return None


def free_limit_cap(name: str, base: int, now: Optional[float] = None) -> int:
    now = now or time.time()
    caps = [t["new_free_limit"] for t in scheduled()
            if t.get("kind") == "limit" and t.get("limit") == name and t["effective_at"] <= now]
    return min([base] + caps)


def grace_for(user: Optional[dict], key: str, now: Optional[float] = None) -> Optional[dict]:
    """The user's grace entry for key ("feature:x" / "limit:y") if it is still running. (If its transition was
    cancelled the old terms are back for everyone, so a stale entry can't take anything away.)"""
    g = ((user or {}).get("grace") or {}).get(key)
    if not g:
        return None
    until = g.get("until")
    return g if until is None or until > (now or time.time()) else None


# ---------------------------------------------------------------- eligibility

def record_use(user: Optional[dict], feature: str) -> None:
    """Remember the first time an account used a feature. Cheap: one write, once per feature per account."""
    if not user or not user.get("uid") or feature not in plan_settings.FEATURES:
        return
    used = dict(user.get("used_features") or {})
    if feature in used:
        return
    used[feature] = time.time()
    try:
        _store().upsert_user(user["uid"], {"used_features": used})
        user["used_features"] = used
    except Exception:
        logger.warning("could not record feature use")


def _eligible(t: dict, user: dict) -> bool:
    if (user.get("account_status") or "active") == "deleted":
        return False
    if t["kind"] == "feature":
        first = (user.get("used_features") or {}).get(t["feature"])
        return bool(first and first < t["announced_at"])
    created = user.get("created_at") or 0
    return bool(created and created < t["announced_at"])


def _affected(t: dict) -> list[dict]:
    return [u for u in _store().list_users() if u.get("uid") and _eligible(t, u)]


# ---------------------------------------------------------------- create / cancel

def _validate(kind, feature, limit, new_free_limit, effective_at, grace_until, now):
    if kind == "feature":
        if feature in plan_settings.EXPORT_PROTECTED:
            raise TransitionError("Getting your own data out always stays free.")
        if feature not in plan_settings.FEATURES:
            raise TransitionError("Choose a feature.")
        if not plan_settings.feature_free_base(feature) or feature_removed_from_free(feature, effective_at):
            raise TransitionError("That feature isn't free, so there is nothing to change.")
        if any(t.get("feature") == feature for t in scheduled() if t.get("kind") == "feature"):
            raise TransitionError("A change for this feature is already scheduled. Cancel it first.", 409)
    elif kind == "limit":
        if limit not in plan_settings.LIMITS:
            raise TransitionError("Choose a limit.")
        current = free_limit_cap(limit, plan_settings.limit(limit, "free"), effective_at)
        if not isinstance(new_free_limit, int) or isinstance(new_free_limit, bool) or not 1 <= new_free_limit < current:
            raise TransitionError(f"The new Free limit must be a whole number below today's {current:,}.")
    else:
        raise TransitionError("Choose what is changing.")
    if not isinstance(effective_at, (int, float)) or effective_at < now + NOTICE_DAYS * DAY - 60:
        raise TransitionError(f"Give at least {NOTICE_DAYS} days' notice.")
    if grace_until is not None and (not isinstance(grace_until, (int, float)) or grace_until < effective_at):
        raise TransitionError("Existing users' grace can't end before the change takes effect.")


def preview(kind, feature=None, limit=None, new_free_limit=None, effective_at=None, grace_until=0, now=None) -> dict:
    now = now or time.time()
    effective_at = effective_at or now + NOTICE_DAYS * DAY
    grace_until = effective_at if grace_until == 0 else grace_until
    _validate(kind, feature, limit, new_free_limit, effective_at, grace_until, now)
    fake = {"kind": kind, "feature": feature, "limit": limit, "announced_at": now}
    return {"affected": len(_affected(fake)), "effective_at": effective_at, "grace_until": grace_until}


def create(actor: str, kind: str, title: str, message: str, feature=None, limit=None, new_free_limit=None,
           effective_at=None, grace_until=0, now: Optional[float] = None) -> dict:
    """Announce a change. grace_until: 0 = same day as the change, None = existing users keep it for good."""
    from accounts import emails
    from accounts.store import get_store
    import db as metadata_db
    now = now or time.time()
    effective_at = effective_at or now + NOTICE_DAYS * DAY
    grace_until = effective_at if grace_until == 0 else grace_until
    title, message = (title or "").strip()[:120], (message or "").strip()[:1200]
    if len(title) < 5 or len(message) < 20:
        raise TransitionError("Write a short title and a plain message telling people what changes and why.")
    _validate(kind, feature, limit, new_free_limit, effective_at, grace_until, now)
    store = get_store()
    old_value = plan_settings.limit(limit, "free") if kind == "limit" else None
    t = store.rec_put(COLL, None, {
        "kind": kind, "feature": feature, "limit": limit, "new_free_limit": new_free_limit, "old_free_limit": old_value,
        "title": title, "message": message, "status": "scheduled", "announced_at": now, "effective_at": effective_at,
        "grace_until": grace_until, "created_by": actor, "affected": 0, "emailed": 0})
    key = f"feature:{feature}" if kind == "feature" else f"limit:{limit}"
    affected = emailed = 0
    for u in _affected(t):
        affected += 1
        grace = dict(u.get("grace") or {})
        grace[key] = {"until": grace_until, "transition": t["id"], **({"value": old_value} if old_value is not None else {})}
        store.upsert_user(u["uid"], {"grace": grace})
        ok = emails.send_plan_change(u, t)
        emailed += 1 if ok else 0
        store.rec_put(NOTICES, f"{t['id']}_{u['uid']}", {"transition": t["id"], "uid": u["uid"], "email": u.get("email"),
                                                          "grace_until": grace_until, "emailed": bool(ok), "read_at": None})
        store.save_doc("notifications", u["uid"], f"t_{t['id']}", {
            "kind": "plan_change", "transition": t["id"], "title": title, "message": message,
            "effective_at": effective_at, "grace_until": grace_until, "read_at": None})
    t = store.rec_put(COLL, t["id"], {"affected": affected, "emailed": emailed}, merge=True)
    metadata_db.audit(actor, "plan.transition_created", t["id"],
                      meta={"kind": kind, "feature": feature, "limit": limit, "new_free_limit": new_free_limit,
                            "effective": time.strftime("%Y-%m-%d", time.gmtime(effective_at)), "affected": affected})
    clear_cache()
    plan_settings.clear_cache()
    return t


def cancel(actor: str, tid: str) -> dict:
    import db as metadata_db
    store = _store()
    t = store.rec_get(COLL, tid)
    if not t:
        raise TransitionError("Not found.", 404)
    if t["status"] != "scheduled":
        raise TransitionError("Only a scheduled change can be cancelled.")
    t = store.rec_put(COLL, tid, {"status": "cancelled", "cancelled_at": time.time(), "cancelled_by": actor}, merge=True)
    for n in store.rec_find(NOTICES, {"transition": tid}, limit=50000):
        store.save_doc("notifications", n["uid"], f"t_{tid}c", {
            "kind": "plan_change_cancelled", "transition": tid, "title": f"Cancelled: {t['title']}",
            "message": "This change won't happen. Nothing changes for you.", "read_at": None})
    metadata_db.audit(actor, "plan.transition_cancelled", tid)
    clear_cache()
    return t


def extend_grace(actor: str, uid: str, key: str, until: Optional[float]) -> dict:
    """Give one account longer (or permanent: until=None) on the old terms."""
    import db as metadata_db
    store = _store()
    user = store.get_user(uid)
    if not user:
        raise TransitionError("Account not found.", 404)
    grace = dict(user.get("grace") or {})
    if key not in grace:
        raise TransitionError("This account has no grace for that change.")
    cur = grace[key].get("until")
    if until is not None and (cur is None or until <= cur):
        raise TransitionError("Choose a later date than the current one.")
    grace[key] = {**grace[key], "until": until}
    store.upsert_user(uid, {"grace": grace})
    tid = grace[key].get("transition")
    if tid:
        store.rec_put(NOTICES, f"{tid}_{uid}", {"grace_until": until}, merge=True)
    metadata_db.audit(actor, "user.grace_extended", uid,
                      meta={"change": key, "until": time.strftime("%Y-%m-%d", time.gmtime(until)) if until else "for good"})
    return grace[key]


def listing() -> list[dict]:
    now = time.time()
    rows = _store().rec_find(COLL, limit=200)
    for t in rows:
        t["state"] = t["status"] if t["status"] != "scheduled" else ("in effect" if t["effective_at"] <= now else "announced")
    return rows


def notices(tid: str) -> list[dict]:
    return _store().rec_find(NOTICES, {"transition": tid}, limit=5000)


# ---------------------------------------------------------------- what a signed-in person sees

def for_user(user: dict, now: Optional[float] = None) -> list[dict]:
    """In-app notices: personal ones (unread) plus a general notice of each upcoming change for Free accounts."""
    from accounts.entitlements import effective
    now = now or time.time()
    store = _store()
    mine = store.list_docs("notifications", user["uid"])
    out = [dict(n, source="personal") for n in mine if not n.get("read_at")]
    seen = {n.get("transition") for n in mine}          # told personally: no general notice on top
    dismissed = set(user.get("dismissed_notices") or [])
    if not effective(user, now)["is_pro"]:
        for t in scheduled():
            if t["id"] in seen or f"g_{t['id']}" in dismissed or t["effective_at"] <= now - 7 * DAY:
                continue
            out.append({"id": f"g_{t['id']}", "kind": "plan_change_general", "transition": t["id"], "title": t["title"],
                        "message": t["message"], "effective_at": t["effective_at"], "source": "general"})
    return out


def mark_read(user: dict, nid: str) -> bool:
    store = _store()
    if nid.startswith("g_"):
        d = list(user.get("dismissed_notices") or [])
        if nid not in d:
            store.upsert_user(user["uid"], {"dismissed_notices": (d + [nid])[-200:]})
        return True
    n = store.get_doc("notifications", user["uid"], nid)
    if not n:
        return False
    store.save_doc("notifications", user["uid"], nid, {**n, "read_at": time.time()})
    if n.get("transition"):
        try:
            store.rec_put(NOTICES, f"{n['transition']}_{user['uid']}", {"read_at": time.time()}, merge=True)
        except Exception:
            pass
    return True
