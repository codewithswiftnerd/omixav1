"""Team plan API + page. See accounts/teams.py."""
from flask import Blueprint, jsonify, render_template, request

from accounts import auth, teams
from accounts.store import get_store
from config import Config

team_bp = Blueprint("team", __name__)
team_pages_bp = Blueprint("team_pages", __name__)


def _me():
    user, err = auth.current_user_record()
    return user, err


@team_bp.get("/")
def get_team():
    user, err = _me()
    if err:
        return err
    store = get_store()
    uid = user["uid"]
    team = teams.get_team(store, uid)
    if team:
        teams.refresh_members(store, uid)
        return jsonify({"role": "owner", "team": teams.get_team(store, uid), "active": bool(teams.owner_active(store, uid))})
    if user.get("team_owner"):
        t = teams.get_team(store, user["team_owner"]) or {}
        return jsonify({"role": "member", "team": {"name": t.get("name"), "owner_email": t.get("owner_email"),
                                                   "members": len(t.get("members") or []) + 1, "seats": t.get("seats")}})
    return jsonify({"role": "none", "can_create": bool(teams.owner_active(store, uid)), "seats": Config.TEAM_SEATS,
                    "price_usd": Config.PRICE_USD_TEAM, "price_ngn": _team_ngn(), "plan_available": bool(Config.PAYSTACK_PLAN_TEAM)})


def _run(fn, *args):
    try:
        return jsonify({"team": fn(get_store(), *args)})
    except teams.TeamError as exc:
        return jsonify({"error": str(exc)}), 400


@team_bp.post("/")
def create_team():
    user, err = _me()
    if err:
        return err
    return _run(teams.create, user["uid"], (request.get_json(silent=True) or {}).get("name", ""))


@team_bp.post("/members")
def add_member():
    user, err = _me()
    if err:
        return err
    return _run(teams.invite, user["uid"], (request.get_json(silent=True) or {}).get("email", ""))


@team_bp.delete("/members")
def remove_member():
    user, err = _me()
    if err:
        return err
    return _run(teams.remove, user["uid"], (request.get_json(silent=True) or {}).get("email", ""))


@team_bp.post("/leave")
def leave():
    user, err = _me()
    if err:
        return err
    teams.leave(get_store(), user["uid"])
    return jsonify({"left": True})


@team_pages_bp.get("/team")
def team_page():
    return render_template("team.html")


def _team_ngn() -> int:
    from accounts import prices
    return prices.get("team.price")
