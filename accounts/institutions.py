"""Omixa Institutions: a university workspace with faculties, departments, members, roles and central seats.

Records (Firestore through the store's rec_* API; every query is scoped by institution id):
  institutions/<iid>              name, short_name, email_domains, status (pilot|active|suspended|ended),
                                  seats, until, contact, created_by
  inst_units/<id>                 institution, kind (faculty|department), name, parent (faculty id for a department)
  inst_members/<iid>__<uid>       institution, uid, email, name, role, unit, supervisor, seat, status, joined_at
  inst_invites/<code>             institution, role, unit, email (optional), uses_left, expires_at, created_by
  inst_payments/<id>              institution, amount, currency, reference, period_from, period_to, recorded_by
  users/<uid>                     institution, inst_role, inst_seat_until (Pro while the institution is paid up)

Roles inside an institution:
  inst_admin  everything in their institution: units, members, roles, invites, dashboards
  lecturer    their department: invite students, assign supervisors, see members and usage counts
  supervisor  people assigned to them, and research projects those people share with them
  student     their own membership

What an institution can see about a person: name, email, role, department, seat, and usage COUNTS
(questionnaires, responses, cleans). Never questionnaire content, responses or files. Members own their data
and keep it if they leave.

A person belongs to at most one institution at a time.
"""
from __future__ import annotations

import re
import secrets
import time
from typing import Optional

INST, UNITS, MEMBERS, INVITES, PAYMENTS = "institutions", "inst_units", "inst_members", "inst_invites", "inst_payments"
ROLES = {"inst_admin": "Institution admin", "lecturer": "Lecturer", "supervisor": "Supervisor", "student": "Student"}
STATUSES = ("pilot", "active", "suspended", "ended")
DAY = 86400

# what each role may do inside its own institution
PERMS = {
    "inst.view":        {"inst_admin", "lecturer", "supervisor"},
    "units.manage":     {"inst_admin"},
    "members.view":     {"inst_admin", "lecturer", "supervisor"},
    "members.manage":   {"inst_admin"},
    "members.assign":   {"inst_admin", "lecturer"},
    "invites.create":   {"inst_admin", "lecturer"},
    "usage.view":       {"inst_admin", "lecturer"},
}


class InstError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


def _store():
    from accounts.store import get_store
    return get_store()


def _audit(actor, action, target, **meta):
    try:
        import db as metadata_db
        metadata_db.audit(actor, action, target, meta=meta or None)
    except Exception:
        pass


def _mid(iid: str, uid: str) -> str:
    return f"{iid}__{uid}"


def _clean(text, n=120) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:n]


# ================================================================ Omixa staff (admin dashboard)

def create(actor: str, name: str, short_name: str = "", domains=None, status: str = "pilot", seats: int = 50,
           until: Optional[float] = None, contact: str = "") -> dict:
    name, short_name = _clean(name), _clean(short_name, 20)
    if len(name) < 3:
        raise InstError("Give the institution's full name.")
    if status not in ("pilot", "active"):
        raise InstError("Start as a pilot or an active (paid) institution.")
    if not isinstance(seats, int) or isinstance(seats, bool) or not 1 <= seats <= 100000:
        raise InstError("Seats must be a whole number from 1 to 100,000.")
    now = time.time()
    until = until or now + 90 * DAY
    if until <= now:
        raise InstError("The end date must be in the future.")
    doms = sorted({d.strip().lower().lstrip("@") for d in (domains or []) if re.fullmatch(r"@?[a-z0-9.-]+\.[a-z]{2,}", d.strip().lower())})
    store = _store()
    for other in store.rec_find(INST, limit=2000):
        if other["name"].lower() == name.lower():
            raise InstError("An institution with this name already exists.", 409)
    inst = store.rec_put(INST, None, {"name": name, "short_name": short_name or name[:20], "email_domains": doms,
                                      "status": status, "seats": seats, "until": until, "contact": _clean(contact, 200),
                                      "created_by": actor})
    _audit(actor, "inst.created", inst["id"], name=name, status=status, seats=seats)
    return inst


def update(actor: str, iid: str, **fields) -> dict:
    """Staff changes: status (pilot/active/suspended/ended), seats, until, name, domains, contact."""
    store = _store()
    inst = get(iid)
    patch = {}
    if "status" in fields:
        if fields["status"] not in STATUSES:
            raise InstError("Unknown status.")
        patch["status"] = fields["status"]
    if "seats" in fields:
        s = fields["seats"]
        if not isinstance(s, int) or isinstance(s, bool) or not 1 <= s <= 100000:
            raise InstError("Seats must be a whole number from 1 to 100,000.")
        if s < seats_used(iid):
            raise InstError(f"{seats_used(iid)} seats are in use. Remove seats from people first.")
        patch["seats"] = s
    if "until" in fields:
        if not isinstance(fields["until"], (int, float)):
            raise InstError("Choose an end date.")
        patch["until"] = fields["until"]
    if "name" in fields:
        patch["name"] = _clean(fields["name"])
    if "contact" in fields:
        patch["contact"] = _clean(fields["contact"], 200)
    inst = store.rec_put(INST, iid, patch, merge=True)
    refresh_seats(iid)
    _audit(actor, "inst.updated", iid, **{k: (time.strftime("%Y-%m-%d", time.gmtime(v)) if k == "until" else v) for k, v in patch.items()})
    return inst


def record_payment(actor: str, iid: str, amount: float, currency: str, reference: str, period_to: float) -> dict:
    """Institutional billing is by invoice (bank transfer). Staff record the payment; it moves the end date."""
    get(iid)
    if not isinstance(amount, (int, float)) or amount <= 0:
        raise InstError("Enter the amount paid.")
    reference = _clean(reference, 80)
    if len(reference) < 3:
        raise InstError("Enter the invoice or transfer reference.")
    store = _store()
    if store.rec_find(PAYMENTS, {"institution": iid, "reference": reference}, limit=1):
        raise InstError("This reference is already recorded.", 409)
    p = store.rec_put(PAYMENTS, None, {"institution": iid, "amount": float(amount), "currency": _clean(currency, 3).upper() or "NGN",
                                       "reference": reference, "period_to": period_to, "recorded_by": actor})
    inst = get(iid)
    store.rec_put(INST, iid, {"until": max(inst.get("until") or 0, period_to), "status": "active"}, merge=True)
    refresh_seats(iid)
    _audit(actor, "inst.payment_recorded", iid, amount=amount, currency=p["currency"], reference=reference)
    return p


def payments(iid: str) -> list[dict]:
    return _store().rec_find(PAYMENTS, {"institution": iid}, limit=500)


def all_institutions() -> list[dict]:
    rows = _store().rec_find(INST, limit=2000)
    for r in rows:
        r["members"] = len(_store().rec_find(MEMBERS, {"institution": r["id"], "status": "active"}, limit=100000))
        r["seats_used"] = seats_used(r["id"])
    return rows


def get(iid: str) -> dict:
    inst = _store().rec_get(INST, iid) if iid else None
    if not inst:
        raise InstError("Institution not found.", 404)
    return inst


def paid_up(inst: dict, now: Optional[float] = None) -> bool:
    return inst.get("status") in ("pilot", "active") and (inst.get("until") or 0) > (now or time.time())


# ================================================================ seats and Pro

def seats_used(iid: str) -> int:
    return len(_store().rec_find(MEMBERS, {"institution": iid, "status": "active", "seat": True}, limit=100000))


def refresh_seats(iid: str) -> None:
    """Copy the institution's paid-up date onto every member with a seat (accounts/entitlements reads it)."""
    store = _store()
    inst = get(iid)
    until = inst["until"] if paid_up(inst) else 0
    for m in store.rec_find(MEMBERS, {"institution": iid, "status": "active"}, limit=100000):
        store.upsert_user(m["uid"], {"institution": iid, "inst_role": m["role"], "inst_seat_until": until if m.get("seat") else 0})


# ================================================================ membership

def membership(uid: str, iid: Optional[str] = None) -> Optional[dict]:
    store = _store()
    if iid:
        m = store.rec_get(MEMBERS, _mid(iid, uid))
        return m if m and m.get("status") == "active" else None
    rows = store.rec_find(MEMBERS, {"uid": uid, "status": "active"}, limit=2)
    return rows[0] if rows else None


def can(member: Optional[dict], perm: str) -> bool:
    return bool(member) and member.get("role") in PERMS.get(perm, set())


def require(uid: str, iid: str, perm: str) -> dict:
    """The caller's membership in THIS institution with this permission, or a 404 (never reveal other institutions)."""
    m = membership(uid, iid)
    if not m:
        raise InstError("Not found.", 404)
    inst = get(iid)
    if inst.get("status") in ("suspended", "ended") and perm != "inst.view":
        raise InstError("This institution's workspace is closed. Your own work is still in your account.", 403)
    if not can(m, perm):
        raise InstError("Your role doesn't allow this.", 403)
    return m


def _join(store, inst: dict, user: dict, role: str, unit: Optional[str], actor: str) -> dict:
    other = membership(user["uid"])
    if other and other["institution"] != inst["id"]:
        raise InstError("You already belong to another institution on Omixa. Leave it first.", 409)
    if other:
        raise InstError("You're already a member here.", 409)
    seat = seats_used(inst["id"]) < int(inst.get("seats") or 0)
    m = store.rec_put(MEMBERS, _mid(inst["id"], user["uid"]), {
        "institution": inst["id"], "uid": user["uid"], "email": user.get("email"), "name": user.get("name"),
        "role": role, "unit": unit, "supervisor": None, "seat": seat, "status": "active", "joined_at": time.time()})
    store.upsert_user(user["uid"], {"institution": inst["id"], "inst_role": role,
                                    "inst_seat_until": inst["until"] if seat and paid_up(inst) else 0})
    _audit(actor, "inst.member_joined", inst["id"], uid=user["uid"], role=role, seat=seat)
    return m


def add_admin(actor: str, iid: str, email: str) -> dict:
    """Omixa staff appoint the first institution admin (they must have signed in to Omixa once)."""
    store = _store()
    inst = get(iid)
    user = store.find_user("email", (email or "").strip().lower()) or store.find_user("email", (email or "").strip())
    if not user:
        raise InstError("No Omixa account with that email. Ask them to sign in once, then try again.", 404)
    m = membership(user["uid"], iid)
    if m:
        return set_role(actor, iid, user["uid"], "inst_admin", by_staff=True)
    return _join(store, inst, user, "inst_admin", None, actor)


# ---------------------------------------------------------------- invites

def create_invite(member: dict, role: str, unit: Optional[str] = None, email: str = "", uses: int = 200, days: int = 30) -> dict:
    iid = member["institution"]
    if role not in ROLES:
        raise InstError("Choose a role.")
    if member["role"] == "lecturer":
        if role != "student":
            raise InstError("Lecturers can invite students. Ask your institution admin for other roles.", 403)
        unit = member.get("unit")
    if role == "inst_admin" and member["role"] != "inst_admin":
        raise InstError("Your role doesn't allow this.", 403)
    if unit:
        u = _store().rec_get(UNITS, unit)
        if not u or u["institution"] != iid:
            raise InstError("Choose a department in your institution.")
    if not isinstance(uses, int) or not 1 <= uses <= 5000 or not isinstance(days, int) or not 1 <= days <= 365:
        raise InstError("Use 1 to 5,000 people and 1 to 365 days.")
    code = secrets.token_urlsafe(9)
    inv = _store().rec_put(INVITES, code, {"institution": iid, "role": role, "unit": unit, "email": (email or "").strip().lower() or None,
                                           "uses_left": uses, "expires_at": time.time() + days * DAY, "created_by": member["uid"],
                                           "revoked": False})
    _audit(member["uid"], "inst.invite_created", iid, role=role, uses=uses, days=days)
    return inv


def invites(iid: str) -> list[dict]:
    now = time.time()
    return [i for i in _store().rec_find(INVITES, {"institution": iid}, limit=500)
            if not i.get("revoked") and i["expires_at"] > now and i["uses_left"] > 0]


def revoke_invite(member: dict, code: str) -> None:
    inv = _store().rec_get(INVITES, code)
    if not inv or inv["institution"] != member["institution"]:
        raise InstError("Not found.", 404)
    if member["role"] == "lecturer" and inv.get("created_by") != member["uid"]:
        raise InstError("You can only cancel invites you made.", 403)
    _store().rec_put(INVITES, code, {"revoked": True}, merge=True)


def invite_info(code: str) -> dict:
    """What the join page shows before someone accepts (no member data)."""
    inv = _store().rec_get(INVITES, code) if code and len(code) < 40 else None
    if not inv or inv.get("revoked") or inv["expires_at"] < time.time() or inv["uses_left"] <= 0:
        raise InstError("This invite link has expired or was cancelled. Ask for a new one.", 404)
    inst = get(inv["institution"])
    if inst["status"] in ("suspended", "ended"):
        raise InstError("This institution isn't taking new members right now.", 410)
    unit = _store().rec_get(UNITS, inv["unit"]) if inv.get("unit") else None
    return {"institution": inst["name"], "role": inv["role"], "role_label": ROLES[inv["role"]],
            "unit": unit["name"] if unit else None, "for_email": inv.get("email")}


def accept_invite(user: dict, code: str) -> dict:
    info = invite_info(code)
    store = _store()
    inv = store.rec_get(INVITES, code)
    if inv.get("email") and inv["email"] != (user.get("email") or "").lower():
        raise InstError(f"This invite is for {inv['email']}. Sign in with that account.", 403)
    inst = get(inv["institution"])
    m = _join(store, inst, user, inv["role"], inv.get("unit"), user["uid"])
    store.rec_put(INVITES, code, {"uses_left": inv["uses_left"] - 1}, merge=True)
    return {**m, "institution_name": info["institution"]}


# ---------------------------------------------------------------- managing people

def set_role(actor: str, iid: str, uid: str, role: str, by_staff: bool = False) -> dict:
    if role not in ROLES:
        raise InstError("Choose a role.")
    store = _store()
    m = store.rec_get(MEMBERS, _mid(iid, uid))
    if not m or m["status"] != "active":
        raise InstError("Not found.", 404)
    if m["role"] == "inst_admin" and role != "inst_admin" and len(store.rec_find(MEMBERS, {"institution": iid, "role": "inst_admin", "status": "active"})) <= 1:
        raise InstError("An institution needs at least one admin. Make someone else admin first.")
    m = store.rec_put(MEMBERS, m["id"], {"role": role}, merge=True)
    store.upsert_user(uid, {"inst_role": role})
    _audit(actor, "inst.role_changed", iid, uid=uid, role=role, by_staff=by_staff or None)
    return m


def update_member(actor_member: dict, uid: str, unit=..., supervisor=..., seat=...) -> dict:
    iid = actor_member["institution"]
    store = _store()
    m = store.rec_get(MEMBERS, _mid(iid, uid))
    if not m or m["status"] != "active":
        raise InstError("Not found.", 404)
    is_admin = actor_member["role"] == "inst_admin"
    if actor_member["role"] == "lecturer" and m.get("unit") != actor_member.get("unit"):
        raise InstError("You can manage people in your own department.", 403)
    patch = {}
    if unit is not ...:
        if not is_admin:
            raise InstError("Only an institution admin can move people between departments.", 403)
        if unit:
            u = store.rec_get(UNITS, unit)
            if not u or u["institution"] != iid:
                raise InstError("Choose a department in your institution.")
        patch["unit"] = unit or None
    if supervisor is not ...:
        if supervisor:
            sm = store.rec_get(MEMBERS, _mid(iid, supervisor))
            if not sm or sm["status"] != "active" or sm["role"] not in ("supervisor", "lecturer"):
                raise InstError("Choose a supervisor or lecturer in your institution.")
            if supervisor == uid:
                raise InstError("Someone can't supervise themselves.")
        patch["supervisor"] = supervisor or None
    if seat is not ...:
        if not is_admin:
            raise InstError("Only an institution admin can give or remove seats.", 403)
        if seat and not m.get("seat") and seats_used(iid) >= int(get(iid).get("seats") or 0):
            raise InstError("All seats are in use. Ask Omixa for more seats or remove one first.", 409)
        patch["seat"] = bool(seat)
    m = store.rec_put(MEMBERS, m["id"], patch, merge=True)
    if "seat" in patch:
        inst = get(iid)
        store.upsert_user(uid, {"inst_seat_until": inst["until"] if patch["seat"] and paid_up(inst) else 0})
    _audit(actor_member["uid"], "inst.member_updated", iid, uid=uid, **{k: v for k, v in patch.items()})
    return m


def remove_member(actor: str, iid: str, uid: str, leaving: bool = False) -> None:
    """Removing (or leaving) ends the seat. The person keeps their account and everything in it."""
    store = _store()
    m = store.rec_get(MEMBERS, _mid(iid, uid))
    if not m or m["status"] != "active":
        raise InstError("Not found.", 404)
    if m["role"] == "inst_admin" and len(store.rec_find(MEMBERS, {"institution": iid, "role": "inst_admin", "status": "active"})) <= 1:
        raise InstError("An institution needs at least one admin. Make someone else admin first.")
    store.rec_put(MEMBERS, m["id"], {"status": "removed", "seat": False, "removed_at": time.time()}, merge=True)
    for other in store.rec_find(MEMBERS, {"institution": iid, "supervisor": uid, "status": "active"}, limit=10000):
        store.rec_put(MEMBERS, other["id"], {"supervisor": None}, merge=True)
    store.upsert_user(uid, {"institution": None, "inst_role": None, "inst_seat_until": 0})
    _audit(actor, "inst.member_left" if leaving else "inst.member_removed", iid, uid=uid)


# ---------------------------------------------------------------- units

def add_unit(member: dict, kind: str, name: str, parent: Optional[str] = None) -> dict:
    iid = member["institution"]
    name = _clean(name, 100)
    if kind not in ("faculty", "department") or len(name) < 2:
        raise InstError("Give a faculty or department name.")
    store = _store()
    if kind == "department":
        p = store.rec_get(UNITS, parent) if parent else None
        if not p or p["institution"] != iid or p["kind"] != "faculty":
            raise InstError("Choose the faculty this department belongs to.")
    else:
        parent = None
    for u in store.rec_find(UNITS, {"institution": iid, "kind": kind}, limit=2000):
        if u["name"].lower() == name.lower() and u.get("parent") == parent:
            raise InstError("That already exists.", 409)
    u = store.rec_put(UNITS, None, {"institution": iid, "kind": kind, "name": name, "parent": parent})
    _audit(member["uid"], "inst.unit_added", iid, kind=kind, name=name)
    return u


def remove_unit(member: dict, unit_id: str) -> None:
    store = _store()
    u = store.rec_get(UNITS, unit_id)
    if not u or u["institution"] != member["institution"]:
        raise InstError("Not found.", 404)
    if store.rec_find(UNITS, {"parent": unit_id}, limit=1):
        raise InstError("Remove or move its departments first.")
    if store.rec_find(MEMBERS, {"institution": member["institution"], "unit": unit_id, "status": "active"}, limit=1):
        raise InstError("Move the people in this department first.")
    store.rec_delete(UNITS, unit_id)
    _audit(member["uid"], "inst.unit_removed", member["institution"], name=u["name"])


def units(iid: str) -> list[dict]:
    rows = _store().rec_find(UNITS, {"institution": iid}, limit=5000)
    return sorted(rows, key=lambda u: (u["kind"] != "faculty", u["name"].lower()))


# ---------------------------------------------------------------- what people can see

def members_for(viewer: dict) -> list[dict]:
    """Members the viewer may see: admins everyone, lecturers their department, supervisors their supervisees."""
    store = _store()
    iid = viewer["institution"]
    rows = store.rec_find(MEMBERS, {"institution": iid, "status": "active"}, limit=100000)
    if viewer["role"] == "lecturer":
        rows = [r for r in rows if r.get("unit") == viewer.get("unit") or r["uid"] == viewer["uid"]]
    elif viewer["role"] == "supervisor":
        rows = [r for r in rows if r.get("supervisor") == viewer["uid"] or r["uid"] == viewer["uid"]]
    elif viewer["role"] != "inst_admin":
        rows = [r for r in rows if r["uid"] == viewer["uid"]]
    keep = ("uid", "email", "name", "role", "unit", "supervisor", "seat", "joined_at")
    return sorted(({k: r.get(k) for k in keep} for r in rows), key=lambda r: (r["role"] != "inst_admin", (r.get("name") or "").lower()))


def _month_usage(uid: str) -> dict:
    """Counts only. No content ever leaves a person's account through the institution."""
    from accounts import features
    store = _store()
    mk = features.month_key()
    try:
        forms = len(store.list_docs("questionnaires", uid))
    except Exception:
        forms = 0
    return {"questionnaires": forms,
            "responses_this_month": int(store.get_usage(uid, f"qnr_responses_{mk}") or 0),
            "cleans_this_month": int(store.get_usage(uid, f"data_cleans_{mk}") or 0),
            "research_projects": len(store.rec_find("research_projects", {"owner": uid}, limit=1000))}


def dashboard(viewer: dict) -> dict:
    inst = get(viewer["institution"])
    people = members_for(viewer)
    show_usage = can(viewer, "usage.view")
    by_role: dict = {}
    for p in people:
        by_role[p["role"]] = by_role.get(p["role"], 0) + 1
    totals = {"questionnaires": 0, "responses_this_month": 0, "cleans_this_month": 0, "research_projects": 0}
    active = 0
    usage = {}
    if show_usage:
        for p in people:
            u = _month_usage(p["uid"])
            usage[p["uid"]] = u
            for k in totals:
                totals[k] += u[k]
            active += 1 if (u["responses_this_month"] or u["cleans_this_month"]) else 0
    unit_names = {u["id"]: u["name"] for u in units(inst["id"])}
    by_unit: dict = {}
    for p in people:
        key = unit_names.get(p.get("unit"), "No department")
        row = by_unit.setdefault(key, {"unit": key, "people": 0, "responses_this_month": 0, "cleans_this_month": 0})
        row["people"] += 1
        if show_usage:
            row["responses_this_month"] += usage[p["uid"]]["responses_this_month"]
            row["cleans_this_month"] += usage[p["uid"]]["cleans_this_month"]
    return {"institution": {k: inst.get(k) for k in ("id", "name", "short_name", "status", "seats", "until")},
            "seats_used": seats_used(inst["id"]), "paid_up": paid_up(inst),
            "people": len(people), "by_role": by_role, "active_this_month": active if show_usage else None,
            "totals": totals if show_usage else None,
            "by_unit": sorted(by_unit.values(), key=lambda r: -r["people"]) if show_usage else None,
            "usage": usage if show_usage else None}
