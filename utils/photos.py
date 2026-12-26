"""Homepage photos of people.

Each one is a free photo on Unsplash (their licence allows commercial use, no payment, no credit needed). The server
fetches it once, keeps a copy in the temp folder and serves it from Omixa's own address, so visitors' browsers never
contact Unsplash. Only the addresses below are ever fetched.

To use your own photo: save it as static/img/people/<name>.jpg (hero, results or forms). It wins over the one here.
"""
from __future__ import annotations

import logging
import os
import tempfile
import time

import requests

from config import Config

logger = logging.getLogger(__name__)
_CROP = "?fm=jpg&q=78&fit=crop&crop=faces&w=1100&h="
PHOTOS = {
    # Oluwaseyi Akinlolu, unsplash.com/photos/dPQBwZ6d-NU
    "hero": "https://images.unsplash.com/photo-1759852692971-a2abc6799cbd" + _CROP + "1200",
    # Micheal Ogungbe, unsplash.com/photos/7PxveE1Kh5M
    "results": "https://images.unsplash.com/photo-1684337273666-1ec3215c76e8" + _CROP + "1100",
    # David Olubaji, unsplash.com/photos/wT-xJyLHcNA (Lekki, Lagos)
    "forms": "https://images.unsplash.com/photo-1544813813-2c73bec209ca" + _CROP + "1100",
}
OWN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "img", "people")
MAX = 3 * 1024 * 1024
_failed: dict[str, float] = {}


def path(name: str) -> str | None:
    """A file on this server holding the photo, or None when it can't be had right now."""
    if name not in PHOTOS:
        return None
    own = os.path.join(OWN, name + ".jpg")
    if os.path.isfile(own):
        return own
    folder = os.path.join(tempfile.gettempdir(), "omixa-photos")
    kept = os.path.join(folder, name + ".jpg")
    if os.path.isfile(kept):
        return kept
    if time.time() - _failed.get(name, 0) < 60:            # don't keep every visitor waiting on a site that's down
        return None
    _failed[name] = time.time()                            # one attempt at a time; cleared when it works
    try:
        r = requests.get(PHOTOS[name], timeout=10, allow_redirects=False, headers={"User-Agent": "Omixa/1.0 (https://getomixa.com)"})
        if r.status_code != 200 or not r.content.startswith(b"\xff\xd8") or len(r.content) > MAX:
            raise ValueError(f"status {r.status_code}, {len(r.content)} bytes")
        os.makedirs(folder, exist_ok=True)
        fd, part = tempfile.mkstemp(dir=folder)
        with os.fdopen(fd, "wb") as f:
            f.write(r.content)
        os.replace(part, kept)
        _failed.pop(name, None)
        return kept
    except Exception as exc:
        logger.warning("photos: %s didn't load (%s)", name, exc if isinstance(exc, ValueError) else type(exc).__name__)
        return None
