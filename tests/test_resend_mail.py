"""Resend (HTTPS) email: used when RESEND_API_KEY is set, because Railway Trial/Hobby block SMTP ports."""
import pytest

from config import Config
from utils import mailer


class Resp:
    def __init__(self, status, body=None):
        self.status_code, self._b = status, body or {}

    def json(self):
        return self._b


class Http:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls.append((url, json, headers))
        if isinstance(self.resp, Exception):
            raise self.resp
        return self.resp


@pytest.fixture
def resend(monkeypatch):
    monkeypatch.setattr(Config, "RESEND_API_KEY", "re_test_key")
    monkeypatch.setattr(Config, "MAIL_DEFAULT_SENDER", "Omixa <hello@getomixa.com>")
    monkeypatch.setattr(Config, "SMTP_USERNAME", "")
    monkeypatch.setattr(Config, "SMTP_PASSWORD", "")
    yield
    mailer._http = None


def test_configured_without_smtp(resend):
    assert mailer.config_problems() == [] and mailer.is_configured()
    assert "Resend" in mailer.status_line()


def test_sends_over_https(resend):
    http = Http(Resp(200, {"id": "abc"})); mailer._http = http
    r = mailer.send_email("ada@example.com", "Hello", "Plain text", "<p>Hi</p>", reply_to="help@getomixa.com")
    assert r.ok
    url, body, headers = http.calls[0]
    assert url == "https://api.resend.com/emails" and headers["Authorization"] == "Bearer re_test_key"
    assert body["from"] == "Omixa <hello@getomixa.com>" and body["to"] == ["ada@example.com"]
    assert body["subject"] == "Hello" and body["html"] == "<p>Hi</p>" and body["reply_to"] == "help@getomixa.com"


@pytest.mark.parametrize("status,code,retry", [(401, "auth_failed", False), (403, "auth_failed", False), (422, "sender_refused", False),
                                               (429, "rate_limited", True), (503, "timeout", True)])
def test_failures(resend, status, code, retry):
    mailer._http = Http(Resp(status, {"message": "The getomixa.com domain is not verified"}))
    r = mailer.send_email("ada@example.com", "Hello", "Text")
    assert not r.ok and r.code == code and r.retryable is retry


def test_network_error(resend):
    mailer._http = Http(OSError("down"))
    r = mailer.send_email("ada@example.com", "Hello", "Text")
    assert r.code == "connection_failed" and r.retryable


def test_sender_still_required(resend, monkeypatch):
    monkeypatch.setattr(Config, "MAIL_DEFAULT_SENDER", "")
    assert mailer.config_problems() == ["MAIL_DEFAULT_SENDER is not set"]
