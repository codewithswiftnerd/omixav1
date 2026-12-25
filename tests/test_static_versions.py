"""Script and style links change when the file changes, so a deploy never leaves people on an old copy."""
import hashlib
import re


def test_page_links_carry_the_file_fingerprint(client, app):
    html = client.get("/research/abc").get_data(as_text=True)
    links = re.findall(r'(?:src|href)="(/static/[^"]+\.(?:js|css)[^"]*)"', html)
    assert links and all("?v=" in u for u in links)
    u = next(u for u in links if "research-project.js" in u)
    path, v = u.split("?v=")
    assert hashlib.sha256(open(app.root_path + path, "rb").read()).hexdigest().startswith(v) and len(v) == 10
    assert client.get(u).status_code == 200


def test_a_missing_file_has_no_fingerprint(app):
    with app.test_request_context():
        from flask import url_for
        assert url_for("static", filename="nope.js") == "/static/nope.js"
