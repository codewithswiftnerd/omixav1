"""Omixa Institutions: the API members use (/api/institution), the join link (/join/<code>) and the page
(/institution). Every request is checked against the caller's own membership; another institution's ids
always answer 404."""
from flask import Blueprint, jsonify, redirect, render_template, request

from accounts import auth, institutions as inst

inst_api = Blueprint("institution_api", __name__)
inst_pages = Blueprint("institution_pages", __name__)


def _err(exc: inst.InstError):
    return jsonify({"error": exc.message}), exc.status


def _me():
    user, err = auth.current_user_record()
    return (None, None, err) if err else (user, inst.membership(user["uid"]), None)


def _body() -> dict:
    return request.get_json(silent=True) or {}


@inst_api.get("/")
def mine():
    """The caller's institution, role and what they can do (empty when they belong to none)."""
    user, m, err = _me()
    if err:
        return err
    if not m:
        return jsonify({"me": user["uid"], "member": None}), 200
    try:
        if inst.can(m, "inst.view"):
            data = inst.dashboard(m)
        else:
            i = inst.get(m["institution"])
            data = {"institution": {k: i.get(k) for k in ("id", "name", "status", "until")}, "paid_up": inst.paid_up(i)}
    except inst.InstError as exc:
        return _err(exc)
    perms = sorted(p for p in inst.PERMS if inst.can(m, p))
    unit_names = {u["id"]: u for u in inst.units(m["institution"])}
    sup = inst.membership(m["supervisor"], m["institution"]) if m.get("supervisor") else None
    return jsonify({"me": user["uid"], "member": {"role": m["role"], "role_label": inst.ROLES[m["role"]], "seat": m.get("seat"),
                               "unit": (unit_names.get(m.get("unit")) or {}).get("name"),
                               "supervisor": (sup or {}).get("name") or (sup or {}).get("email")},
                    "permissions": perms, "roles": inst.ROLES, **data}), 200


@inst_api.get("/<iid>/members")
def members(iid):
    user, _, err = _me()
    if err:
        return err
    try:
        m = inst.require(user["uid"], iid[:40], "members.view")
        return jsonify({"members": inst.members_for(m), "units": inst.units(iid), "roles": inst.ROLES}), 200
    except inst.InstError as exc:
        return _err(exc)


@inst_api.post("/<iid>/members/<uid>")
def member_update(iid, uid):
    user, _, err = _me()
    if err:
        return err
    b = _body()
    try:
        if "role" in b:
            inst.require(user["uid"], iid[:40], "members.manage")
            return jsonify({"member": inst.set_role(user["uid"], iid, uid[:128], str(b["role"]))}), 200
        perm = "members.manage" if ("seat" in b or "unit" in b) else "members.assign"
        m = inst.require(user["uid"], iid[:40], perm)
        kw = {k: b[k] for k in ("unit", "supervisor", "seat") if k in b}
        return jsonify({"member": inst.update_member(m, uid[:128], **kw)}), 200
    except inst.InstError as exc:
        return _err(exc)


@inst_api.post("/<iid>/members/<uid>/remove")
def member_remove(iid, uid):
    user, _, err = _me()
    if err:
        return err
    try:
        if uid == user["uid"]:
            if not inst.membership(user["uid"], iid[:40]):
                raise inst.InstError("Not found.", 404)
            inst.remove_member(user["uid"], iid, uid, leaving=True)
        else:
            inst.require(user["uid"], iid[:40], "members.manage")
            inst.remove_member(user["uid"], iid, uid[:128])
        return jsonify({"ok": True}), 200
    except inst.InstError as exc:
        return _err(exc)


@inst_api.post("/<iid>/units")
def unit_add(iid):
    user, _, err = _me()
    if err:
        return err
    b = _body()
    try:
        m = inst.require(user["uid"], iid[:40], "units.manage")
        return jsonify({"unit": inst.add_unit(m, str(b.get("kind") or ""), str(b.get("name") or ""), b.get("parent"))}), 201
    except inst.InstError as exc:
        return _err(exc)


@inst_api.post("/<iid>/units/<unit_id>/remove")
def unit_remove(iid, unit_id):
    user, _, err = _me()
    if err:
        return err
    try:
        inst.remove_unit(inst.require(user["uid"], iid[:40], "units.manage"), unit_id[:40])
        return jsonify({"ok": True}), 200
    except inst.InstError as exc:
        return _err(exc)


@inst_api.get("/<iid>/invites")
def invite_list(iid):
    user, _, err = _me()
    if err:
        return err
    try:
        m = inst.require(user["uid"], iid[:40], "invites.create")
        rows = inst.invites(iid)
        if m["role"] == "lecturer":
            rows = [r for r in rows if r.get("created_by") == user["uid"]]
        base = request.host_url.rstrip("/")
        return jsonify({"invites": [{"code": r["id"], "link": f"{base}/join/{r['id']}", "role": r["role"], "unit": r.get("unit"),
                                     "email": r.get("email"), "uses_left": r["uses_left"], "expires_at": r["expires_at"]} for r in rows]}), 200
    except inst.InstError as exc:
        return _err(exc)


@inst_api.post("/<iid>/invites")
def invite_create(iid):
    user, _, err = _me()
    if err:
        return err
    b = _body()
    try:
        m = inst.require(user["uid"], iid[:40], "invites.create")
        i = inst.create_invite(m, str(b.get("role") or ""), b.get("unit") or None, str(b.get("email") or ""),
                               int(b.get("uses") or 200), int(b.get("days") or 30))
        return jsonify({"invite": {"code": i["id"], "link": f"{request.host_url.rstrip('/')}/join/{i['id']}"}}), 201
    except (TypeError, ValueError):
        return jsonify({"error": "Use whole numbers."}), 400
    except inst.InstError as exc:
        return _err(exc)


@inst_api.post("/<iid>/invites/<code>/revoke")
def invite_revoke(iid, code):
    user, _, err = _me()
    if err:
        return err
    try:
        inst.revoke_invite(inst.require(user["uid"], iid[:40], "invites.create"), code[:40])
        return jsonify({"ok": True}), 200
    except inst.InstError as exc:
        return _err(exc)


@inst_api.get("/join/<code>")
def join_info(code):
    try:
        return jsonify(inst.invite_info(code[:40])), 200
    except inst.InstError as exc:
        return _err(exc)


@inst_api.post("/join/<code>")
def join(code):
    user, err = auth.current_user_record()
    if err:
        return err
    try:
        m = inst.accept_invite(user, code[:40])
        return jsonify({"joined": m["institution_name"], "role": m["role"], "seat": m["seat"]}), 201
    except inst.InstError as exc:
        return _err(exc)


# ------------------------------------------------------------------ pages
@inst_pages.get("/institution")
def page():
    return render_template("institution.html")


@inst_pages.get("/join/<code>")
def join_page(code):
    return render_template("institution_join.html", code=code[:40])
