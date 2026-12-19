"""'Your pass ends soon' reminders: in-app notices 5 days and 1 day before, emails when email is set up, each sent
once per pass end, re-armed by buying again; and the free once-a-day runner inside the web app."""
import time

import pytest

import accounts.store as store_mod
from accounts import passes
from accounts import emails
from utils import daily_jobs, mailer

DAY = 86400


@pytest.fixture
def store():
    s = store_mod.MemoryStore()
    store_mod.set_store_for_tests(s)
    return s


class Sent:
    def __init__(self, ok=True, code="ok"):
        self.calls, self.ok, self.code = [], ok, code

    def __call__(self, user, until, days_left):
        self.calls.append((user["uid"], days_left))
        return mailer.SendResult(self.ok, self.code, "")


def _notices(store, uid):
    return [n for n in store.list_docs("notifications", uid) if n.get("kind") == "pass_ending"]


def test_five_days_then_one_day_each_once(store, monkeypatch):
    sent = Sent(); monkeypatch.setattr(emails, "send_pass_ending", sent)
    now = time.time()
    store.upsert_user("ada", {"email": "ada@example.com", "name": "Ada", "pass_until": now + 4.5 * DAY})
    store.upsert_user("bola", {"email": "bola@example.com", "pass_until": now + 20 * DAY})      # not due
    c = passes.send_ending_reminders(store, now)
    assert c == {"notices": 1, "emails": 1, "email_failed": 0}
    n = _notices(store, "ada")[0]
    assert n["title"] == "Your Pro pass ends in 5 days" and n["link"] == "/pricing#pass-project"
    assert passes.send_ending_reminders(store, now + 3600) == {"notices": 0, "emails": 0, "email_failed": 0}   # never twice
    c = passes.send_ending_reminders(store, now + 3.8 * DAY)                                                  # 0.7 days left
    assert c["notices"] == 1 and sent.calls[-1] == ("ada", 1)
    assert sorted(x["title"] for x in _notices(store, "ada")) == ["Your Pro pass ends in 5 days", "Your Pro pass ends tomorrow"]
    assert _notices(store, "bola") == []


def test_buying_again_rearms_and_failed_email_retries(store, monkeypatch):
    bad = Sent(ok=False, code="timeout"); monkeypatch.setattr(emails, "send_pass_ending", bad)
    now = time.time()
    store.upsert_user("ada", {"email": "ada@example.com", "pass_until": now + 2 * DAY})
    assert passes.send_ending_reminders(store, now)["email_failed"] == 1
    good = Sent(); monkeypatch.setattr(emails, "send_pass_ending", good)
    c = passes.send_ending_reminders(store, now + 600)
    assert c == {"notices": 0, "emails": 1, "email_failed": 0}            # the notice isn't repeated, the email is retried
    store.upsert_user("ada", {"pass_until": now + 2 * DAY + 30 * DAY})    # bought another pass
    assert passes.send_ending_reminders(store, now + 700)["notices"] == 0  # now 32 days away: nothing due
    assert passes.send_ending_reminders(store, now + 28 * DAY)["notices"] == 1


def test_no_email_without_mail_setup_but_notice_still_shows(store, monkeypatch):
    sent = Sent(); monkeypatch.setattr(emails, "send_pass_ending", sent)
    now = time.time()
    store.upsert_user("ada", {"email": "ada@example.com", "pass_until": now + DAY / 2})
    assert passes.send_ending_reminders(store, now, email=False) == {"notices": 1, "emails": 0, "email_failed": 0}
    assert sent.calls == []


def test_skipped_when_pro_continues_another_way(store, monkeypatch):
    monkeypatch.setattr(emails, "send_pass_ending", Sent())
    now = time.time()
    store.upsert_user("ada", {"pass_until": now + 2 * DAY, "inst_seat_until": now + 90 * DAY})
    assert passes.send_ending_reminders(store, now)["notices"] == 0


def test_email_text(store):
    from utils import email_templates
    subject, text, html = email_templates.pass_ending("Ada", time.time() + DAY, 1)
    assert subject == "Your Omixa Pro pass ends tomorrow"
    assert "won't renew" in text and "added on top" in text and "/pricing#pass-project" in text


def test_daily_runner_claims_once_a_day(store, monkeypatch):
    from datetime import datetime, timezone
    morning = datetime(2027, 3, 4, 9, 0, tzinfo=timezone.utc).timestamp()
    early = datetime(2027, 3, 4, 5, 0, tzinfo=timezone.utc).timestamp()
    assert daily_jobs.claim(store, early) is False                 # before 08:00 Lagos
    assert daily_jobs.claim(store, morning) is True
    assert daily_jobs.claim(store, morning + 3600) is False        # already ran today
    assert daily_jobs.claim(store, morning + DAY) is True          # next day
    ran = []
    monkeypatch.setattr(daily_jobs, "run_all", lambda s, now=None: ran.append(now))
    daily_jobs.reset_for_tests()
    store.rec_put("settings", "daily_jobs", {"day": "2000-01-01"})
    assert daily_jobs.maybe_run(morning + 2 * DAY) is True
    for _ in range(50):
        if ran:
            break
        time.sleep(0.02)
    assert ran and daily_jobs.maybe_run(morning + 2 * DAY + 5) is False   # throttled
    daily_jobs.reset_for_tests()


def test_run_all_sends_pass_notices(store, monkeypatch):
    monkeypatch.setattr(emails, "send_pass_ending", Sent())
    store.upsert_user("ada", {"pass_until": time.time() + DAY})
    out = daily_jobs.run_all(store)
    assert out["passes"]["notices"] == 1



def test_receipt_email_after_paying(store, monkeypatch):
    sent = []
    monkeypatch.setattr(emails, "send_pass_receipt", lambda user, name, kobo, until: sent.append((user["email"], name, kobo)) or True)
    store.upsert_user("ada", {"email": "ada@example.com"})
    store.put_payment("omxp_1", {"uid": "ada", "kind": "pass", "pass": "project", "amount_kobo": 1_500_000, "days": 180, "currency": "NGN"})
    assert passes.apply_payment(store, {"reference": "omxp_1", "amount": 1_500_000, "currency": "NGN"}) == "pass active"
    assert sent == [("ada@example.com", "Project pass", 1_500_000)]
    from utils import email_templates
    subject, text, _ = email_templates.pass_receipt("Ada", "Project pass", "NGN 15,000.00", time.time() + 180 * DAY)
    assert subject == "Your Omixa Project pass is active" and "NGN 15,000.00" in text and "won't renew" in text
