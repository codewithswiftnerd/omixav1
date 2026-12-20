"""Daily cleaning credits and invite-a-friend bonuses.

The idea (like the daily limits in AI chat apps): Free cleaning is generous but metered, so heavy users see why Pro
is worth it.

    * Free (no account needed): CREDITS_FREE_PER_DAY cleans a day (default 2), counted per browser, or per
      account when signed in, plus a per-IP ceiling for shared campus Wi-Fi. Then: "upgrade to Pro".
    * Pro: unlimited for people, with a fair-use ceiling that only stops abuse

A credit is spent when "Clean my data" succeeds on a NEW file. Re-running the same file with different choices is
free, uploading and seeing the health score is always free. Days reset at midnight in CREDITS_TIMEZONE.

Storage is the metadata DB (SQLite / Postgres via db.py), keyed by HMAC-hashed principals, never raw ids.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import time
from typing import Optional
from zoneinfo import ZoneInfo

import db
from config import Config


class OutOfCredits(Exception):
    def __init__(self, status: dict):
        self.status = status
        super().__init__("out of credits")

    def to_response(self) -> dict:
        s = self.status
        msg = (f"Your {s['limit']} free cleans for today are finished. Upgrade to Pro to keep cleaning."
               if s["plan"] != "pro" else "You've reached today's fair-use limit. It resets at midnight.")
        return {"error": msg, "out_of_credits": True, "credits": s, "upgrade_required": s["plan"] != "pro"}


# ------------------------------------------------------------------ days and principals
def today() -> str:
    return _dt.datetime.now(ZoneInfo(Config.CREDITS_TIMEZONE)).date().isoformat()


def resets_at() -> str:
    tz = ZoneInfo(Config.CREDITS_TIMEZONE)
    tomorrow = _dt.datetime.now(tz).date() + _dt.timedelta(days=1)
    return _dt.datetime.combine(tomorrow, _dt.time.min, tzinfo=tz).isoformat()


def _h(value: str) -> str:
    return hmac.new(Config.SECRET_KEY.encode(), value.encode(), hashlib.sha256).hexdigest()[:32]


def principal_for(uid: Optional[str], session_hash: Optional[str]) -> str:
    return f"u:{_h(uid)}" if uid else f"s:{session_hash or 'none'}"


def ip_principal(ip: str) -> str:
    return f"ip:{_h(ip or 'unknown')}"


# ------------------------------------------------------------------ storage
def _used(principal: str, day: str) -> int:
    with db._cursor() as cur:
        cur.execute("SELECT used FROM credit_usage WHERE day = ? AND principal = ?", (day, principal))
        row = cur.fetchone()
    if not row:
        return 0
    return int(row["used"] if isinstance(row, dict) else row[0])


def _add_used(principal: str, day: str, n: int = 1) -> None:
    with db._cursor() as cur:
        cur.execute("INSERT INTO credit_usage (day, principal, used) VALUES (?, ?, ?) "
                    "ON CONFLICT(day, principal) DO UPDATE SET used = credit_usage.used + ?", (day, principal, n, n))


def bonus_balance(uid: Optional[str]) -> int:
    if not uid:
        return 0
    with db._cursor() as cur:
        cur.execute("SELECT balance FROM credit_bonus WHERE uid = ?", (_h(uid),))
        row = cur.fetchone()
    if not row:
        return 0
    return int(row["balance"] if isinstance(row, dict) else row[0])


def add_bonus(uid: str, n: int) -> None:
    _add_bonus_hashed(_h(uid), n)


def _add_bonus_hashed(uid_hash: str, n: int) -> None:
    with db._cursor() as cur:
        cur.execute("INSERT INTO credit_bonus (uid, balance, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(uid) DO UPDATE SET balance = credit_bonus.balance + ?, updated_at = ?",
                    (uid_hash, n, time.time(), n, time.time()))


def _take_bonus(uid: str) -> bool:
    with db._cursor() as cur:
        cur.execute("UPDATE credit_bonus SET balance = balance - 1, updated_at = ? WHERE uid = ? AND balance > 0",
                    (time.time(), _h(uid)))
        return (cur.rowcount or 0) > 0


def _job_charged(job_id: str) -> bool:
    with db._cursor() as cur:
        cur.execute("SELECT 1 FROM credit_jobs WHERE job_id = ?", (job_id,))
        return cur.fetchone() is not None


# ------------------------------------------------------------------ public API
def limit_for(plan: str, uid: Optional[str] = None) -> int:
    """Daily cleans for a plan, as set in the admin dashboard (accounts/plan_settings), with any grace an
    account has from a past reduction (accounts/transitions)."""
    from accounts import features
    user = None
    if uid and plan == "free":
        try:
            from accounts.store import get_store
            user = get_store().get_user(uid)
        except Exception:
            user = None
    return features.tier_limit("data.cleans_per_day", plan, user)


def status(uid: Optional[str], session_hash: Optional[str], is_pro: bool) -> dict:
    plan = "pro" if is_pro else "free"     # one free tier, signed in or not
    day = today()
    used = _used(principal_for(uid, session_hash), day)
    limit = limit_for(plan, uid)
    bonus = bonus_balance(uid) if plan == "free" else 0
    left = max(0, limit - used)
    return {
        "plan": plan, "limit": limit, "used": used, "left": left, "bonus": bonus,
        "total_left": left + bonus, "unlimited": plan == "pro", "resets_at": resets_at(), "day": day,
        "label": ("Unlimited cleaning" if plan == "pro" else
                  f"{left + bonus} of {limit + bonus} free clean{'s' if limit + bonus != 1 else ''} left today"),
        "word_limit": limit,
    }


def charge(job_id: str, uid: Optional[str], session_hash: Optional[str], is_pro: bool, ip: Optional[str] = None) -> dict:
    """Spend one credit for this job, or raise OutOfCredits. Idempotent per job: a second run of the same file is free."""
    if _job_charged(job_id):
        return status(uid, session_hash, is_pro)
    st = status(uid, session_hash, is_pro)
    principal, day = principal_for(uid, session_hash), st["day"]
    source = "daily"
    if st["left"] <= 0:
        if st["plan"] == "free" and uid and _take_bonus(uid):
            source = "bonus"
        else:
            raise OutOfCredits(st)
    if not uid and st["plan"] == "free" and ip is not None:
        ipp = ip_principal(ip)
        if _used(ipp, day) >= Config.CREDITS_ANON_PER_IP_PER_DAY:
            raise OutOfCredits({**st, "left": 0, "total_left": 0})
        _add_used(ipp, day)
    if source == "daily":
        _add_used(principal, day)
    if uid:   # monthly count per account, shown to the person's institution as a number only
        try:
            from accounts import features
            from accounts.store import get_store
            get_store().incr_usage(uid, f"data_cleans_{features.month_key()}")
        except Exception:
            pass
    with db._cursor() as cur:
        cur.execute("INSERT INTO credit_jobs (job_id, principal, day, source, created_at) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(job_id) DO NOTHING", (job_id, principal, day, source, time.time()))
    return status(uid, session_hash, is_pro)


def refund(job_id: str, uid: Optional[str], session_hash: Optional[str]) -> None:
    """The clean failed: give the credit back so a broken file never costs anything."""
    with db._cursor() as cur:
        cur.execute("SELECT principal, day, source FROM credit_jobs WHERE job_id = ?", (job_id,))
        row = cur.fetchone()
        if not row:
            return
        principal, day, source = (row["principal"], row["day"], row["source"]) if isinstance(row, dict) else row
        cur.execute("DELETE FROM credit_jobs WHERE job_id = ?", (job_id,))
        if source == "daily":
            cur.execute("UPDATE credit_usage SET used = used - 1 WHERE day = ? AND principal = ? AND used > 0", (day, principal))
    if source == "bonus" and uid:
        add_bonus(uid, 1)


# ------------------------------------------------------------------ invite a friend
def referral_code(uid: str) -> str:
    """A short, shareable code for this user. Stored as code -> hashed uid, so the DB never holds the raw uid."""
    code = _h("ref:" + uid)[:10]
    with db._cursor() as cur:
        cur.execute("INSERT INTO referral_codes (code, uid_hash, created_at) VALUES (?, ?, ?) ON CONFLICT(code) DO NOTHING",
                    (code, _h(uid), time.time()))
    return code


def apply_referral(new_uid: str, code: Optional[str]) -> bool:
    """Called once, when a NEW account is created from an invite link. Both people get the bonus."""
    if not code or not new_uid or not isinstance(code, str) or len(code) > 20:
        return False
    with db._cursor() as cur:
        cur.execute("SELECT uid_hash FROM referral_codes WHERE code = ?", (code,))
        row = cur.fetchone()
    if not row:
        return False
    inviter = row["uid_hash"] if isinstance(row, dict) else row[0]
    me = _h(new_uid)
    if inviter == me:
        return False
    with db._cursor() as cur:
        cur.execute("SELECT 1 FROM referrals WHERE referred_uid = ?", (me,))
        if cur.fetchone() is not None:
            return False
        cur.execute("INSERT INTO referrals (referred_uid, referrer_uid, created_at) VALUES (?, ?, ?)", (me, inviter, time.time()))
    _add_bonus_hashed(me, Config.CREDITS_REFERRAL_BONUS)
    _add_bonus_hashed(inviter, Config.CREDITS_REFERRAL_BONUS)
    return True


def referral_count(uid: str) -> int:
    with db._cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM referrals WHERE referrer_uid = ?", (_h(uid),))
        row = cur.fetchone()
    return int(row["n"] if isinstance(row, dict) else row[0])
