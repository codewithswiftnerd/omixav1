"""What happened in a research project, in order. Added to, never edited.

  research_events/<id>   project, actor, actor_name, kind, text, meta

Text is written for people. It never holds rows of data, only names, counts and choices. A failure to write
history must not lose the researcher's work, so it is logged and the action goes ahead.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)
EVENTS = "research_events"


def _store():
    from accounts.store import get_store
    return get_store()


def diff(what: str, old, new) -> dict:
    """One before-and-after line. Long text is cut: this says what changed, it isn't a second copy."""
    return {"what": str(what)[:60], "from": str(old or "")[:300], "to": str(new or "")[:300]}


def add(pid: str, user: dict | None, kind: str, text: str, **meta) -> None:
    try:
        u = user or {}
        _store().rec_put(EVENTS, None, {"project": pid, "actor": u.get("uid"), "actor_name": u.get("name") or u.get("email") or "Omixa",
                                        "kind": kind, "text": str(text)[:400], "meta": meta})
    except Exception:
        logger.exception("research history: could not record %s", kind)


def rows(pid: str) -> list[dict]:
    return sorted(_store().rec_find(EVENTS, {"project": pid}, limit=3000), key=lambda e: -e["created_at"])


def public(events: list[dict], limit: int = 200) -> list[dict]:
    return [{"at": e["created_at"], "who": e.get("actor_name"), "kind": e["kind"], "text": e["text"], "change": ((e.get("meta") or {}).get("change") or [])[:20]} for e in events[:limit]]


def delete_all(pid: str) -> None:
    for e in _store().rec_find(EVENTS, {"project": pid}, limit=5000):
        _store().rec_delete(EVENTS, e["id"])
