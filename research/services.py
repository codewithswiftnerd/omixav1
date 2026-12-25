"""Expert help from people (Omixa Research services). Separate from the automated tools.

  research_requests/<rid>   project, owner, service, details, deadline, share_datasets [ids], status,
                            quote {amount, currency, days, note, by, at}, payment {reference, amount, paid_at},
                            specialist (staff uid), revisions, history [{at, by, what}], files [...]

Lifecycle (who moves it):
  submitted   client asks                     -> quoted (staff) | declined (staff) | cancelled (client)
  quoted      staff priced it                 -> paid (Paystack, verified) | cancelled (client) | quoted again (staff)
  paid        money received                  -> assigned (staff picks a specialist)
  assigned    specialist named                -> in_progress (specialist)
  in_progress specialist working              -> delivered (specialist, needs at least one deliverable)
  delivered   files are with the client       -> completed (client approves) | revision (client, up to MAX_REVISIONS)
  revision    client asked for changes        -> in_progress (specialist) -> delivered ...
  any paid state -> refunded (staff records a refund made in Paystack, with its reference)

Payment is verified with Paystack (webhook signature or server-side verify) and must match the quote exactly.
Specialists only see requests assigned to them, and only the datasets the client chose to share with that request.
Omixa never writes a thesis for a client: services are help to understand, check and improve the client's own work.
"""
from __future__ import annotations

import time
from typing import Optional

from research import files

REQUESTS = "research_requests"
SERVICES = {
    "methodology": ("Methodology review", "A specialist reviews your research questions, design, sample and instruments, and tells you what to fix."),
    "questionnaire": ("Questionnaire review", "A specialist checks your questionnaire for wording, scales and coverage before you collect data."),
    "analysis": ("Statistical analysis", "A specialist runs the right tests on your cleaned data and explains each result, with SPSS output."),
    "interpretation": ("Help interpreting results", "A specialist walks you through what your results mean and how to report them in Chapter 4."),
    "thesis_review": ("Thesis or dissertation review", "A specialist reads your chapters and gives detailed comments on structure, method and reporting."),
    "data_cleaning": ("Data cleaning by a specialist", "For messy or complex data that needs a person: recoding, merging and checks, with notes on every change."),
}
# Fixed-price packages: the client sees the price first and pays straight away; prices in accounts/prices.py.
PACKAGES = {
    "methodology_check": ("Methodology check", "methodology",
                          "A specialist reviews your topic, objectives, sample and questionnaire, and tells you what to fix before you collect data."),
    "chapter4": ("Chapter 4 analysis", "analysis",
                 "A specialist runs the right tests on your data and gives you the SPSS output, the tables and how to report each result."),
    "results_explained": ("Results explained", "interpretation",
                          "A specialist walks you through what your results mean and how to write them up, in writing or on a call."),
    "full_review": ("Full project review", "thesis_review",
                    "A specialist reads all your chapters and gives detailed comments on structure, method and reporting."),
}


def packages() -> list[dict]:
    from accounts import prices
    out = []
    for key, (label, service, about) in PACKAGES.items():
        price = prices.get(f"pkg.{key}.price")
        if price:
            out.append({"key": key, "label": label, "about": about, "price": price, "days": prices.get(f"pkg.{key}.days")})
    return out


OPEN = ("submitted", "quoted", "paid", "assigned", "in_progress", "delivered", "revision")
PAID = ("paid", "assigned", "in_progress", "delivered", "revision", "completed")
MAX_REVISIONS = 2
STATUS_LABEL = {"submitted": "Waiting for a quote", "quoted": "Quote ready", "paid": "Paid, finding a specialist",
                "assigned": "Specialist assigned", "in_progress": "In progress", "delivered": "Delivered, waiting for you",
                "revision": "Changes requested", "completed": "Completed", "declined": "Declined", "cancelled": "Cancelled",
                "refunded": "Refunded"}


class ServiceError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


def _store():
    from accounts.store import get_store
    return get_store()


def _audit(actor, action, target, **meta):
    try:
        import db as metadata_db
        metadata_db.audit(actor, action, target, meta=meta or None)
    except Exception:
        pass


def _notify(uid, rid, title, message):
    try:
        _store().save_doc("notifications", uid, f"rq_{rid}_{int(time.time())}", {
            "kind": "research_request", "title": title, "message": message, "link": "/research", "read_at": None})
    except Exception:
        pass


def _move(r: dict, status: str, by: str, what: str, **patch) -> dict:
    hist = list(r.get("history") or []) + [{"at": time.time(), "by": by, "what": what, "status": status}]
    return _store().rec_put(REQUESTS, r["id"], {**patch, "status": status, "history": hist[-100:]}, merge=True)


def get(rid: str) -> dict:
    r = _store().rec_get(REQUESTS, rid) if rid and len(rid) <= 40 else None
    if not r:
        raise ServiceError("Not found.", 404)
    return r


def for_project(pid: str) -> list[dict]:
    return _store().rec_find(REQUESTS, {"project": pid}, limit=500)


def public_view(r: dict, who: str = "client") -> dict:
    keep = ("id", "project", "service", "details", "deadline", "status", "quote", "revisions", "created_at", "updated_at")
    out = {k: r.get(k) for k in keep}
    out["service_label"] = SERVICES[r["service"]][0]
    out["status_label"] = STATUS_LABEL.get(r["status"], r["status"])
    out["paid"] = bool(r.get("payment"))
    out["history"] = [{"at": h["at"], "what": h["what"], "status": h.get("status")} for h in r.get("history") or []]
    out["files"] = [{k: f.get(k) for k in ("id", "name", "kind", "size", "at")} for f in r.get("files") or []
                    if who != "supervisor" or f.get("kind") == "deliverable"]
    out["shared_datasets"] = list(r.get("share_datasets") or [])
    if who == "staff":
        out["owner"] = r.get("owner")
        out["specialist"] = r.get("specialist")
        out["payment"] = r.get("payment")
        out["refund"] = r.get("refund")
    return out


# ---------------------------------------------------------------- client

def request(user: dict, pid: str, service: str, details: str, deadline: Optional[float], share_datasets=None,
            package: Optional[str] = None) -> dict:
    from research import projects
    p = projects.owned(user["uid"], pid)
    pkg = None
    if package:
        pkg = next((x for x in packages() if x["key"] == package), None)
        if not pkg:
            raise ServiceError("That package isn’t offered right now. Ask for a quote instead.")
        service = PACKAGES[package][1]
    if service not in SERVICES:
        raise ServiceError("Choose the kind of help you need.")
    details = str(details or "").strip()[:4000]
    if len(details) < 30:
        raise ServiceError("Tell the specialist a bit more: what you need, what you’ve done so far, and any deadline from your supervisor.")
    if deadline is not None and deadline < time.time() + 86400:
        raise ServiceError("Give at least a day from now for the deadline.")
    ids = {d["id"] for d in p.get("datasets") or []}
    share = [d for d in (share_datasets or []) if d in ids]
    open_now = [r for r in _store().rec_find(REQUESTS, {"owner": user["uid"]}, limit=200) if r["status"] in OPEN]
    if len(open_now) >= 5:
        raise ServiceError("You have 5 requests open. Finish or cancel one first.")
    r = _store().rec_put(REQUESTS, None, {"project": p["id"], "owner": user["uid"], "owner_email": user.get("email"),
                                          "service": service, "details": details, "deadline": deadline, "share_datasets": share,
                                          "status": "submitted", "quote": None, "payment": None, "specialist": None,
                                          "revisions": 0, "files": [], "history": []})
    r = _move(r, "submitted", user["uid"], "Request sent")
    if pkg:   # the price list is the quote: ready to pay at once
        q = {"amount": float(pkg["price"]), "currency": "NGN", "days": pkg["days"], "note": f"Fixed price: {pkg['label']}",
             "by": "price list", "at": time.time(), "package": pkg["key"]}
        r = _move(r, "quoted", "price list", f"{pkg['label']}: ₦{pkg['price']:,}, {pkg['days']} days", quote=q, package=pkg["key"])
    _audit(user["uid"], "research.requested", r["id"], service=service, package=package)
    return r


def owned_request(uid: str, rid: str) -> dict:
    r = get(rid)
    if r["owner"] != uid:
        raise ServiceError("Not found.", 404)
    return r


def cancel(uid: str, rid: str) -> dict:
    r = owned_request(uid, rid)
    if r["status"] not in ("submitted", "quoted"):
        raise ServiceError("Paid requests can’t be cancelled here. Write to omixa.team@gmail.com about a refund.")
    return _move(r, "cancelled", uid, "Cancelled by you")


def approve(uid: str, rid: str) -> dict:
    r = owned_request(uid, rid)
    if r["status"] != "delivered":
        raise ServiceError("There’s nothing to approve yet.")
    r = _move(r, "completed", uid, "Approved")
    if r.get("specialist"):
        _notify(r["specialist"], rid, "Work approved", f"The client approved {SERVICES[r['service']][0].lower()}.")
    return r


def ask_changes(uid: str, rid: str, note: str) -> dict:
    r = owned_request(uid, rid)
    if r["status"] != "delivered":
        raise ServiceError("You can ask for changes once something is delivered.")
    if (r.get("revisions") or 0) >= MAX_REVISIONS:
        raise ServiceError(f"This request has had {MAX_REVISIONS} rounds of changes. Write to omixa.team@gmail.com if something is still wrong.")
    note = str(note or "").strip()[:2000]
    if len(note) < 10:
        raise ServiceError("Say what should change.")
    r = _move(r, "revision", uid, f"Changes asked: {note}", revisions=(r.get("revisions") or 0) + 1)
    if r.get("specialist"):
        _notify(r["specialist"], rid, "The client asked for changes", note[:200])
    return r


# ---------------------------------------------------------------- payment (Paystack, one-off)

def start_payment(user: dict, rid: str, client, callback_url: str) -> dict:
    r = owned_request(user["uid"], rid)
    if r["status"] != "quoted" or not r.get("quote"):
        raise ServiceError("This request has no quote to pay.")
    import uuid
    reference = "omxr_" + uuid.uuid4().hex
    amount_kobo = int(round(r["quote"]["amount"] * 100))
    data = client.initialize_payment(email=user["email"], amount_kobo=amount_kobo, reference=reference, callback_url=callback_url,
                                     metadata={"uid": user["uid"], "kind": "research", "request": rid, "omixa": True})
    _store().put_payment(reference, {"uid": user["uid"], "kind": "research", "request": rid, "amount_kobo": amount_kobo,
                                     "currency": "NGN", "status": "initiated"})
    return {"authorization_url": data["authorization_url"], "reference": reference}


def apply_payment(store, data: dict) -> str:
    """Called for a verified successful Paystack charge with metadata.kind == 'research'. Idempotent per reference."""
    ref = data.get("reference")
    rec = store.get_payment(ref) if ref else None
    if not rec or rec.get("kind") != "research":
        return "ignored: unknown research payment"
    if rec.get("processed"):
        return "duplicate"
    if int(data.get("amount") or 0) != int(rec["amount_kobo"]) or str(data.get("currency") or "NGN").upper() != rec.get("currency", "NGN"):
        store.put_payment(ref, {"status": "amount_mismatch", "seen_amount": data.get("amount")})
        _audit("paystack", "research.payment_mismatch", rec.get("request"), reference=ref, amount=data.get("amount"))
        return "ignored: amount does not match the quote"
    if not store.claim_payment(ref):
        return "duplicate"
    r = get(rec["request"])
    if r["status"] != "quoted":
        _audit("paystack", "research.payment_late", r["id"], reference=ref, status=r["status"])
        return "recorded: request no longer waiting for payment"
    _move(r, "paid", "paystack", "Payment received", payment={"reference": ref, "amount": rec["amount_kobo"] / 100,
                                                              "currency": rec.get("currency", "NGN"), "paid_at": time.time()})
    store.put_payment(ref, {"status": "success", "paid_at": time.time()})
    _audit("paystack", "research.paid", r["id"], reference=ref, amount=rec["amount_kobo"] / 100)
    return "research paid"


# ---------------------------------------------------------------- staff and specialists

def staff_list(admin: dict, status: Optional[str] = None) -> list[dict]:
    from accounts import staff
    rows = _store().rec_find(REQUESTS, {"status": status} if status else None, limit=2000)
    if not staff.role_has(admin["role"], "research.view"):
        rows = [r for r in rows if r.get("specialist") == admin.get("uid")]
    out = []
    for r in rows:
        v = public_view(r, "staff")
        v["owner_email"] = r.get("owner_email")
        out.append(v)
    return out


def staff_get(admin: dict, rid: str) -> dict:
    from accounts import staff
    r = get(rid)
    if not staff.role_has(admin["role"], "research.view") and r.get("specialist") != admin.get("uid"):
        raise ServiceError("Not found.", 404)
    return r


def quote(admin: dict, rid: str, amount: float, days: int, note: str) -> dict:
    r = get(rid)
    if r["status"] not in ("submitted", "quoted"):
        raise ServiceError("Only a request waiting for a quote can be priced.")
    if not isinstance(amount, (int, float)) or not 1000 <= amount <= 10_000_000:
        raise ServiceError("Quote between ₦1,000 and ₦10,000,000.")
    if not isinstance(days, int) or not 1 <= days <= 120:
        raise ServiceError("Give a delivery time of 1 to 120 days.")
    q = {"amount": float(amount), "currency": "NGN", "days": days, "note": str(note or "").strip()[:1500],
         "by": admin["actor"], "at": time.time()}
    r = _move(r, "quoted", admin["actor"], f"Quoted ₦{amount:,.0f}, {days} days", quote=q)
    _notify(r["owner"], rid, "Your quote is ready", f"{SERVICES[r['service']][0]}: ₦{amount:,.0f}, delivered within {days} days of payment.")
    _audit(admin["actor"], "research.quoted", rid, amount=amount, days=days)
    return r


def decline(admin: dict, rid: str, reason: str) -> dict:
    r = get(rid)
    if r["status"] not in ("submitted", "quoted"):
        raise ServiceError("Only an unpaid request can be declined.")
    reason = str(reason or "").strip()[:800]
    if len(reason) < 10:
        raise ServiceError("Tell the client why, in a sentence.")
    r = _move(r, "declined", admin["actor"], f"Declined: {reason}")
    _notify(r["owner"], rid, "We can’t take on this request", reason[:200])
    _audit(admin["actor"], "research.declined", rid)
    return r


def assign(admin: dict, rid: str, specialist_uid: str) -> dict:
    from accounts import staff
    r = get(rid)
    if r["status"] not in ("paid", "assigned", "in_progress", "revision"):
        raise ServiceError("Assign a specialist once the request is paid.")
    sp = _store().get_user(specialist_uid) or {}
    if staff.role_of_user(sp) not in (staff.SPECIALIST, staff.ADMIN, staff.SUPER_ADMIN):
        raise ServiceError("Choose someone with the Research Specialist role.")
    status = "assigned" if r["status"] == "paid" else r["status"]
    r = _move(r, status, admin["actor"], f"Specialist assigned: {sp.get('name') or sp.get('email')}", specialist=specialist_uid)
    _notify(specialist_uid, rid, "A research request was assigned to you", SERVICES[r["service"]][0])
    _notify(r["owner"], rid, "A specialist is on your request", "You’ll be notified when there’s something to look at.")
    _audit(admin["actor"], "research.assigned", rid, specialist=sp.get("email"))
    return r


def _specialist(admin: dict, r: dict):
    if r.get("specialist") != admin.get("uid"):
        raise ServiceError("Only the assigned specialist can do this.", 403)


def start_work(admin: dict, rid: str) -> dict:
    r = get(rid)
    _specialist(admin, r)
    if r["status"] not in ("assigned", "revision"):
        raise ServiceError("This request isn’t waiting to be started.")
    return _move(r, "in_progress", admin["actor"], "Work started" if r["status"] == "assigned" else "Working on changes")


def add_file(actor: str, r: dict, kind: str, name: str, data: bytes) -> dict:
    ext = files.ext_of(name)
    try:
        fid = files.put(r["id"].ljust(16, "0")[:16] if len(r["id"]) != 16 else r["id"], ext, data)
    except ValueError as exc:
        raise ServiceError(str(exc))
    f = {"id": fid, "ext": ext, "name": str(name)[:140], "kind": kind, "size": len(data), "by": actor, "at": time.time()}
    _store().rec_put(REQUESTS, r["id"], {"files": list(r.get("files") or []) + [f]}, merge=True)
    return f


def deliver(admin: dict, rid: str, note: str) -> dict:
    r = get(rid)
    _specialist(admin, r)
    if r["status"] != "in_progress":
        raise ServiceError("Start the work before delivering.")
    if not any(f["kind"] == "deliverable" for f in r.get("files") or []):
        raise ServiceError("Upload at least one deliverable first.")
    note = str(note or "").strip()[:2000]
    r = _move(r, "delivered", admin["actor"], "Delivered" + (f": {note}" if note else ""))
    _notify(r["owner"], rid, "Your expert help is ready", "Open your research project to download it, then approve or ask for changes.")
    _audit(admin["actor"], "research.delivered", rid)
    return r


def record_refund(admin: dict, rid: str, reference: str, amount: float) -> dict:
    r = get(rid)
    if r["status"] not in PAID or not r.get("payment"):
        raise ServiceError("Only a paid request can be refunded.")
    if not isinstance(amount, (int, float)) or not 0 < amount <= r["payment"]["amount"]:
        raise ServiceError("The refund can’t be more than was paid.")
    reference = str(reference or "").strip()[:80]
    if len(reference) < 3:
        raise ServiceError("Enter the Paystack refund reference.")
    r = _move(r, "refunded", admin["actor"], f"Refunded ₦{amount:,.0f}", refund={"reference": reference, "amount": float(amount), "at": time.time()})
    _notify(r["owner"], rid, "Refund made", f"₦{amount:,.0f} was refunded. It can take a few days to reach your account.")
    _audit(admin["actor"], "research.refunded", rid, amount=amount, reference=reference)
    return r


def file_bytes(r: dict, fid: str) -> tuple[bytes, dict]:
    f = next((f for f in r.get("files") or [] if f["id"] == fid), None)
    if not f:
        raise ServiceError("Not found.", 404)
    container = r["id"] if len(r["id"]) == 16 else r["id"].ljust(16, "0")[:16]
    return files.get(container, f["id"], f["ext"]), f
