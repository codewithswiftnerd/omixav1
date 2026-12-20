"""Files kept for research projects and expert-help requests: datasets, briefs and deliverables.

Stored under research/<container id>/<file id>.<ext>. Unlike cleaning jobs these are NOT temporary: they stay
until the owner deletes them. Where they go:
  1. Google Drive, once a Super Admin connects it (storage/gdrive.py): free, survives redeploys;
  2. otherwise the normal storage backend (S3 if configured, else the server's disk, which a Railway redeploy wipes).
Reads try Drive first and fall back, so files saved before Drive was connected still open.
"""
from __future__ import annotations

import io
import os
import secrets
import tempfile

import storage

EXT_OK = {"csv", "xlsx", "xls", "pdf", "docx", "doc", "zip", "sav", "txt", "pptx", "png", "jpg"}
MIME = {"csv": "text/csv", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "xls": "application/vnd.ms-excel", "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "doc": "application/msword",
        "zip": "application/zip", "sav": "application/x-spss-sav", "txt": "text/plain",
        "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation", "png": "image/png", "jpg": "image/jpeg"}
MAX_BYTES = 25 * 1024 * 1024


def new_id() -> str:
    return secrets.token_hex(8)


def key(container: str, fid: str, ext: str) -> str:
    return storage.check_key(f"research/{container}/{fid}.{ext}")


def ext_of(name: str) -> str:
    e = (name or "").rsplit(".", 1)[-1].lower() if "." in (name or "") else ""
    return "jpg" if e == "jpeg" else e


def _backends():
    from storage import gdrive
    drive = gdrive.client()
    return [b for b in (drive, storage.get_storage()) if b is not None]


def put(container: str, ext: str, data: bytes) -> str:
    if ext not in EXT_OK:
        raise ValueError("That file type isn't accepted.")
    if len(data) > MAX_BYTES:
        raise ValueError("Files can be up to 25 MB.")
    fid = new_id()
    _backends()[0].put_fileobj(key(container, fid, ext), io.BytesIO(data), MIME.get(ext, "application/octet-stream"))
    return fid


def get(container: str, fid: str, ext: str) -> bytes:
    fd, path = tempfile.mkstemp()
    os.close(fd)
    last = None
    try:
        for b in _backends():
            try:
                b.get_to_path(key(container, fid, ext), path)
                with open(path, "rb") as f:
                    return f.read()
            except Exception as exc:     # not in this backend: try the next one
                last = exc
        raise last or storage.StorageError("object not found")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def delete(container: str, fid: str, ext: str) -> None:
    for b in _backends():
        try:
            b.delete(key(container, fid, ext))
        except Exception:
            pass
