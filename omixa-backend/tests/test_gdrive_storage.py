"""Google Drive storage for lasting files, against a simulated Drive API (no network)."""
import json
import re

import pytest

import accounts.store as store_mod
from config import Config
from research import files
from storage import gdrive


class Resp:
    def __init__(self, status=200, body=None, headers=None, content=b""):
        self.status_code, self._body, self.headers, self.content = status, body or {}, headers or {}, content

    def json(self):
        return self._body

    def iter_content(self, n):
        yield self.content


class FakeDrive:
    """Just enough of Google's token, files, upload and about endpoints."""
    def __init__(self):
        self.files, self.pending, self.tokens, self.n = {}, {}, 0, 0

    def post(self, url, data=None, headers=None, timeout=None, **kw):
        if url.endswith("/token"):
            self.tokens += 1
            return Resp(body={"access_token": "at", "expires_in": 3600})
        if "uploadType=resumable" in url:
            meta = json.loads(data)
            self.n += 1
            sid = f"s{self.n}"
            self.pending[sid] = meta
            return Resp(headers={"Location": f"https://upload/{sid}"})
        if url.endswith("/files"):            # folder create
            self.n += 1
            fid = f"folder{self.n}"
            self.files[fid] = {"meta": json.loads(data), "data": b""}
            return Resp(body={"id": fid})
        raise AssertionError(url)

    def put(self, url, data=None, headers=None, timeout=None):
        sid = url.rsplit("/", 1)[-1]
        meta = self.pending.pop(sid)
        self.n += 1
        self.files[f"f{self.n}"] = {"meta": meta, "data": data}
        return Resp(body={"id": f"f{self.n}"})

    def get(self, url, params=None, headers=None, timeout=None, stream=False):
        assert headers["Authorization"] == "Bearer at"
        if url.endswith("/files"):
            q = params["q"]
            m = re.search(r"value='([^']+)'", q)
            if m:
                hits = [k for k, f in self.files.items() if (f["meta"].get("appProperties") or {}).get("omixa_key") == m.group(1)]
            else:
                hits = [k for k, f in self.files.items() if f["meta"].get("mimeType", "").endswith("folder")]
            return Resp(body={"files": [{"id": h} for h in hits[:1]]})
        if url.endswith("/about"):
            return Resp(body={"storageQuota": {"usage": "1000", "limit": "15000000000"}, "user": {"emailAddress": "omixa@gmail.com"}})
        fid = url.rsplit("/", 1)[-1]
        if fid not in self.files:
            return Resp(404)
        return Resp(content=self.files[fid]["data"])

    def delete(self, url, headers=None, timeout=None):
        self.files.pop(url.rsplit("/", 1)[-1], None)
        return Resp(204)


@pytest.fixture
def drive(monkeypatch, tmp_path):
    monkeypatch.setattr(Config, "TEMP_DIR", str(tmp_path))
    monkeypatch.setattr(Config, "GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setattr(Config, "GOOGLE_CLIENT_SECRET", "secret")
    store_mod.set_store_for_tests(store_mod.MemoryStore())
    gdrive.clear_cache()
    fake = FakeDrive()
    monkeypatch.setattr(gdrive, "requests", fake)
    yield fake
    gdrive.clear_cache()


def test_without_drive_files_use_the_normal_backend(drive):
    fid = files.put("0123456789abcdef", "csv", b"a,b\n1,2\n")
    assert files.get("0123456789abcdef", fid, "csv") == b"a,b\n1,2\n" and not drive.files


def test_connect_then_files_live_in_drive_and_old_files_still_open(drive):
    old = files.put("0123456789abcdef", "csv", b"saved before Drive")
    gdrive.connect("operator", "rt", "omixa@gmail.com", http=drive)
    doc = store_mod.get_store().rec_get("settings", "storage")
    assert doc["folder_id"].startswith("folder") and "rt" not in json.dumps(doc)          # token encrypted at rest
    new = files.put("0123456789abcdef", "pdf", b"%PDF report")
    stored = [f for f in drive.files.values() if f["meta"].get("appProperties")]
    assert len(stored) == 1 and stored[0]["meta"]["parents"] == [doc["folder_id"]]
    assert files.get("0123456789abcdef", new, "pdf") == b"%PDF report"
    assert files.get("0123456789abcdef", old, "csv") == b"saved before Drive"              # falls back
    files.delete("0123456789abcdef", new, "pdf")
    assert not [f for f in drive.files.values() if f["meta"].get("appProperties")]
    st = gdrive.status()
    assert st["connected"] and st["usage"]["email"] == "omixa@gmail.com"
    gdrive.disconnect("operator")
    assert not gdrive.connected()


def test_bad_keys_never_reach_drive(drive):
    gdrive.connect("operator", "rt", None, http=drive)
    from storage import StorageError
    with pytest.raises(StorageError):
        gdrive.client().exists("research/../../etc")


def test_storage_callback_needs_super_admin_and_matching_state(drive):
    from app import create_app
    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()
    r = c.get("/api/connect/google/callback?state=st_forged&code=x")
    assert r.status_code == 302 and "/admin" in r.headers["Location"] and not gdrive.connected()
