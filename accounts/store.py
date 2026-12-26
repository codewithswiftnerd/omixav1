"""
Persistence for accounts, Quality Profiles, processing history and payments.

Only metadata is ever stored (never dataset rows). Two implementations share one interface:
  FirestoreStore  production (Firebase Admin SDK, bypasses client rules, so ALL access goes
                  through this server and every method below is scoped by uid)
  MemoryStore     local development and tests

Firestore layout
  users/{uid}                          account + subscription state (server-written only)
  users/{uid}/qualityProfiles/{id}     reusable Quality Profiles
  users/{uid}/sessions/{id}            processing history (compact report, no raw data)
  payments/{reference}                 checkout + processed-payment records (server only)
"""

from __future__ import annotations

import copy
import json
import logging
import threading
import time
import uuid
from typing import Optional

from config import Config

logger = logging.getLogger("omixa.store")


class MemoryStore:
    def __init__(self):
        self._lock = threading.Lock()
        self.users: dict[str, dict] = {}
        self.profiles: dict[str, dict[str, dict]] = {}
        self.sessions: dict[str, dict[str, dict]] = {}
        self.payments: dict[str, dict] = {}

    # generic per-user documents (recipes, connections). kind -> uid -> id -> doc
    def list_docs(self, kind, uid):
        with self._lock:
            docs = list(self.__dict__.setdefault("docs", {}).get(kind, {}).get(uid, {}).values())
        return sorted((dict(d) for d in docs), key=lambda d: -d.get("updated_at", 0))

    def get_doc(self, kind, uid, did):
        with self._lock:
            d = self.__dict__.setdefault("docs", {}).get(kind, {}).get(uid, {}).get(did)
        return dict(d) if d else None

    def save_doc(self, kind, uid, did, data):
        now = time.time()
        did = did or uuid.uuid4().hex[:16]
        with self._lock:
            bucket = self.__dict__.setdefault("docs", {}).setdefault(kind, {}).setdefault(uid, {})
            created = (bucket.get(did) or {}).get("created_at", now)
            doc = dict(data)
            doc.update(id=did, created_at=created, updated_at=now)
            bucket[did] = doc
        return dict(doc)

    def delete_doc(self, kind, uid, did):
        with self._lock:
            return self.__dict__.setdefault("docs", {}).get(kind, {}).get(uid, {}).pop(did, None) is not None

    def all_docs(self, kind):
        """Every document of a kind across users (background sync). [(uid, doc)]"""
        with self._lock:
            return [(u, dict(d)) for u, docs in self.__dict__.setdefault("docs", {}).get(kind, {}).items() for d in docs.values()]

    # shared records (settings, plan transitions, institutions, courses, research projects).
    # coll -> id -> record. Every record carries id, created_at, updated_at.
    def rec_get(self, coll, rid):
        with self._lock:
            r = self.__dict__.setdefault("recs", {}).get(coll, {}).get(rid)
        return copy.deepcopy(r) if r else None

    def rec_put(self, coll, rid, data, merge=False):
        now = time.time()
        rid = rid or uuid.uuid4().hex[:16]
        with self._lock:
            bucket = self.__dict__.setdefault("recs", {}).setdefault(coll, {})
            old = bucket.get(rid) or {}
            doc = {**old, **copy.deepcopy(data)} if merge else copy.deepcopy(data)
            doc.update(id=rid, created_at=old.get("created_at", now), updated_at=now)
            bucket[rid] = doc
        return copy.deepcopy(doc)

    def rec_update(self, coll, rid, fn):
        """Read, decide, write as one step. fn(record or None) returns the fields to change, or None to leave it alone.
        fn may run more than once, so it must not have side effects."""
        with self._lock:
            bucket = self.__dict__.setdefault("recs", {}).setdefault(coll, {})
            old = bucket.get(rid)
            patch = fn(copy.deepcopy(old) if old else None)
            if patch is None:
                return copy.deepcopy(old) if old else None
            now = time.time()
            bucket[rid] = {**(old or {}), **copy.deepcopy(patch), "id": rid, "created_at": (old or {}).get("created_at", now), "updated_at": now}
            return copy.deepcopy(bucket[rid])

    def rec_delete(self, coll, rid):
        with self._lock:
            return self.__dict__.setdefault("recs", {}).get(coll, {}).pop(rid, None) is not None

    def rec_find(self, coll, where=None, limit=1000):
        """Records whose fields equal every value in `where` (newest first)."""
        where = where or {}
        with self._lock:
            rows = [copy.deepcopy(r) for r in self.__dict__.setdefault("recs", {}).get(coll, {}).values()
                    if all(r.get(k) == v for k, v in where.items())]
        rows.sort(key=lambda r: -r.get("created_at", 0))
        return rows[:limit]

    # monthly usage counters (e.g. questionnaire responses per owner per month)
    def incr_usage(self, uid, key, n=1):
        with self._lock:
            u = self.__dict__.setdefault("usage", {})
            u[(uid, key)] = u.get((uid, key), 0) + n
            return u[(uid, key)]

    def get_usage(self, uid, key):
        with self._lock:
            return self.__dict__.setdefault("usage", {}).get((uid, key), 0)

    # questionnaire links (public id -> owner) and responses. Responses live under the owner's questionnaire;
    # the counter lives on the link so saving the questionnaire never overwrites it.
    def put_form_link(self, public_id, uid, qid):
        with self._lock:
            links = self.__dict__.setdefault("form_links", {})
            old = links.get(public_id) or {}
            links[public_id] = {"public_id": public_id, "uid": uid, "qid": qid, "created_at": old.get("created_at", time.time()),
                                "response_count": old.get("response_count", 0), "last_response_at": old.get("last_response_at")}

    def get_form_link(self, public_id):
        with self._lock:
            d = self.__dict__.setdefault("form_links", {}).get(public_id)
        return dict(d) if d else None

    def get_form_links(self, public_ids):
        with self._lock:
            links = self.__dict__.setdefault("form_links", {})
            return {p: dict(links[p]) for p in public_ids if p in links}

    def delete_form_link(self, public_id):
        with self._lock:
            self.__dict__.setdefault("form_links", {}).pop(public_id, None)

    def _resp_bucket(self, uid, qid):
        return self.__dict__.setdefault("responses", {}).setdefault((uid, qid), {})

    def add_response(self, uid, qid, public_id, data):
        rid = uuid.uuid4().hex[:20]
        doc = dict(data, id=rid)
        with self._lock:
            self._resp_bucket(uid, qid)[rid] = doc
            link = self.__dict__.setdefault("form_links", {}).get(public_id)
            if link:
                link["response_count"] = link.get("response_count", 0) + 1
                link["last_response_at"] = doc.get("submitted_at")
        return dict(doc)

    def list_responses(self, uid, qid, limit=50, offset=0):
        with self._lock:
            docs = sorted(self._resp_bucket(uid, qid).values(), key=lambda d: -(d.get("submitted_at") or 0))
        return [dict(d) for d in docs[offset:offset + limit]]

    def all_responses(self, uid, qid, limit=50000):
        with self._lock:
            docs = sorted(self._resp_bucket(uid, qid).values(), key=lambda d: d.get("submitted_at") or 0)
        return [dict(d) for d in docs[:limit]]

    def delete_response(self, uid, qid, public_id, rid):
        with self._lock:
            gone = self._resp_bucket(uid, qid).pop(rid, None) is not None
            link = self.__dict__.setdefault("form_links", {}).get(public_id)
            if gone and link:
                link["response_count"] = max(0, link.get("response_count", 0) - 1)
        return gone

    def delete_all_responses(self, uid, qid, public_id):
        with self._lock:
            n = len(self._resp_bucket(uid, qid))
            self.__dict__["responses"][(uid, qid)] = {}
            link = self.__dict__.setdefault("form_links", {}).get(public_id)
            if link:
                link["response_count"] = 0
                link["last_response_at"] = None
        return n

    # users
    def get_user(self, uid):
        with self._lock:
            u = self.users.get(uid)
            return copy.deepcopy(u) if u else None

    def upsert_user(self, uid, fields: dict):
        with self._lock:
            self.users.setdefault(uid, {"uid": uid}).update(copy.deepcopy(fields))

    def find_user(self, field, value):
        with self._lock:
            for u in self.users.values():
                if value and u.get(field) == value:
                    return copy.deepcopy(u)
        return None

    def users_pass_ending_between(self, start, end):
        """Users whose pass_until (one-off Pro pass) is in (start, end]."""
        with self._lock:
            return [copy.deepcopy(u) for u in self.users.values() if start < (u.get("pass_until") or 0) <= end]

    def users_expiring_between(self, start, end):
        """Users whose subscription_expires is in (start, end]. Callers filter further."""
        with self._lock:
            return [copy.deepcopy(u) for u in self.users.values()
                    if start < (u.get("subscription_expires") or 0) <= end]

    def user_stats(self, now=None):
        now = now or time.time()
        with self._lock:
            users = list(self.users.values())
        return _stats(users, now)

    # --- admin (accounts/admin_users.py): whole-collection reads and account removal -------------------------
    def list_users(self, limit=20000):
        with self._lock:
            return [copy.deepcopy(u) for u in list(self.users.values())[:limit]]

    def list_payments(self, uid=None, since=None, until=None, limit=5000):
        with self._lock:
            items = [dict(copy.deepcopy(p), reference=ref) for ref, p in self.payments.items()]
        out = []
        for p in items:
            ts = p.get("paid_at") or p.get("processed_at") or 0
            if uid and p.get("uid") != uid:
                continue
            if since is not None and ts < since:
                continue
            if until is not None and ts >= until:
                continue
            out.append(p)
        return sorted(out, key=lambda p: -(p.get("paid_at") or p.get("processed_at") or 0))[:limit]

    def set_sign_in_disabled(self, uid, disabled):
        """Mirror of Firebase Auth's disabled flag (nothing to do for the in-memory store)."""
        return True

    def delete_user_everything(self, uid):
        """Removes the account record and every per-user document. Payments are kept (financial records)."""
        with self._lock:
            existed = self.users.pop(uid, None) is not None
            self.profiles.pop(uid, None)
            self.sessions.pop(uid, None)
            for kind in self.__dict__.setdefault("docs", {}).values():
                kind.pop(uid, None)
            links = self.__dict__.setdefault("form_links", {})
            for pid in [p for p, d in links.items() if d.get("uid") == uid]:
                links.pop(pid, None)
            resp = self.__dict__.setdefault("responses", {})
            for key in [k for k in resp if k[0] == uid]:
                resp.pop(key, None)
        return existed

    # profiles
    def list_profiles(self, uid):
        with self._lock:
            items = [copy.deepcopy(p) for p in self.profiles.get(uid, {}).values()]
        return sorted(items, key=lambda p: -p.get("updated_at", 0))

    def get_profile(self, uid, pid):
        with self._lock:
            p = self.profiles.get(uid, {}).get(pid)
            return copy.deepcopy(p) if p else None

    def save_profile(self, uid, pid, data):
        now = time.time()
        with self._lock:
            bucket = self.profiles.setdefault(uid, {})
            pid = pid or uuid.uuid4().hex[:16]
            existing = bucket.get(pid)
            if pid in bucket and existing is None:
                return None
            doc = copy.deepcopy(data)
            doc.update(id=pid, created_at=(existing or {}).get("created_at", now), updated_at=now)
            bucket[pid] = doc
            return copy.deepcopy(doc)

    def delete_profile(self, uid, pid):
        with self._lock:
            return self.profiles.get(uid, {}).pop(pid, None) is not None

    def count_profiles(self, uid):
        with self._lock:
            return len(self.profiles.get(uid, {}))

    # sessions
    def add_session(self, uid, record):
        with self._lock:
            sid = uuid.uuid4().hex[:16]
            doc = copy.deepcopy(record)
            doc["id"] = sid
            self.sessions.setdefault(uid, {})[sid] = doc
            return sid

    def list_sessions(self, uid, limit=50):
        with self._lock:
            items = [copy.deepcopy(s) for s in self.sessions.get(uid, {}).values()]
        return sorted(items, key=lambda s: -s.get("created_at", 0))[:limit]

    def get_session(self, uid, sid):
        with self._lock:
            s = self.sessions.get(uid, {}).get(sid)
            return copy.deepcopy(s) if s else None

    def delete_session(self, uid, sid):
        with self._lock:
            return self.sessions.get(uid, {}).pop(sid, None) is not None

    def count_sessions_since(self, uid, since):
        with self._lock:
            return sum(1 for s in self.sessions.get(uid, {}).values() if s.get("created_at", 0) >= since)

    # payments
    def put_payment(self, ref, data):
        with self._lock:
            self.payments.setdefault(ref, {}).update(copy.deepcopy(data))

    def get_payment(self, ref):
        with self._lock:
            p = self.payments.get(ref)
            return copy.deepcopy(p) if p else None

    def grant_payment(self, ref, uid, compute, meta: dict):
        """ATOMIC: claim the payment reference AND apply the entitlement in one step. Returns the
        fields written, or None if this reference was already processed. Either both happen or
        neither does, so a crash can never leave a payment 'claimed' without Pro granted."""
        with self._lock:
            p = self.payments.setdefault(ref, {})
            if p.get("processed"):
                return None
            user = self.users.setdefault(uid, {"uid": uid})
            fields = compute(copy.deepcopy(user))
            user.update(copy.deepcopy(fields))
            p.update(copy.deepcopy(meta))
            p["processed"] = True
            p["processed_at"] = time.time()
            return copy.deepcopy(fields)

    def claim_payment(self, ref) -> bool:
        """True exactly once per reference: makes webhook + redirect verification idempotent."""
        with self._lock:
            p = self.payments.setdefault(ref, {})
            if p.get("processed"):
                return False
            p["processed"] = True
            p["processed_at"] = time.time()
            return True


def _stats(users, now):
    def pro_active(u):
        return str(u.get("plan", "")).startswith("pro") and u.get("subscription_status") in ("active", "cancelled") \
            and (u.get("subscription_expires") or 0) > now
    total = len(users)
    pro = sum(1 for u in users if pro_active(u))
    return {
        "total_users": total,
        "pro_users": pro,
        "free_users": total - pro,
        "new_last_7d": sum(1 for u in users if (u.get("created_at") or 0) >= now - 7 * 86400),
        "new_last_30d": sum(1 for u in users if (u.get("created_at") or 0) >= now - 30 * 86400),
        "by_plan": {
            "pro_monthly": sum(1 for u in users if pro_active(u) and u.get("plan") == "pro_monthly"),
            "pro_annual": sum(1 for u in users if pro_active(u) and u.get("plan") == "pro_annual"),
        },
    }


def _load_service_account(raw: str) -> dict:
    """Parse FIREBASE_SERVICE_ACCOUNT_JSON. Accepts the JSON on ONE line, or the same JSON base64-encoded.
    A multi-line value pasted into .env / Railway gets cut after the first line (just "{"), so say so clearly."""
    import base64

    raw = (raw or "").strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        raw = raw[1:-1].strip()
    if not raw.startswith("{"):
        try:
            raw = base64.b64decode(raw).decode("utf-8")
        except Exception:
            pass
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(
            "FIREBASE_SERVICE_ACCOUNT_JSON is not valid JSON (it must be the whole service-account JSON on a "
            "single line, or base64 of it). Got %d characters." % len(raw)
        ) from exc


class FirestoreStore:
    """Firebase Admin SDK backed store. Imported lazily so Free-only deployments need nothing."""

    def __init__(self):
        import firebase_admin
        from firebase_admin import credentials, firestore

        if not firebase_admin._apps:
            if Config.FIREBASE_SERVICE_ACCOUNT_JSON:
                cred = credentials.Certificate(_load_service_account(Config.FIREBASE_SERVICE_ACCOUNT_JSON))
            else:
                cred = credentials.ApplicationDefault()
            firebase_admin.initialize_app(cred, {"projectId": Config.FIREBASE_PROJECT_ID} if Config.FIREBASE_PROJECT_ID else None)
        self.db = firestore.client()
        self._firestore = firestore

    def _user(self, uid):
        return self.db.collection("users").document(uid)

    def get_user(self, uid):
        d = self._user(uid).get()
        return d.to_dict() if d.exists else None

    def upsert_user(self, uid, fields):
        self._user(uid).set({"uid": uid, **fields}, merge=True)

    def find_user(self, field, value):
        if not value:
            return None
        for d in self.db.collection("users").where(field, "==", value).limit(1).stream():
            return d.to_dict()
        return None

    def users_pass_ending_between(self, start, end):
        """Single-field range query on pass_until (no composite index needed)."""
        q = self.db.collection("users").where("pass_until", ">", start).where("pass_until", "<=", end)
        return [d.to_dict() for d in q.stream()]

    def users_expiring_between(self, start, end):
        """Single-field range query (no composite index needed); callers filter status/plan in Python."""
        q = self.db.collection("users").where("subscription_expires", ">", start).where("subscription_expires", "<=", end)
        return [d.to_dict() for d in q.stream()]

    def user_stats(self, now=None):
        now = now or time.time()
        users = self.db.collection("users")

        def count(q):
            return int(q.count().get()[0][0].value)

        total = count(users)
        active = users.where("subscription_status", "in", ["active", "cancelled"]).where("subscription_expires", ">", now)
        monthly = count(active.where("plan", "==", "pro_monthly"))
        annual = count(active.where("plan", "==", "pro_annual"))
        return {
            "total_users": total,
            "pro_users": monthly + annual,
            "free_users": total - monthly - annual,
            "new_last_7d": count(users.where("created_at", ">=", now - 7 * 86400)),
            "new_last_30d": count(users.where("created_at", ">=", now - 30 * 86400)),
            "by_plan": {"pro_monthly": monthly, "pro_annual": annual},
        }

    # --- admin (accounts/admin_users.py) -------------------------------------------------------------------
    def list_users(self, limit=20000):
        """Every account record (admin listing). Omixa's user count is small enough to read whole; the caller caches."""
        return [d.to_dict() for d in self.db.collection("users").limit(limit).stream()]

    def list_payments(self, uid=None, since=None, until=None, limit=5000):
        """Processed payments, newest first. One where-clause at a time (no composite index needed); the rest in Python."""
        q = self.db.collection("payments")
        if uid:
            q = q.where("uid", "==", uid)
        elif since is not None:
            q = q.where("paid_at", ">=", since)
        out = []
        for d in q.limit(limit).stream():
            p = d.to_dict() or {}
            p["reference"] = d.id
            ts = p.get("paid_at") or p.get("processed_at") or 0
            if since is not None and ts < since:
                continue
            if until is not None and ts >= until:
                continue
            out.append(p)
        return sorted(out, key=lambda p: -(p.get("paid_at") or p.get("processed_at") or 0))

    def set_sign_in_disabled(self, uid, disabled):
        """Firebase Auth's own switch: a disabled user cannot get a new sign-in token at all."""
        try:
            from firebase_admin import auth as fb_auth
            fb_auth.update_user(uid, disabled=bool(disabled))
            if disabled:
                fb_auth.revoke_refresh_tokens(uid)
            return True
        except Exception:
            logger.exception("could not change Firebase Auth disabled flag")
            return False

    def delete_user_everything(self, uid):
        """Deletes the account record, all its sub-collections and the Firebase Auth user. Payments are kept."""
        ref = self._user(uid)
        existed = ref.get().exists
        for q in self._docs("questionnaires", uid).limit(1000).stream():
            pid = (q.to_dict() or {}).get("public_id")
            if pid:
                self.delete_all_responses(uid, q.id, pid)
                self.delete_form_link(pid)
        for sub in ref.collections():
            for d in sub.limit(2000).stream():
                d.reference.delete()
        ref.delete()
        try:
            from firebase_admin import auth as fb_auth
            fb_auth.delete_user(uid)
        except Exception:
            logger.warning("Firebase Auth user could not be deleted (may already be gone)")
        return existed

    # generic per-user documents (recipes, connections)
    def _docs(self, kind, uid):
        return self._user(uid).collection(kind)

    def list_docs(self, kind, uid):
        return [d.to_dict() for d in self._docs(kind, uid).order_by("updated_at", direction="DESCENDING").limit(200).stream()]

    def get_doc(self, kind, uid, did):
        d = self._docs(kind, uid).document(did).get()
        return d.to_dict() if d.exists else None

    def save_doc(self, kind, uid, did, data):
        now = time.time()
        did = did or uuid.uuid4().hex[:16]
        ref = self._docs(kind, uid).document(did)
        existing = ref.get()
        doc = dict(data)
        doc.update(id=did, uid=uid, created_at=(existing.to_dict() or {}).get("created_at", now) if existing.exists else now, updated_at=now)
        ref.set(doc)
        return doc

    def delete_doc(self, kind, uid, did):
        ref = self._docs(kind, uid).document(did)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    def all_docs(self, kind):
        return [(d.to_dict().get("uid"), d.to_dict()) for d in self.db.collection_group(kind).limit(5000).stream()]

    def rec_get(self, coll, rid):
        d = self.db.collection(coll).document(rid).get()
        return d.to_dict() if d.exists else None

    def rec_put(self, coll, rid, data, merge=False):
        now = time.time()
        rid = rid or uuid.uuid4().hex[:16]
        ref = self.db.collection(coll).document(rid)
        old = ref.get()
        old = old.to_dict() if old.exists else {}
        doc = {**old, **data} if merge else dict(data)
        doc.update(id=rid, created_at=old.get("created_at", now), updated_at=now)
        ref.set(doc)
        return doc

    def rec_update(self, coll, rid, fn):
        """Same contract as MemoryStore.rec_update, as one Firestore transaction (it retries fn if someone else wrote first)."""
        firestore = self._firestore
        ref = self.db.collection(coll).document(rid)

        @firestore.transactional
        def _go(txn):
            snap = ref.get(transaction=txn)
            old = (snap.to_dict() or {}) if snap.exists else None
            patch = fn(copy.deepcopy(old) if old else None)
            if patch is None:
                return old
            now = time.time()
            doc = {**(old or {}), **patch, "id": rid, "created_at": (old or {}).get("created_at", now), "updated_at": now}
            txn.set(ref, doc)
            return doc

        return _go(self.db.transaction())

    def rec_delete(self, coll, rid):
        ref = self.db.collection(coll).document(rid)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    def rec_find(self, coll, where=None, limit=1000):
        q = self.db.collection(coll)
        for k, v in (where or {}).items():          # equality filters only: no composite index needed
            q = q.where(k, "==", v)
        rows = [d.to_dict() for d in q.limit(limit).stream()]
        rows.sort(key=lambda r: -r.get("created_at", 0))
        return rows

    def incr_usage(self, uid, key, n=1):
        self.db.collection("users").document(uid).collection("usage").document(key).set(
            {"count": self._firestore.Increment(n), "updated_at": time.time()}, merge=True)

    def get_usage(self, uid, key):
        d = self.db.collection("users").document(uid).collection("usage").document(key).get()
        return int((d.to_dict() or {}).get("count") or 0) if d.exists else 0

    # questionnaires: public links (top-level, holds the response counter) and responses (under the questionnaire)
    def _links(self):
        return self.db.collection("form_links")

    def _responses(self, uid, qid):
        return self._docs("questionnaires", uid).document(qid).collection("responses")

    def put_form_link(self, public_id, uid, qid):
        ref = self._links().document(public_id)
        if ref.get().exists:
            ref.set({"uid": uid, "qid": qid}, merge=True)
        else:
            ref.set({"public_id": public_id, "uid": uid, "qid": qid, "created_at": time.time(),
                     "response_count": 0, "last_response_at": None})

    def get_form_link(self, public_id):
        d = self._links().document(public_id).get()
        return d.to_dict() if d.exists else None

    def get_form_links(self, public_ids):
        refs = [self._links().document(p) for p in public_ids]
        out = {}
        for d in (self.db.get_all(refs) if refs else []):
            if d.exists:
                out[d.id] = d.to_dict()
        return out

    def delete_form_link(self, public_id):
        self._links().document(public_id).delete()

    def add_response(self, uid, qid, public_id, data):
        rid = uuid.uuid4().hex[:20]
        doc = dict(data, id=rid)
        batch = self.db.batch()
        batch.set(self._responses(uid, qid).document(rid), doc)
        batch.set(self._links().document(public_id), {"response_count": self._firestore.Increment(1),
                                                     "last_response_at": doc.get("submitted_at")}, merge=True)
        batch.commit()
        return doc

    def list_responses(self, uid, qid, limit=50, offset=0):
        q = self._responses(uid, qid).order_by("submitted_at", direction="DESCENDING").offset(offset).limit(limit)
        return [d.to_dict() for d in q.stream()]

    def all_responses(self, uid, qid, limit=50000):
        q = self._responses(uid, qid).order_by("submitted_at").limit(limit)
        return [d.to_dict() for d in q.stream()]

    def delete_response(self, uid, qid, public_id, rid):
        ref = self._responses(uid, qid).document(rid)
        if not ref.get().exists:
            return False
        batch = self.db.batch()
        batch.delete(ref)
        batch.set(self._links().document(public_id), {"response_count": self._firestore.Increment(-1)}, merge=True)
        batch.commit()
        return True

    def delete_all_responses(self, uid, qid, public_id):
        n = 0
        col = self._responses(uid, qid)
        while True:
            docs = list(col.limit(400).stream())
            if not docs:
                break
            batch = self.db.batch()
            for d in docs:
                batch.delete(d.reference)
            batch.commit()
            n += len(docs)
        self._links().document(public_id).set({"response_count": 0, "last_response_at": None}, merge=True)
        return n

    def _profiles(self, uid):
        return self._user(uid).collection("qualityProfiles")

    def list_profiles(self, uid):
        return [d.to_dict() for d in self._profiles(uid).order_by("updated_at", direction="DESCENDING").limit(200).stream()]

    def get_profile(self, uid, pid):
        d = self._profiles(uid).document(pid).get()
        return d.to_dict() if d.exists else None

    def save_profile(self, uid, pid, data):
        now = time.time()
        pid = pid or uuid.uuid4().hex[:16]
        ref = self._profiles(uid).document(pid)
        existing = ref.get()
        doc = dict(data)
        doc.update(id=pid, created_at=(existing.to_dict() or {}).get("created_at", now) if existing.exists else now, updated_at=now)
        ref.set(doc)
        return doc

    def delete_profile(self, uid, pid):
        ref = self._profiles(uid).document(pid)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    def count_profiles(self, uid):
        return int(self._profiles(uid).count().get()[0][0].value)

    def _sessions(self, uid):
        return self._user(uid).collection("sessions")

    def add_session(self, uid, record):
        sid = uuid.uuid4().hex[:16]
        self._sessions(uid).document(sid).set({**record, "id": sid})
        return sid

    def list_sessions(self, uid, limit=50):
        return [d.to_dict() for d in self._sessions(uid).order_by("created_at", direction="DESCENDING").limit(limit).stream()]

    def get_session(self, uid, sid):
        d = self._sessions(uid).document(sid).get()
        return d.to_dict() if d.exists else None

    def delete_session(self, uid, sid):
        ref = self._sessions(uid).document(sid)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    def count_sessions_since(self, uid, since):
        return int(self._sessions(uid).where("created_at", ">=", since).count().get()[0][0].value)

    def put_payment(self, ref, data):
        self.db.collection("payments").document(ref).set(data, merge=True)

    def get_payment(self, ref):
        d = self.db.collection("payments").document(ref).get()
        return d.to_dict() if d.exists else None

    def grant_payment(self, ref, uid, compute, meta: dict):
        """ATOMIC (single Firestore transaction): payment claim + user entitlement write commit
        together or not at all. Safe against two simultaneous webhook deliveries (the loser
        retries, sees processed=True and returns None) and against a crash mid-grant (nothing
        was committed, so Paystack's retry grants it). `compute` must be pure: Firestore may
        re-run it on contention."""
        firestore = self._firestore
        pdoc = self.db.collection("payments").document(ref)
        udoc = self._user(uid)

        @firestore.transactional
        def _txn(txn):
            psnap = pdoc.get(transaction=txn)
            if psnap.exists and (psnap.to_dict() or {}).get("processed"):
                return None
            usnap = udoc.get(transaction=txn)
            user = (usnap.to_dict() or {}) if usnap.exists else {}
            user.setdefault("uid", uid)
            fields = compute(user)
            txn.set(udoc, fields, merge=True)
            txn.set(pdoc, {**meta, "processed": True, "processed_at": time.time()}, merge=True)
            return fields

        return _txn(self.db.transaction())

    def claim_payment(self, ref) -> bool:
        firestore = self._firestore
        doc = self.db.collection("payments").document(ref)

        @firestore.transactional
        def _claim(txn):
            snap = doc.get(transaction=txn)
            if snap.exists and (snap.to_dict() or {}).get("processed"):
                return False
            txn.set(doc, {"processed": True, "processed_at": time.time()}, merge=True)
            return True

        return _claim(self.db.transaction())


_store = None
_store_error: Optional[str] = None


def get_store():
    """The configured store, or None when accounts are not configured (Free keeps working)."""
    global _store, _store_error
    if _store is not None:
        return _store
    try:
        if Config.FIREBASE_SERVICE_ACCOUNT_JSON or Config.FIREBASE_PROJECT_ID:
            _store = FirestoreStore()
        elif Config.ALLOW_MEMORY_STORE:
            _store = MemoryStore()
        else:
            _store_error = "Accounts are not configured on this server."
    except Exception as exc:  # never let account problems break the Free tool
        logger.exception("Could not initialise the account store")
        _store_error = f"Accounts are temporarily unavailable ({type(exc).__name__})."
    return _store


def set_store_for_tests(store):
    global _store
    _store = store


def store_error() -> str:
    return _store_error or "Accounts are temporarily unavailable."
