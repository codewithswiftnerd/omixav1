"""Omixa Institutions: staff set-up, invites, roles, seats giving Pro, counts-only dashboards and isolation."""
import time

import pytest

import accounts.auth as auth_mod
import accounts.store as store_mod
from accounts import institutions as inst
from accounts.entitlements import effective
from app import create_app

DAY = 86400


@pytest.fixture
def env():
    store = store_mod.MemoryStore()
    store_mod.set_store_for_tests(store)
    auth_mod.set_verifier_for_tests(lambda t: {"uid": t, "email": f"{t}@example.com", "name": t.title(), "email_verified": True})
    app = create_app()
    app.config["TESTING"] = True
    return app, store


def _c(app, uid):
    c = app.test_client()
    assert c.post("/api/auth/session", json={"idToken": uid}).status_code == 200
    return c


def _uniport(app, store, seats=3):
    a = _c(app, "registrar")
    u = inst.create("operator", "University of Port Harcourt", "UniPort", ["uniport.edu.ng"], "pilot", seats, time.time() + 90 * DAY)
    inst.add_admin("operator", u["id"], "registrar@example.com")
    return u, a


def test_staff_setup_and_first_admin(env):
    app, store = env
    u, a = _uniport(app, store)
    d = a.get("/api/institution/").get_json()
    assert d["member"]["role"] == "inst_admin" and d["institution"]["name"] == "University of Port Harcourt"
    assert effective(store.get_user("registrar"))["plan"] == "pro_institution"     # admins take a seat too
    with pytest.raises(inst.InstError):
        inst.create("operator", "University of Port Harcourt")                    # no duplicates
    with pytest.raises(inst.InstError):
        inst.add_admin("operator", u["id"], "nobody@example.com")                 # must have signed in once


def test_units_invites_roles_and_seats(env):
    app, store = env
    u, a = _uniport(app, store, seats=3)
    iid = u["id"]
    fac = a.post(f"/api/institution/{iid}/units", json={"kind": "faculty", "name": "Basic Medical Sciences"}).get_json()["unit"]
    dep = a.post(f"/api/institution/{iid}/units", json={"kind": "department", "name": "Biochemistry", "parent": fac["id"]}).get_json()["unit"]
    assert a.post(f"/api/institution/{iid}/units", json={"kind": "department", "name": "X", "parent": "nope"}).status_code == 400
    # lecturer invite (admin only), then the lecturer invites students to their own department
    lec_link = a.post(f"/api/institution/{iid}/invites", json={"role": "lecturer", "unit": dep["id"]}).get_json()["invite"]["code"]
    lec = _c(app, "drokafor")
    assert lec.get(f"/api/institution/join/{lec_link}").get_json()["role"] == "lecturer"
    assert lec.post(f"/api/institution/join/{lec_link}").status_code == 201
    assert lec.post(f"/api/institution/{iid}/invites", json={"role": "inst_admin"}).status_code == 403
    st_code = lec.post(f"/api/institution/{iid}/invites", json={"role": "student", "uses": 5}).get_json()["invite"]["code"]
    for name in ("ada", "bola"):
        assert _c(app, name).post(f"/api/institution/join/{st_code}").status_code == 201
    # 3 seats: registrar, lecturer, ada. bola joined without a seat
    assert inst.seats_used(iid) == 3
    assert effective(store.get_user("ada"))["is_pro"] and not effective(store.get_user("bola"))["is_pro"]
    assert inst.membership("ada", iid)["unit"] == dep["id"]                          # lecturer's department
    # admin moves a seat from ada to bola
    assert a.post(f"/api/institution/{iid}/members/bola", json={"seat": True}).status_code == 409
    a.post(f"/api/institution/{iid}/members/ada", json={"seat": False})
    assert a.post(f"/api/institution/{iid}/members/bola", json={"seat": True}).status_code == 200
    assert effective(store.get_user("bola"))["is_pro"] and not effective(store.get_user("ada"))["is_pro"]
    # lecturers can't hand out seats or change roles
    assert lec.post(f"/api/institution/{iid}/members/ada", json={"seat": True}).status_code == 403
    assert lec.post(f"/api/institution/{iid}/members/ada", json={"role": "inst_admin"}).status_code == 403
    # supervisor assignment
    sup_code = a.post(f"/api/institution/{iid}/invites", json={"role": "supervisor"}).get_json()["invite"]["code"]
    sup = _c(app, "profeze")
    sup.post(f"/api/institution/join/{sup_code}")
    assert lec.post(f"/api/institution/{iid}/members/ada", json={"supervisor": "profeze"}).status_code == 200
    seen = {m["uid"] for m in sup.get(f"/api/institution/{iid}/members").get_json()["members"]}
    assert seen == {"profeze", "ada"}
    # students can't list members
    assert _c(app, "ada").get(f"/api/institution/{iid}/members").status_code == 403


def test_counts_only_and_isolation(env):
    app, store = env
    u, a = _uniport(app, store)
    code = a.post(f"/api/institution/{u['id']}/invites", json={"role": "student"}).get_json()["invite"]["code"]
    ada = _c(app, "ada")
    ada.post(f"/api/institution/join/{code}")
    q = ada.post("/api/questionnaires/", json={"title": "Private survey"}).get_json()["questionnaire"]
    d = a.get("/api/institution/").get_json()
    assert d["usage"]["ada"]["questionnaires"] == 1
    assert "Private survey" not in str(d)                                            # never content
    # a second university can't see or touch UniPort
    rsu = inst.create("operator", "Rivers State University", "RSU", [], "pilot", 10)
    _c(app, "rsuadmin")
    inst.add_admin("operator", rsu["id"], "rsuadmin@example.com")
    r = _c(app, "rsuadmin")
    for call in (r.get(f"/api/institution/{u['id']}/members"), r.get(f"/api/institution/{u['id']}/invites"),
                 r.post(f"/api/institution/{u['id']}/members/ada", json={"seat": False}),
                 r.post(f"/api/institution/{u['id']}/units", json={"kind": "faculty", "name": "Hack"})):
        assert call.status_code == 404
    # one institution at a time
    rcode = r.post(f"/api/institution/{rsu['id']}/invites", json={"role": "student"}).get_json()["invite"]["code"]
    assert ada.post(f"/api/institution/join/{rcode}").status_code == 409


def test_pilot_end_suspend_payment_and_leaving(env):
    app, store = env
    u, a = _uniport(app, store)
    code = a.post(f"/api/institution/{u['id']}/invites", json={"role": "student"}).get_json()["invite"]["code"]
    ada = _c(app, "ada")
    ada.post(f"/api/institution/join/{code}")
    assert effective(store.get_user("ada"))["is_pro"]
    inst.update("operator", u["id"], status="ended")
    assert not effective(store.get_user("ada"))["is_pro"]
    assert ada.get("/api/institution/join/" + code).status_code == 410
    p = inst.record_payment("operator", u["id"], 2_500_000, "NGN", "INV-0001", time.time() + 365 * DAY)
    assert p["reference"] == "INV-0001" and inst.get(u["id"])["status"] == "active"
    assert effective(store.get_user("ada"))["is_pro"]
    with pytest.raises(inst.InstError):
        inst.record_payment("operator", u["id"], 1, "NGN", "INV-0001", time.time() + DAY)   # same reference twice
    # the last admin can't leave; a student can, keeping their account
    assert a.post(f"/api/institution/{u['id']}/members/registrar/remove").status_code == 400
    assert ada.post(f"/api/institution/{u['id']}/members/ada/remove").status_code == 200
    assert not effective(store.get_user("ada"))["is_pro"] and store.get_user("ada")["email"] == "ada@example.com"
    assert ada.get("/api/institution/").get_json()["member"] is None


def test_expired_or_wrong_email_invites(env):
    app, store = env
    u, a = _uniport(app, store)
    code = a.post(f"/api/institution/{u['id']}/invites", json={"role": "student", "email": "ada@example.com", "uses": 1}).get_json()["invite"]["code"]
    assert _c(app, "bola").post(f"/api/institution/join/{code}").status_code == 403
    assert _c(app, "ada").post(f"/api/institution/join/{code}").status_code == 201
    assert _c(app, "chi").post(f"/api/institution/join/{code}").status_code == 404     # used up
