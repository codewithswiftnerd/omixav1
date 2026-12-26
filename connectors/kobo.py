"""KoboToolbox (used by many NGOs and researchers): pull a form's submissions with the user's API token.

Kobo has no place to write a clean copy back, so the cleaned result is kept for download in Omixa (and re-made on
every sync). Servers: https://kf.kobotoolbox.org (global), https://eu.kobotoolbox.org, or a self-hosted KPI URL.
"""
from __future__ import annotations

import re

import requests

TIMEOUT = 25
DEFAULT_SERVER = "https://kf.kobotoolbox.org"


class KoboError(Exception):
    pass


def normalise_server(url: str) -> str:
    url = (url or DEFAULT_SERVER).strip().rstrip("/")
    if not re.match(r"^https://[a-z0-9.\-]+(:\d+)?$", url, re.I):
        raise KoboError("Use your Kobo server address, like https://kf.kobotoolbox.org")
    return url


class KoboClient:
    def __init__(self, server: str, token: str):
        self.server, self.token = normalise_server(server), token

    def _get(self, path, **params):
        try:
            r = requests.get(self.server + path, params=params, headers={"Authorization": f"Token {self.token}"}, timeout=TIMEOUT)
        except requests.RequestException:
            raise KoboError("Couldn't reach the Kobo server.")
        if r.status_code in (401, 403):
            raise KoboError("Kobo didn't accept that API token.")
        if not r.ok:
            raise KoboError("Kobo returned an error. Try again later.")
        return r.json()

    def forms(self) -> list[dict]:
        j = self._get("/api/v2/assets.json", asset_type="survey", limit=200)
        return [{"id": a["uid"], "name": a.get("name") or a["uid"], "submissions": a.get("deployment__submission_count", 0)}
                for a in j.get("results", []) if a.get("has_deployment", True)]

    def form_name(self, uid: str) -> str:
        return self._get(f"/api/v2/assets/{uid}.json").get("name") or uid

    def rows(self, uid: str, limit: int = 30000) -> list[list[str]]:
        return records_to_rows(self.records(uid, limit))

    def records(self, uid: str, limit: int = 30000) -> list[dict]:
        out, start = [], 0
        while True:
            j = self._get(f"/api/v2/assets/{uid}/data.json", start=start, limit=1000)
            res = j.get("results", [])
            out.extend(res)
            start += len(res)
            if not res or not j.get("next") or start >= limit:
                break
        return out


def records_to_rows(records: list[dict]) -> list[list[str]]:
    """Kobo JSON -> table. Group prefixes ("group_x/question") are dropped from headers; system fields hidden."""
    if not records:
        return []
    keys = []
    for rec in records:
        for k in rec:
            if k.startswith("_") or k in ("formhub/uuid", "meta/instanceID", "__version__", "start", "end"):
                continue
            if k not in keys:
                keys.append(k)
    header = [k.split("/")[-1].replace("_", " ").strip().capitalize() for k in keys]
    seen = {}
    for i, h in enumerate(header):
        seen[h] = seen.get(h, 0) + 1
        if seen[h] > 1:
            header[i] = f"{h} {seen[h]}"
    rows = [header]
    for rec in records:
        rows.append(["" if rec.get(k) is None else str(rec.get(k)) for k in keys])
    return rows


class DemoKobo:
    """Practice Kobo server (OMIXA_DEMO_CONNECTORS=1)."""
    def __init__(self, *_):
        pass

    def forms(self):
        return [{"id": "demo-ngo-household", "name": "Household needs assessment 2026", "submissions": 30}]

    def form_name(self, uid):
        return "Household needs assessment 2026"

    def rows(self, uid, limit=30000):
        return records_to_rows(self.records(uid, limit))

    def records(self, uid, limit=30000):
        import random
        rnd = random.Random(5)
        recs = []
        for i in range(30):
            recs.append({"_id": i, "group_hh/respondent_gender": rnd.choice(["female", "Female", "male", "F", "M"]),
                         "group_hh/household_size": rnd.choice(["4", "5", "6", "3", "7", "five", "8"]),
                         "group_hh/state": rnd.choice(["Borno", "borno state", "Yobe", "Adamawa", "Adamwa", "Yobe State"]),
                         "group_needs/main_need": rnd.choice(["Food", "food", "Water", "Shelter", "Health", "health care"]),
                         "group_needs/monthly_income": rnd.choice(["N15,000", "₦20000", "10000", "N8k", "", "25000"]),
                         "group_hh/phone": rnd.choice(["0803 412 7789", "08062319047", "+2348059190143", "0902668018", ""])})
        return recs
