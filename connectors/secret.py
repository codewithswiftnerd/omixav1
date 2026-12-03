"""Encrypt tokens at rest (Fernet). Key: OMIXA_CONNECTOR_KEY, else derived from SECRET_KEY."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from config import Config


def _fernet() -> Fernet:
    raw = Config.CONNECTOR_KEY.encode() if Config.CONNECTOR_KEY else hashlib.sha256(("omixa-connectors:" + Config.SECRET_KEY).encode()).digest()
    key = raw if Config.CONNECTOR_KEY else base64.urlsafe_b64encode(raw)
    return Fernet(key)


def seal(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def unseal(token: str) -> str | None:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError, AttributeError):
        return None
