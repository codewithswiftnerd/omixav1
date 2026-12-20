"""Saved cleaning recipes (Omixa Pro): "clean it the same way again".

A recipe is the set of choices from one clean (which fixes ran, answers to Omixa's questions, columns left as is,
standardised values, Nigeria-first, merge look-alikes). Next month's export of the same form is cleaned with one tap.
Only settings are stored, never data.
"""
import json

from flask import Blueprint, jsonify, request

from accounts import auth
from accounts.entitlements import pro_required
from accounts.store import get_store

recipes_bp = Blueprint("recipes", __name__)
KIND = "recipes"
ALLOWED = {"rules": list, "resolutions": list, "leave_as_is": list, "options": dict, "cleaning_profile": dict, "has_header": bool}
MAX_RECIPES = 50


def _clean_settings(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("settings must be an object")
    out = {}
    for k, typ in ALLOWED.items():
        if k in raw and raw[k] is not None:
            if not isinstance(raw[k], typ):
                raise ValueError(f"'{k}' has the wrong type")
            out[k] = raw[k]
    if len(json.dumps(out)) > 60_000:
        raise ValueError("This recipe is too large to save.")
    return out


@recipes_bp.get("/")
@pro_required
def list_recipes():
    store, uid = get_store(), auth.current_uid()
    mine = store.list_docs(KIND, uid)
    me = store.get_user(uid) or {}
    shared = []
    if me.get("team_owner"):   # team members also see the team owner's recipes (read-only)
        shared = [{**r, "shared": True} for r in store.list_docs(KIND, me["team_owner"])]
    return jsonify({"recipes": mine + shared})


@recipes_bp.post("/")
@pro_required
def save_recipe():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name") or "").strip()[:80]
    if not name:
        return jsonify({"error": "Give the recipe a name, like “Monthly survey”."}), 400
    try:
        settings = _clean_settings(body.get("settings"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    store, uid = get_store(), auth.current_uid()
    if not body.get("id") and len(store.list_docs(KIND, uid)) >= MAX_RECIPES:
        return jsonify({"error": f"You can keep up to {MAX_RECIPES} recipes. Delete one first."}), 400
    cols = body.get("columns") if isinstance(body.get("columns"), list) else []
    doc = store.save_doc(KIND, uid, body.get("id") if isinstance(body.get("id"), str) else None,
                         {"name": name, "settings": settings, "columns": [str(c)[:120] for c in cols[:500]]})
    return jsonify({"recipe": doc}), 201


@recipes_bp.delete("/<rid>")
@pro_required
def delete_recipe(rid):
    ok = get_store().delete_doc(KIND, auth.current_uid(), rid)
    return (jsonify({"deleted": True}), 200) if ok else (jsonify({"error": "Recipe not found"}), 404)
