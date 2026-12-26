"""The public pages describe the same product, and every sign-in page shares one design."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def client():
    from app import create_app
    return create_app().test_client()


def _words(client, path):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", client.get(path).get_data(as_text=True)))


def test_no_page_calls_omixa_only_a_file_cleaner(client):
    from utils import email_templates
    pages = [_words(client, p) for p in ("/", "/about", "/privacy", "/pricing", "/contact", "/login")] + [email_templates.welcome("Ada")[1]]
    for t in pages:
        assert "data-cleaning and data-quality tool" not in t and "Omixa cleans CSV and Excel files" not in t
    for t in pages[:4] + pages[-1:]:
        assert "questionnaire" in t.lower() and "research" in t.lower()


def test_privacy_covers_what_is_really_kept(client):
    t = _words(client, "/privacy")
    for part in ("Research projects", "Questionnaires and the people who answer them", "Google Forms", "until you delete them", "Crossref", "numbers only"):
        assert part in t


def test_about_works_without_scripts_and_has_its_picture(client):
    html = client.get("/about").get_data(as_text=True)
    assert "img/people/about.webp" in html and client.get("/static/img/people/about.webp").status_code == 200
    assert html.count('role="tabpanel"') == html.count('role="tab"') == 5


def test_every_sign_in_page_uses_the_same_design(client):
    for path in ("/login", "/admin/login", "/join/none"):
        html = client.get(path).get_data(as_text=True)
        assert 'class="si-side"' in html and "css/auth.css" in html, path
    gate = (ROOT / "templates/access_gate.html").read_text()
    assert "side(" in gate and "css/auth.css" in gate
    login = client.get("/login").get_data(as_text=True)
    for i in ("authForm", "displayName", "email", "password", "submitBtn", "googleBtn", "switchLink", "resetLink", "loginMsg", "fb-config"):
        assert f'id="{i}"' in login                                   # js/login.js needs every one


def test_locked_page_can_load_everything_it_asks_for():
    from utils import access_gate
    html = (ROOT / "templates/access_gate.html").read_text() + (ROOT / "templates/_sign.html").read_text()
    asked = set(re.findall(r"/static/[\w./-]+", html)) | {"/static/" + f for f in re.findall(r"filename='([^']+)'", html)}
    assert asked <= access_gate.GATE_STATIC_PATHS
