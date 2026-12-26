"""Homepage: our own pictures when they're there, the product otherwise, and nothing loaded from other sites."""
import pytest

from routes import pages


@pytest.fixture()
def client():
    from app import create_app
    return create_app().test_client()


def test_pictures(client, monkeypatch, tmp_path):
    folder = tmp_path / "static" / "img" / "people"
    folder.mkdir(parents=True)
    monkeypatch.setattr(pages, "BASE_DIR", str(tmp_path))
    html = client.get("/").get_data(as_text=True)
    assert html.count("person-product") == 3 and "img/showcase/thesis.webp" in html and "unsplash" not in html
    (folder / "results.png").write_bytes(b"x")
    html = client.get("/").get_data(as_text=True)
    assert "img/people/results.png" in html and html.count("person-product") == 2


def test_font_comes_from_omixa(client):
    html = client.get("/").get_data(as_text=True)
    assert "fonts.googleapis" not in html and "css/fonts.css" in html
    css = client.get("/static/css/fonts.css").get_data(as_text=True)
    assert "Urbanist" in css and client.get("/static/fonts/urbanist-latin-wght-normal.woff2").status_code == 200


def test_home_still_says_it_cleans_spreadsheets(client):
    """The headline is about the whole project, so the first paragraph and the title carry the cleaning side for search engines."""
    html = client.get("/").get_data(as_text=True)
    assert "CSV or Excel" in html.split('class="lead">')[1].split("</p>")[0] and "Data Cleaning</title>" in html
