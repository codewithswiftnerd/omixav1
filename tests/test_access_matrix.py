"""Every new private endpoint refuses someone who isn't signed in (or isn't staff). Public ones are listed on purpose."""
import re

import accounts.store as store_mod
from app import create_app

PREFIXES = ("/api/research", "/api/institution", "/api/academy", "/api/overview", "/api/notifications",
            "/admin/api/research", "/admin/api/academy", "/admin/api/institutions", "/admin/api/plans", "/admin/api/storage",
            "/admin/api/users", "/admin/storage")
PUBLIC = {  # anyone may read these
    ("GET", "/api/academy/"), ("GET", "/api/academy/courses/<cid>"), ("GET", "/api/academy/certificates/<cert_id>"),
    ("GET", "/api/academy/certificates/<cert_id>.pdf"), ("GET", "/api/institution/join/<code>"),
    ("GET", "/api/academy/courses/<cid>/lessons/<lid>/file"),
}


def test_private_endpoints_refuse_anonymous_visitors():
    store_mod.set_store_for_tests(store_mod.MemoryStore())
    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()
    checked = 0
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith(PREFIXES):
            continue
        url = re.sub(r"<[^>]+>", "0123456789abcdef", rule.rule)
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            if (method, rule.rule) in PUBLIC:
                continue
            r = c.open(url, method=method, json={})
            assert r.status_code in (302, 400, 401, 403, 404), (method, rule.rule, r.status_code)
            assert r.status_code != 200, (method, rule.rule)
            checked += 1
    assert checked > 60


def test_signed_in_people_without_a_staff_role_get_nothing_from_admin():
    import accounts.auth as auth_mod
    store_mod.set_store_for_tests(store_mod.MemoryStore())
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title(), "email_verified": True})
    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()
    assert c.post("/api/auth/session", json={"idToken": "student"}).status_code == 200
    n = 0
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/admin/api/"):
            continue
        url = re.sub(r"<[^>]+>", "0123456789abcdef", rule.rule)
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            r = c.open(url, method=method, json={})
            assert r.status_code in (401, 403), (method, rule.rule, r.status_code)
            n += 1
    assert n > 40
