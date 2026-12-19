"""One summary of a person's Omixa across the four parts (Forms, Data, Research, Academy) for the dashboard."""
from flask import Blueprint, jsonify

from accounts import auth, features

overview_bp = Blueprint("overview", __name__)


@overview_bp.get("/")
def overview():
    user, err = auth.current_user_record()
    if err:
        return err
    from accounts.store import get_store
    store = get_store()
    uid, mk = user["uid"], features.month_key()
    out = {}
    try:
        qs = store.list_docs("questionnaires", uid)
        out["forms"] = {"questionnaires": len(qs), "live": sum(1 for q in qs if q.get("status") == "live"),
                        "responses_this_month": int(store.get_usage(uid, f"qnr_responses_{mk}") or 0)}
    except Exception:
        out["forms"] = None
    out["data"] = {"cleans_this_month": int(store.get_usage(uid, f"data_cleans_{mk}") or 0)}
    try:
        from research import projects, services
        mine = projects.list_for(uid)
        reqs = store.rec_find(services.REQUESTS, {"owner": uid}, limit=200)
        out["research"] = {"projects": len(mine["mine"]), "shared_with_me": len(mine["shared"]),
                           "help_open": sum(1 for r in reqs if r["status"] in services.OPEN),
                           "help_waiting_for_you": sum(1 for r in reqs if r["status"] in ("quoted", "delivered"))}
    except Exception:
        out["research"] = None
    try:
        from academy import learning
        mc = learning.my_courses(uid)
        nxt = next((c for c in mc if not c["completed_at"]), None)
        out["academy"] = {"in_progress": sum(1 for c in mc if not c["completed_at"]), "completed": sum(1 for c in mc if c["completed_at"]),
                          "continue": {"id": nxt["id"], "title": nxt["title"], "progress": nxt["progress"]} if nxt else None}
    except Exception:
        out["academy"] = None
    try:
        from accounts import institutions
        m = institutions.membership(uid)
        out["institution"] = {"name": institutions.get(m["institution"])["name"], "role": institutions.ROLES[m["role"]]} if m else None
    except Exception:
        out["institution"] = None
    return jsonify(out), 200
