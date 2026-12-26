"""Homepage photos: fetched once from a fixed list, served from Omixa, with a stand-in when they can't be had."""
import pytest

from utils import photos


@pytest.fixture()
def web(monkeypatch, tmp_path):
    from app import create_app
    got = []

    class R:
        status_code, content = 200, b"\xff\xd8 photo"
    def get(url, **k):
        got.append(url)
        return R()
    monkeypatch.setattr(photos.requests, "get", get)
    monkeypatch.setattr(photos.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(photos, "OWN", str(tmp_path / "own"))
    monkeypatch.setattr(photos, "_failed", {})
    return create_app().test_client(), got, R, tmp_path


def test_photo_is_fetched_once_and_kept(web):
    c, got, _, tmp = web
    for _ in range(3):
        r = c.get("/photos/hero.jpg")
        assert r.status_code == 200 and r.mimetype == "image/jpeg" and r.data == b"\xff\xd8 photo"
    assert len(got) == 1 and got[0].startswith("https://images.unsplash.com/")
    assert c.get("/photos/other.jpg").status_code == 404 and len(got) == 1
    (tmp / "own").mkdir()
    (tmp / "own" / "hero.jpg").write_bytes(b"\xff\xd8 mine")
    assert c.get("/photos/hero.jpg").data == b"\xff\xd8 mine"


def test_stand_in_when_the_photo_cannot_be_had(web):
    c, got, R, _ = web
    R.content = b"<html>blocked"
    for _ in range(3):
        r = c.get("/photos/results.jpg")
        assert r.status_code == 302 and r.headers["Location"].endswith("thesis.webp") and r.headers["Cache-Control"] == "no-store"
    assert len(got) == 1                                        # not tried again for a minute
    assert c.get("/static/img/showcase/thesis.webp").status_code == 200


def test_home_still_says_it_cleans_spreadsheets(web):
    """The headline is about the whole project, so the first paragraph and the page title carry the cleaning side for search engines."""
    html = web[0].get("/").get_data(as_text=True)
    lead = html.split('class="lead">')[1].split("</p>")[0]
    assert "CSV or Excel" in lead and "Data Cleaning</title>" in html
    assert html.count('src="/photos/') == 3
