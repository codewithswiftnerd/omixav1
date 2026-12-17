"""OMIXA_ADMIN_PASSWORD: the admin password set directly on the host, as a simpler alternative to the hash."""
import pytest

from config import Config


@pytest.fixture
def client():
    from app import app
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def _login(client, user, pw):
    page = client.get("/admin/login")
    import re
    m = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
    data = {"username": user, "password": pw}
    if m:
        data["csrf_token"] = m.group(1).decode()
    return client.post("/admin/login", data=data, follow_redirects=False)


def test_plain_password_wins_over_an_old_hash(client, monkeypatch):
    monkeypatch.setattr(Config, "ADMIN_PASSWORD", "a-new-plain-password")
    r = _login(client, "admin", "a-new-plain-password")
    assert r.status_code in (302, 303)
    r = client.get("/admin/")
    assert r.status_code == 200


def test_plain_password_rejects_the_wrong_one(client, monkeypatch):
    monkeypatch.setattr(Config, "ADMIN_PASSWORD", "a-new-plain-password")
    from tests.conftest import TEST_ADMIN_PASSWORD
    r = _login(client, "admin", TEST_ADMIN_PASSWORD)    # the old hashed one no longer works
    assert r.status_code not in (302, 303)


def test_username_with_stray_spaces_still_matches(client, monkeypatch):
    monkeypatch.setattr(Config, "ADMIN_PASSWORD", "a-new-plain-password")
    r = _login(client, "  admin ", "a-new-plain-password")
    assert r.status_code in (302, 303)
