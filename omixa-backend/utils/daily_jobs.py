"""Once-a-day jobs run by the web app itself, so no separate (paid) Railway cron service is needed.

The first request after 07:00 UTC (08:00 in Lagos) each day starts the jobs in a background thread:
  * "your pass ends soon" notices and emails (accounts/passes.py)
  * "your Pro subscription ends soon" emails (accounts/reminders.py), when email is set up
  * closing old Paystack subscriptions left over from plan switches (accounts/paystack.py)

A claim in Firestore (settings/daily_jobs) makes sure only one worker runs them per day; each reminder also
remembers it was sent, so even a double run never repeats one. Turn off with OMIXA_DAILY_JOBS_IN_WEB=0 (for
example if you prefer scripts/send_expiry_reminders.py as a cron service).
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

logger = logging.getLogger("omixa.daily")
START_HOUR_UTC = 7
CHECK_EVERY = 600          # seconds between cheap "is it time?" checks in each worker
_state = {"checked": 0.0, "running": False}
_lock = threading.Lock()


def _today(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")


def run_all(store, now: float | None = None) -> dict:
    """The jobs themselves. Safe to call more than once a day."""
    from accounts import passes
    from utils import mailer
    now = now or time.time()
    out = {}
    mail_ok = not mailer.config_problems()
    try:
        out["passes"] = passes.send_ending_reminders(store, now, email=mail_ok)
    except Exception as exc:
        logger.error("pass reminders failed: %s", type(exc).__name__)
    if mail_ok:
        try:
            from accounts import reminders
            out["subscriptions"] = reminders.send_expiry_reminders(store, now)
        except Exception as exc:
            logger.error("subscription reminders failed: %s", type(exc).__name__)
    try:
        from accounts import paystack
        if paystack.configured():
            out["retired"] = paystack.retire_pending(store)
    except Exception as exc:
        logger.error("retiring old subscriptions failed: %s", type(exc).__name__)
    logger.info("daily jobs done: %s", out)
    return out


def claim(store, now: float) -> bool:
    """True for the first caller of the day (after START_HOUR_UTC)."""
    if datetime.fromtimestamp(now, timezone.utc).hour < START_HOUR_UTC:
        return False
    day = _today(now)
    rec = store.rec_get("settings", "daily_jobs") or {}
    if rec.get("day") == day:
        return False
    store.rec_put("settings", "daily_jobs", {"day": day, "started_at": now})
    return True


def maybe_run(now: float | None = None) -> bool:
    """Called on every request; costs nothing except a clock check almost every time."""
    now = now or time.time()
    if now - _state["checked"] < CHECK_EVERY or _state["running"]:
        return False
    with _lock:
        if now - _state["checked"] < CHECK_EVERY or _state["running"]:
            return False
        _state["checked"] = now
        try:
            from accounts.store import get_store
            store = get_store()
            if store is None or not claim(store, now):
                return False
        except Exception as exc:
            logger.error("daily jobs check failed: %s", type(exc).__name__)
            return False
        _state["running"] = True

    def work():
        try:
            run_all(store, now)
        finally:
            _state["running"] = False
    threading.Thread(target=work, name="omixa-daily", daemon=True).start()
    return True


def reset_for_tests() -> None:
    _state.update(checked=0.0, running=False)
