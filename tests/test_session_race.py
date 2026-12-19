"""A request that was already in flight when someone signed in must not write the old cookie back."""
import accounts.auth as auth_mod
import accounts.store as store_mod
from app import create_app


def test_unchanged_session_sends_no_cookie_so_it_cannot_undo_a_sign_in():
    store_mod.set_store_for_tests(store_mod.MemoryStore())
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title()})
    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()
    first = c.get("/api/credits/")                       # first visit: gets its session id
    assert "omixa_session" in (first.headers.get("Set-Cookie") or "")
    again = c.get("/api/credits/")                       # nothing changed: no cookie rewrite
    assert "omixa_session" not in (again.headers.get("Set-Cookie") or "")
    # simulate the race: a stale request replays the signed-out cookie AFTER sign-in
    stale_cookie = c.get_cookie("omixa_session").value
    assert c.post("/api/auth/session", json={"idToken": "ada"}).status_code == 200
    stale = app.test_client()
    stale.set_cookie("omixa_session", stale_cookie)
    r = stale.get("/api/credits/")
    assert "omixa_session" not in (r.headers.get("Set-Cookie") or "")   # so it can't overwrite the browser's new cookie
    assert c.get("/api/auth/me").get_json()["user"]["uid"] == "ada"
