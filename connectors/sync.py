"""Clean a live source (Google Form responses sheet or Kobo form) and deliver the clean copy.

Each sync cleans the WHOLE response table (so duplicates across old and new responses are caught) with the
connection's recipe (or Omixa's defaults), then:
  Google: writes the result to the "Omixa - Clean" tab of the same sheet (responses tab untouched)
  Kobo:   keeps the latest clean copy for download in Omixa
and records counts only (rows, new responses, scores, what is left), never the answers themselves.
"""
from __future__ import annotations

import logging
import os
import time

import pandas as pd

from accounts.store import get_store
from config import Config
from connectors import google, kobo
from connectors.secret import unseal

logger = logging.getLogger("omixa.connectors")
KIND = "connections"
INTEGRATIONS = "integrations"


def rows_to_frame(rows: list[list]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    header = [str(h).strip() or f"Column {i + 1}" for i, h in enumerate(rows[0])]
    width = len(header)
    body = [list(r[:width]) + [""] * (width - len(r)) for r in rows[1:Config.CONNECTOR_MAX_ROWS + 1]]
    return pd.DataFrame(body, columns=header, dtype=object)


def clean_frame(df: pd.DataFrame, settings: dict | None, is_pro: bool) -> tuple[pd.DataFrame, dict]:
    from cleaning.quality_report import generate_report
    from cleaning.rules import DEFAULT_RULES, PRO_RULES, apply_rules
    from cleaning.summary import build_cleaning_summary
    settings = settings or {}
    rules = settings.get("rules")
    rules = list(DEFAULT_RULES) + (["nigeria_pack"] if is_pro else []) if rules is None else list(rules)
    if not is_pro:
        rules = [r for r in rules if r not in PRO_RULES]
    df = df.replace({"": None})
    before = generate_report(df)
    out, log = apply_rules(df.copy(), rules=rules, locked_columns=settings.get("leave_as_is") or None,
                           options=settings.get("options") or None)
    after = generate_report(out)
    summ = build_cleaning_summary(len(df), len(out), len(df.columns), log, before, after)
    return out, summ["quality_comparison"]["plain"]


def frame_to_rows(df: pd.DataFrame) -> list[list[str]]:
    rows = [[str(c) for c in df.columns]]
    for rec in df.itertuples(index=False):
        rows.append(["" if (v is None or (isinstance(v, float) and pd.isna(v)) or str(v) == "<NA>") else str(v) for v in rec])
    return rows


def output_path(uid_hash: str, cid: str) -> str:
    d = os.path.join(os.path.dirname(Config.DB_PATH) if hasattr(Config, "DB_PATH") and Config.DB_PATH else "data", "connector_outputs")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{uid_hash[:24]}_{cid}.csv")


def google_client(uid: str):
    if google.demo():
        return google.DemoGoogle()
    integ = get_store().get_doc(INTEGRATIONS, uid, "google") or {}
    tok = unseal(integ.get("refresh_enc", "")) if integ else None
    if not tok:
        raise google.GoogleError("Connect your Google account first.")
    return google.GoogleClient(tok)


def kobo_client(uid: str):
    integ = get_store().get_doc(INTEGRATIONS, uid, "kobo") or {}
    if integ.get("demo"):
        return kobo.DemoKobo()
    tok = unseal(integ.get("token_enc", "")) if integ else None
    if not tok:
        raise kobo.KoboError("Connect KoboToolbox first.")
    return kobo.KoboClient(integ.get("server"), tok)


def sync_one(uid: str, conn: dict, is_pro: bool, recipe: dict | None = None) -> dict:
    """Runs one sync and returns the updated connection document (also saved). If the same form is already being
    cleaned (the timer and a click at the same moment), the second one leaves it alone."""
    from research.intake import lock
    from research.projects import ProjectError
    try:
        with lock(f"sync:{uid}:{conn['id']}", "busy"):
            return _sync_one(uid, get_store().get_doc(KIND, uid, conn["id"]) or conn, is_pro, recipe)
    except ProjectError:
        return {**conn, "busy": True}


def _sync_one(uid: str, conn: dict, is_pro: bool, recipe: dict | None = None) -> dict:
    from accounts.credits import _h
    store = get_store()
    started = time.time()
    update = {"last_sync_at": started}
    try:
        if conn["provider"] == "google":
            cli = google_client(uid)
            rows = cli.read(conn["source_id"], conn["tab"])
        else:
            cli = kobo_client(uid)
            rows = cli.rows(conn["source_id"])
        df = rows_to_frame(rows)
        n = len(df)
        cleaned, plain = clean_frame(df, (recipe or {}).get("settings"), is_pro)
        out_rows = frame_to_rows(cleaned)
        if conn["provider"] == "google":
            cli.write_clean(conn["source_id"], out_rows)
        else:
            with open(output_path(_h(uid), conn["id"]), "w", encoding="utf-8", newline="") as f:
                cleaned.to_csv(f, index=False)
        prev = conn.get("rows") or 0
        update.update(status="ok", error=None, rows=n, rows_clean=len(cleaned), new_rows=max(0, n - prev) if conn.get("last_sync_at") else n,
                      score_before=plain.get("before"), score_after=plain.get("after"),
                      fixed_total=plain.get("fixed_total"), fixed=[x["text"] for x in plain.get("fixed", [])][:8],
                      left=[{"title": x["title"], "text": x["text"]} for x in plain.get("left", [])][:8],
                      seconds=round(time.time() - started, 1))
        history = (conn.get("history") or [])[-29:] + [{"at": started, "rows": n, "new": update["new_rows"], "after": plain.get("after")}]
        update["history"] = history
    except (google.GoogleError, kobo.KoboError) as exc:
        update.update(status="error", error=str(exc))
    except Exception:
        logger.exception("sync failed for connection %s", conn.get("id"))
        update.update(status="error", error="Something went wrong while cleaning. Omixa will try again.")
    doc = {**conn, **update}
    store.save_doc(KIND, uid, conn["id"], {k: v for k, v in doc.items() if k not in ("id", "created_at", "updated_at")})
    if doc.get("status") == "ok" and doc.get("email_summary") and doc.get("new_rows"):
        _email_summary(uid, doc)
    return store.get_doc(KIND, uid, conn["id"])


def _email_summary(uid: str, doc: dict) -> None:
    try:
        from utils import mailer
        user = get_store().get_user(uid) or {}
        to = user.get("email")
        if not to or not mailer.is_configured():
            return
        left = len(doc.get("left") or [])
        subject = f"{doc['new_rows']} new response{'s' if doc['new_rows'] != 1 else ''} cleaned: {doc['name']}"
        text = (f"Hi {user.get('name') or ''},\n\nOmixa cleaned {doc['new_rows']} new response(s) in “{doc['name']}”.\n"
                f"Data health: {doc.get('score_after')}/100.\n"
                + (f"{left} thing(s) need your attention.\n" if left else "Nothing needs your attention.\n")
                + "\nOpen your connections: https://getomixa.com/connect\n\nOmixa")
        mailer.send_email_in_background(to, subject, text)
    except Exception:
        logger.exception("summary email failed")


def due(conn: dict, now: float | None = None) -> bool:
    now = now or time.time()
    return bool(conn.get("auto")) and now - (conn.get("last_sync_at") or 0) >= Config.CONNECTOR_SYNC_MINUTES * 60


def sync_due(now: float | None = None) -> int:
    """Background job (scripts/sync_connections.py, run every few minutes): sync every connection that is due,
    for owners who are still Pro."""
    from accounts.entitlements import effective
    store = get_store()
    done = 0
    for uid, conn in store.all_docs(KIND):
        if not uid or not due(conn, now):
            continue
        user = store.get_user(uid)
        if not (user and effective(user)["is_pro"]):
            continue
        recipe = store.get_doc("recipes", uid, conn["recipe_id"]) if conn.get("recipe_id") else None
        sync_one(uid, conn, True, recipe)
        done += 1
    return done
