"""Load the cleaned copy of a job (local temp folder or object storage) as a DataFrame of text values."""
from __future__ import annotations

import os
import tempfile
from typing import Optional

import pandas as pd

import db as metadata_db
import storage as object_storage
from utils.file_handler import job_dir_path


class NotReady(Exception):
    pass


def cleaned_path(job_id: str) -> Optional[str]:
    d = job_dir_path(job_id)
    if d and os.path.isdir(d):
        for name in os.listdir(d):
            if name.startswith("cleaned."):
                return os.path.join(d, name)
    return None


def load_cleaned(job_id: str) -> pd.DataFrame:
    path = cleaned_path(job_id)
    tmp = None
    if not path and object_storage.is_remote():
        job = metadata_db.get_job(job_id) or {}
        ext = job.get("cleaned_ext")
        if ext:
            key = object_storage.cleaned_key(job_id, ext)
            st = object_storage.get_storage()
            if st.exists(key):
                fd, tmp = tempfile.mkstemp(suffix="." + ext)
                os.close(fd)
                st.get_to_path(key, tmp)
                path = tmp
    if not path:
        raise NotReady("Clean the file first. The cleaned copy is kept for up to 30 minutes after upload.")
    try:
        return read_any(path)
    finally:
        if tmp:
            os.unlink(tmp)


def read_any(path: str) -> pd.DataFrame:
    ext = path.rsplit(".", 1)[-1].lower()
    if ext == "csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False, encoding_errors="replace")
    return pd.read_excel(path, dtype=str, keep_default_na=False)


def cleaned_bytes(job_id: str) -> bytes:
    path = cleaned_path(job_id)
    if path:
        with open(path, "rb") as f:
            return f.read()
    if object_storage.is_remote():
        job = metadata_db.get_job(job_id) or {}
        ext = job.get("cleaned_ext")
        if ext:
            fd, tmp = tempfile.mkstemp(suffix="." + ext)
            os.close(fd)
            try:
                object_storage.get_storage().get_to_path(object_storage.cleaned_key(job_id, ext), tmp)
                with open(tmp, "rb") as f:
                    return f.read()
            finally:
                os.unlink(tmp)
    raise NotReady("Clean the file first.")
