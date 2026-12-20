"""Google Drive storage for files that must last: research datasets and deliverables, Academy materials and
assignment files (keys under research/...). Free with a Google account's own storage (15 GB, shared with Gmail).

Why a real Google account and not a service account: Google no longer gives service accounts their own Drive
storage. A Super Admin connects Omixa's Google account once in the admin dashboard (System > File storage);
the refresh token is kept encrypted (connectors/secret.py) in Firestore settings/storage.

Permission: drive.file only. Omixa can see and change only the files it created itself, in one folder,
"Omixa storage (do not delete)". Nothing else in the Drive is visible to Omixa.

Temporary cleaning jobs never go to Drive: they stay on the server's disk (or S3) and expire as before.
If Drive isn't connected, durable files fall back to the normal storage backend.
"""
from __future__ import annotations

import io
import json
import logging
import threading
import time
from typing import BinaryIO, Optional

import requests

from config import Config

logger = logging.getLogger(__name__)
API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
COLL, DOC = "settings", "storage"
FOLDER_NAME = "Omixa storage (do not delete)"
TIMEOUT = 60
_cache = {"at": 0.0, "doc": None, "client": None}
_lock = threading.Lock()


class DriveError(RuntimeError):
    pass


def _store():
    from accounts.store import get_store
    return get_store()


def settings() -> dict:
    now = time.time()
    if _cache["doc"] is not None and now - _cache["at"] < 30:
        return _cache["doc"]
    try:
        doc = _store().rec_get(COLL, DOC) or {}
    except Exception:
        doc = _cache["doc"] or {}
    _cache.update(at=now, doc=doc)
    return doc


def clear_cache() -> None:
    _cache.update(at=0.0, doc=None, client=None)


def connected() -> bool:
    d = settings()
    return bool(d.get("provider") == "gdrive" and d.get("refresh_enc") and d.get("folder_id"))


class _Token:
    """Access token from the stored refresh token (same Google OAuth client as the Google Forms connector)."""

    def __init__(self, refresh_token: str, http=None):
        self.refresh_token, self._access, self._exp, self.http = refresh_token, None, 0.0, http or requests

    def get(self) -> str:
        with _lock:
            if self._access and time.time() < self._exp - 60:
                return self._access
            r = self.http.post("https://oauth2.googleapis.com/token", data={
                "client_id": Config.GOOGLE_CLIENT_ID, "client_secret": Config.GOOGLE_CLIENT_SECRET,
                "refresh_token": self.refresh_token, "grant_type": "refresh_token"}, timeout=20)
            if r.status_code != 200:
                raise DriveError("Google Drive access was removed. A Super Admin needs to connect it again.")
            j = r.json()
            self._access, self._exp = j["access_token"], time.time() + int(j.get("expires_in", 3600))
            return self._access


class DriveStorage:
    name = "gdrive"

    def __init__(self, refresh_token: str, folder_id: str, http=None):
        http = http or requests
        self.token, self.folder, self.http = _Token(refresh_token, http), folder_id, http

    def _h(self, extra: Optional[dict] = None) -> dict:
        return {"Authorization": f"Bearer {self.token.get()}", **(extra or {})}

    def _find(self, key: str) -> Optional[str]:
        from storage import check_key
        check_key(key)
        q = (f"appProperties has {{ key='omixa_key' and value='{key}' }} and '{self.folder}' in parents and trashed=false")
        r = self.http.get(f"{API}/files", params={"q": q, "fields": "files(id)", "pageSize": 1, "spaces": "drive"},
                          headers=self._h(), timeout=TIMEOUT)
        if r.status_code != 200:
            raise DriveError(f"Google Drive search failed ({r.status_code})")
        files = r.json().get("files") or []
        return files[0]["id"] if files else None

    def put_fileobj(self, key: str, fileobj: BinaryIO, content_type: str = "application/octet-stream") -> int:
        from storage import check_key
        check_key(key)
        data = fileobj.read()
        old = self._find(key)
        meta = {"name": key.replace("/", "__"), "parents": [self.folder], "appProperties": {"omixa_key": key}}
        # resumable upload: works for any size up to the 25 MB Omixa allows
        start = self.http.post(f"{UPLOAD}?uploadType=resumable", data=json.dumps(meta),
                               headers=self._h({"Content-Type": "application/json; charset=UTF-8",
                                                "X-Upload-Content-Type": content_type, "X-Upload-Content-Length": str(len(data))}),
                               timeout=TIMEOUT)
        if start.status_code != 200 or not start.headers.get("Location"):
            raise DriveError(f"Google Drive upload could not start ({start.status_code})")
        up = self.http.put(start.headers["Location"], data=data, headers={"Content-Type": content_type}, timeout=TIMEOUT * 2)
        if up.status_code not in (200, 201):
            raise DriveError(f"Google Drive upload failed ({up.status_code})")
        if old:
            self._delete_id(old)
        return len(data)

    def get_to_path(self, key: str, dest: str) -> None:
        fid = self._find(key)
        if not fid:
            from storage import StorageError
            raise StorageError("object not found")
        r = self.http.get(f"{API}/files/{fid}", params={"alt": "media"}, headers=self._h(), timeout=TIMEOUT * 2, stream=True)
        if r.status_code != 200:
            raise DriveError(f"Google Drive download failed ({r.status_code})")
        with open(dest, "wb") as out:
            for chunk in r.iter_content(1024 * 1024):
                out.write(chunk)

    def exists(self, key: str) -> bool:
        return self._find(key) is not None

    def _delete_id(self, fid: str) -> None:
        r = self.http.delete(f"{API}/files/{fid}", headers=self._h(), timeout=TIMEOUT)
        if r.status_code not in (200, 204, 404):
            logger.warning("Google Drive delete failed (%s)", r.status_code)

    def delete(self, key: str) -> None:
        fid = self._find(key)
        if fid:
            self._delete_id(fid)

    def presigned_get(self, key: str, filename: str, ttl: int | None = None):
        return None

    def usage(self) -> dict:
        r = self.http.get(f"{API}/about", params={"fields": "storageQuota,user(emailAddress)"}, headers=self._h(), timeout=TIMEOUT)
        if r.status_code != 200:
            raise DriveError(f"Google Drive check failed ({r.status_code})")
        q = r.json().get("storageQuota") or {}
        return {"used": int(q.get("usage") or 0), "limit": int(q["limit"]) if q.get("limit") else None,
                "email": (r.json().get("user") or {}).get("emailAddress")}


def client() -> Optional[DriveStorage]:
    if not connected():
        return None
    if _cache["client"] is None:
        from connectors.secret import unseal
        d = settings()
        tok = unseal(d["refresh_enc"])
        if not tok:
            logger.error("Google Drive storage token can't be read (was OMIXA_SECRET_KEY changed?)")
            return None
        _cache["client"] = DriveStorage(tok, d["folder_id"])
    return _cache["client"]


def connect(actor: str, refresh_token: str, email: Optional[str], http=None) -> dict:
    """After Google sign-in: create (or reuse) the Omixa folder and store the encrypted token."""
    from connectors.secret import seal
    http = http or requests
    tmp = DriveStorage(refresh_token, "root", http)
    h = tmp._h({"Content-Type": "application/json"})
    q = f"name='{FOLDER_NAME}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
    r = http.get(f"{API}/files", params={"q": q, "fields": "files(id)", "pageSize": 1}, headers=h, timeout=TIMEOUT)
    found = (r.json().get("files") or []) if r.status_code == 200 else []
    if found:
        folder = found[0]["id"]
    else:
        c = http.post(f"{API}/files", data=json.dumps({"name": FOLDER_NAME, "mimeType": "application/vnd.google-apps.folder"}),
                      headers=h, timeout=TIMEOUT)
        if c.status_code != 200:
            raise DriveError("Couldn't create the Omixa folder in Google Drive.")
        folder = c.json()["id"]
    doc = _store().rec_put(COLL, DOC, {"provider": "gdrive", "refresh_enc": seal(refresh_token), "folder_id": folder,
                                       "email": email, "connected_by": actor, "connected_at": time.time()})
    clear_cache()
    try:
        import db as metadata_db
        metadata_db.audit(actor, "storage.drive_connected", None, meta={"email": email})
    except Exception:
        pass
    return doc


def disconnect(actor: str) -> None:
    _store().rec_put(COLL, DOC, {"provider": None, "refresh_enc": None, "folder_id": None, "email": None}, merge=False)
    clear_cache()
    try:
        import db as metadata_db
        metadata_db.audit(actor, "storage.drive_disconnected", None)
    except Exception:
        pass


def status() -> dict:
    d = settings()
    out = {"connected": connected(), "email": d.get("email"), "connected_at": d.get("connected_at"),
           "google_ready": bool(Config.GOOGLE_CLIENT_ID and Config.GOOGLE_CLIENT_SECRET)}
    if out["connected"]:
        try:
            out.update(usage=client().usage())
        except Exception as exc:
            out["problem"] = str(exc) if isinstance(exc, DriveError) else "Google Drive didn't answer."
    return out
