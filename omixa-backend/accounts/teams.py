"""Team plan: one Team subscription covers TEAM_SEATS people (owner + members) for NGOs, research groups and
analytics teams. Members are invited by email; when someone signs in with that email they join automatically and
get Pro while the owner's Team plan is paid up. Members see the team's shared recipes ("clean it the same way").

Storage: one document per owner (kind "teams", id "team") in the account store. A member's own user record carries
team_owner / team_until so entitlements stay a pure function of the user record (accounts/entitlements.effective).
"""
from __future__ import annotations

import re
import time

from config import Config

KIND, DOC = "teams", "team"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class TeamError(Exception):
    pass


def owner_active(store, owner_uid: str, now: float | None = None):
    """The owner's Team plan expiry if it is paid up, else None."""
    now = now or time.time()
    u = store.get_user(owner_uid) or {}
    if u.get("plan") == "pro_team" and u.get("subscription_status") in ("active", "cancelled") \
            and (u.get("subscription_expires") or 0) > now:
        return u["subscription_expires"]
    return None


def get_team(store, owner_uid: str):
    return store.get_doc(KIND, owner_uid, DOC)


def create(store, owner_uid: str, name: str) -> dict:
    if not owner_active(store, owner_uid):
        raise TeamError("Start a Team plan first.")
    if get_team(store, owner_uid):
        raise TeamError("You already have a team.")
    owner = store.get_user(owner_uid) or {}
    return store.save_doc(KIND, owner_uid, DOC, {"name": (name or "My team").strip()[:80], "owner_uid": owner_uid,
                                                 "owner_email": owner.get("email"), "seats": Config.TEAM_SEATS, "members": []})


def invite(store, owner_uid: str, email: str) -> dict:
    team = get_team(store, owner_uid)
    if not team:
        raise TeamError("Create your team first.")
    email = (email or "").strip().lower()
    if not _EMAIL.match(email) or len(email) > 254:
        raise TeamError("Enter a valid email address.")
    members = team.get("members") or []
    if any(m["email"] == email for m in members) or email == (team.get("owner_email") or "").lower():
        raise TeamError("That person is already on the team.")
    if len(members) + 1 >= team.get("seats", Config.TEAM_SEATS):
        raise TeamError(f"Your Team plan has {team.get('seats')} seats. Remove someone to add another person.")
    members.append({"email": email, "status": "invited", "uid": None, "invited_at": time.time()})
    team["members"] = members
    saved = store.save_doc(KIND, owner_uid, DOC, _strip(team))
    existing = store.find_user("email", email)
    if existing:
        join(store, existing["uid"], email)
        saved = get_team(store, owner_uid)
    return saved


def remove(store, owner_uid: str, email: str) -> dict:
    team = get_team(store, owner_uid)
    if not team:
        raise TeamError("No team.")
    email = (email or "").strip().lower()
    keep, gone = [], None
    for m in team.get("members") or []:
        if m["email"] == email:
            gone = m
        else:
            keep.append(m)
    team["members"] = keep
    if gone and gone.get("uid"):
        store.upsert_user(gone["uid"], {"team_owner": None, "team_until": None})
    return store.save_doc(KIND, owner_uid, DOC, _strip(team))


def join(store, uid: str, email: str | None) -> bool:
    """Called at sign-in: if an invite for this email exists, join that team (first match)."""
    email = (email or "").strip().lower()
    if not email:
        return False
    for owner_uid, team in store.all_docs(KIND):
        for m in team.get("members") or []:
            if m["email"] == email:
                until = owner_active(store, owner_uid)
                m.update(status="active", uid=uid, joined_at=m.get("joined_at") or time.time())
                store.save_doc(KIND, owner_uid, DOC, _strip(team))
                store.upsert_user(uid, {"team_owner": owner_uid, "team_until": until, "team_joined_at": m["joined_at"]})
                return True
    return False


def leave(store, uid: str) -> None:
    u = store.get_user(uid) or {}
    owner = u.get("team_owner")
    if owner:
        remove(store, owner, u.get("email") or "")
    store.upsert_user(uid, {"team_owner": None, "team_until": None})


def refresh_members(store, owner_uid: str) -> None:
    """After the owner pays (or a page load), copy the paid-up date onto every member."""
    team = get_team(store, owner_uid)
    if not team:
        return
    until = owner_active(store, owner_uid)
    for m in team.get("members") or []:
        if m.get("uid"):
            store.upsert_user(m["uid"], {"team_owner": owner_uid, "team_until": until})


def _strip(team: dict) -> dict:
    return {k: v for k, v in team.items() if k not in ("id", "created_at", "updated_at")}
