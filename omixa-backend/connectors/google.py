"""Google Sheets access for Google Forms live cleaning.

Google Forms saves every response into a "responses" Google Sheet. Omixa reads that sheet and writes a clean copy
into a NEW TAB of the same sheet ("Omixa - Clean"). The form, and the responses tab, are never changed.

Permission: drive.file only. The user picks the sheet in Google's own file picker, and Omixa can open only the
files picked that way (nothing else in their Drive). That scope is "non-sensitive" for Google's app review.

Two backends with one interface:
  GoogleClient   real Google APIs (OAuth tokens, REST over `requests`)
  DemoGoogle     a built-in practice account with sample form sheets (OMIXA_DEMO_CONNECTORS=1), for trying and
                 filming the feature without Google credentials. Clearly labelled "Demo" in the app.
"""
from __future__ import annotations

import csv
import io
import os
import threading
import time
from urllib.parse import quote, urlencode

import requests

from config import Config

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
SCOPES = "openid email https://www.googleapis.com/auth/drive.file"
CLEAN_TAB = "Omixa - Clean"
TIMEOUT = 20


class GoogleError(Exception):
    pass


def configured() -> bool:
    return bool(Config.GOOGLE_CLIENT_ID and Config.GOOGLE_CLIENT_SECRET)


def demo() -> bool:
    return Config.DEMO_CONNECTORS and not configured()


def redirect_uri(host_url: str) -> str:
    return (Config.PUBLIC_BASE_URL or host_url).rstrip("/") + "/api/connect/google/callback"


def auth_url(state: str, host_url: str) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": Config.GOOGLE_CLIENT_ID, "redirect_uri": redirect_uri(host_url), "response_type": "code",
        "scope": SCOPES, "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state})


class GoogleClient:
    def __init__(self, refresh_token: str):
        self.refresh_token = refresh_token
        self._access, self._exp = None, 0.0

    @staticmethod
    def exchange_code(code: str, host_url: str) -> dict:
        r = requests.post(TOKEN_URL, data={"code": code, "client_id": Config.GOOGLE_CLIENT_ID,
                                           "client_secret": Config.GOOGLE_CLIENT_SECRET,
                                           "redirect_uri": redirect_uri(host_url), "grant_type": "authorization_code"},
                          timeout=TIMEOUT)
        if r.status_code != 200:
            raise GoogleError("Google sign-in did not complete. Please try connecting again.")
        tok = r.json()
        email = None
        try:
            u = requests.get(USERINFO_URL, headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=TIMEOUT)
            email = u.json().get("email") if u.ok else None
        except requests.RequestException:
            pass
        if not tok.get("refresh_token"):
            raise GoogleError("Google didn't give Omixa ongoing access. Remove Omixa from your Google account's "
                              "third-party access and connect again.")
        return {"refresh_token": tok["refresh_token"], "email": email}

    def access_token(self) -> str:
        if self._access and time.time() < self._exp - 60:
            return self._access
        r = requests.post(TOKEN_URL, data={"client_id": Config.GOOGLE_CLIENT_ID, "client_secret": Config.GOOGLE_CLIENT_SECRET,
                                           "refresh_token": self.refresh_token, "grant_type": "refresh_token"}, timeout=TIMEOUT)
        if r.status_code != 200:
            raise GoogleError("Omixa's access to Google was removed. Connect Google again.")
        j = r.json()
        self._access, self._exp = j["access_token"], time.time() + int(j.get("expires_in", 3600))
        return self._access

    def _h(self):
        return {"Authorization": f"Bearer {self.access_token()}"}

    def spreadsheet(self, sid: str) -> dict:
        r = requests.get(f"{SHEETS}/{quote(sid)}", params={"fields": "properties.title,sheets.properties(title,sheetId)"},
                         headers=self._h(), timeout=TIMEOUT)
        if r.status_code in (403, 404):
            raise GoogleError("Omixa can't open that sheet. Pick it again in the Google file picker.")
        if not r.ok:
            raise GoogleError("Google Sheets didn't respond. Try again in a minute.")
        j = r.json()
        return {"title": j["properties"]["title"], "tabs": [s["properties"]["title"] for s in j.get("sheets", [])]}

    def read(self, sid: str, tab: str) -> list[list[str]]:
        r = requests.get(f"{SHEETS}/{quote(sid)}/values/{quote(_a1(tab))}", params={"majorDimension": "ROWS"},
                         headers=self._h(), timeout=TIMEOUT)
        if not r.ok:
            raise GoogleError("Couldn't read the responses tab.")
        return r.json().get("values", [])

    def write_clean(self, sid: str, rows: list[list]) -> None:
        meta = self.spreadsheet(sid)
        if CLEAN_TAB not in meta["tabs"]:
            r = requests.post(f"{SHEETS}/{quote(sid)}:batchUpdate", headers=self._h(), timeout=TIMEOUT,
                              json={"requests": [{"addSheet": {"properties": {"title": CLEAN_TAB}}}]})
            if not r.ok:
                raise GoogleError("Couldn't add the Omixa - Clean tab.")
        rng = quote(_a1(CLEAN_TAB))
        requests.post(f"{SHEETS}/{quote(sid)}/values/{rng}:clear", headers=self._h(), timeout=TIMEOUT)
        r = requests.put(f"{SHEETS}/{quote(sid)}/values/{rng}!A1", params={"valueInputOption": "RAW"}, headers=self._h(),
                         json={"values": rows}, timeout=TIMEOUT)
        if not r.ok:
            raise GoogleError("Couldn't write the clean copy to the sheet.")

    def sheet_url(self, sid: str) -> str:
        return f"https://docs.google.com/spreadsheets/d/{sid}/edit"


def _a1(tab: str) -> str:
    return "'" + tab.replace("'", "''") + "'"


# ------------------------------------------------------------------ demo account
_DEMO_LOCK = threading.Lock()
_DEMO: dict = {}


def _demo_seed():
    if _DEMO:
        return
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "demo_data", "student_survey.csv"), encoding="utf-8") as f:
        survey = list(csv.reader(f))
    with open(os.path.join(here, "demo_data", "customer_feedback.csv"), encoding="utf-8") as f:
        feedback = list(csv.reader(f))
    _DEMO["demo-student-survey"] = {"title": "Final year project survey (Responses)",
                                    "tabs": {"Form responses 1": survey[:41]}, "pending": survey[41:]}
    _DEMO["demo-customer-feedback"] = {"title": "Customer feedback form (Responses)",
                                       "tabs": {"Form responses 1": feedback[:26]}, "pending": feedback[26:]}


class DemoGoogle:
    email = "practice@omixa.demo"

    def __init__(self, *_):
        with _DEMO_LOCK:
            _demo_seed()

    @staticmethod
    def files() -> list[dict]:
        with _DEMO_LOCK:
            _demo_seed()
            return [{"id": k, "name": v["title"]} for k, v in _DEMO.items()]

    def spreadsheet(self, sid):
        with _DEMO_LOCK:
            if sid not in _DEMO:
                raise GoogleError("Omixa can't open that sheet.")
            return {"title": _DEMO[sid]["title"], "tabs": list(_DEMO[sid]["tabs"])}

    def read(self, sid, tab):
        with _DEMO_LOCK:
            return [list(r) for r in _DEMO[sid]["tabs"][tab]]

    def write_clean(self, sid, rows):
        with _DEMO_LOCK:
            _DEMO[sid]["tabs"][CLEAN_TAB] = [["" if v is None else str(v) for v in r] for r in rows]

    def sheet_url(self, sid):
        return f"/connect/demo-sheet/{sid}"

    @staticmethod
    def add_responses(sid: str, n: int = 5) -> int:
        """Demo only: pretend n more people just filled in the form."""
        with _DEMO_LOCK:
            d = _DEMO.get(sid)
            if not d:
                return 0
            take, d["pending"] = d["pending"][:n], d["pending"][n:]
            d["tabs"]["Form responses 1"].extend(take)
            return len(take)

    @staticmethod
    def tab(sid: str, name: str):
        with _DEMO_LOCK:
            d = _DEMO.get(sid)
            return (d["title"], [list(r) for r in d["tabs"].get(name, [])], list(d["tabs"])) if d else (None, None, [])
