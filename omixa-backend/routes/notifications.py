"""In-app notices for a signed-in person: plan changes (accounts/transitions.py) and, later, institution,
research and course updates. GET lists unread notices; POST marks one read (or dismisses a general notice)."""
from flask import Blueprint, jsonify

from accounts import auth, transitions

notifications_bp = Blueprint("notifications", __name__)


@notifications_bp.get("/")
def list_notices():
    user, err = auth.current_user_record()
    if err:
        return err
    try:
        items = transitions.for_user(user)
    except Exception:
        items = []
    keep = ("id", "kind", "title", "message", "effective_at", "grace_until", "source", "created_at", "link")
    return jsonify({"notices": [{k: n.get(k) for k in keep} for n in items]}), 200


@notifications_bp.post("/<nid>/read")
def read_notice(nid):
    user, err = auth.current_user_record()
    if err:
        return err
    if not nid or len(nid) > 80:
        return jsonify({"error": "Not found."}), 404
    return (jsonify({"ok": True}), 200) if transitions.mark_read(user, nid) else (jsonify({"error": "Not found."}), 404)
