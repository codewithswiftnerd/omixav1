"""GET /api/credits: today's free cleans (the "balance" pill), and the invite link for signed-in users."""
from flask import Blueprint, jsonify, request

from accounts import auth, credits
from accounts.entitlements import effective
from accounts.store import get_store
from config import Config
from utils.session import current_session_hash

credits_bp = Blueprint("credits", __name__)


def _is_pro(uid):
    if not uid:
        return False
    try:
        store = get_store()
        user = store.get_user(uid) if store is not None else None
        return bool(user and effective(user)["is_pro"])
    except Exception:
        return False


@credits_bp.get("/")
def get_credits():
    uid = auth.current_uid()
    st = credits.status(uid, current_session_hash(), _is_pro(uid))
    if uid:
        code = credits.referral_code(uid)
        base = (Config.PUBLIC_BASE_URL if hasattr(Config, "PUBLIC_BASE_URL") and Config.PUBLIC_BASE_URL else request.host_url).rstrip("/")
        st["invite"] = {"code": code, "link": f"{base}/?ref={code}", "bonus": Config.CREDITS_REFERRAL_BONUS,
                        "joined": credits.referral_count(uid)}
    return jsonify(st)
