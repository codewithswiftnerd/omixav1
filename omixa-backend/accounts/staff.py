"""
Staff roles and permissions for the admin dashboard. Everything here is enforced on the server.

Who is staff
  * The break-glass operator login (OMIXA_ADMIN_USERNAME + password) is a Super Admin. Kept for emergencies.
  * Omixa accounts whose verified email is in OMIXA_SUPER_ADMIN_EMAILS are Super Admins. They cannot be demoted
    from the dashboard, so the owner can never be locked out by a mistake.
  * Any other Omixa account a Super Admin gives a role to (stored as `staff_role` on that user's record).

A staff member uses their normal Omixa sign-in (see accounts/auth.py). Their role is read fresh from the store on
every request, so removing a role takes effect immediately. Suspended or banned accounts never get staff access.
"""

from __future__ import annotations

from typing import Optional

from flask import session

from config import Config

SUPER_ADMIN, ADMIN, SUPPORT, FINANCE, SPECIALIST = "super_admin", "admin", "support", "finance", "specialist"
ROLES = {
    SUPER_ADMIN: "Super Admin",
    ADMIN: "Administrator",
    SUPPORT: "Support Agent",
    FINANCE: "Finance Manager",
    SPECIALIST: "Research Specialist",
}

# permission -> roles that have it. Super Admin has every permission.
PERMISSIONS = {
    "overview.view":    {ADMIN, SUPPORT, FINANCE},
    "revenue.view":     {ADMIN, FINANCE},
    "users.view":       {ADMIN, SUPPORT, FINANCE},
    "users.payments":   {ADMIN, FINANCE},
    "users.suspend":    {ADMIN, SUPPORT},
    "users.ban":        {ADMIN},
    "users.grant":      {ADMIN},
    "users.delete":     set(),
    "users.export":     {ADMIN, FINANCE},
    "jobs.view":        {ADMIN, SUPPORT},
    "jobs.purge":       {ADMIN},
    "feedback.view":    {ADMIN, SUPPORT},
    "system.view":      {ADMIN},
    "audit.view":       {ADMIN},
    "staff.view":       {ADMIN},
    "staff.manage":     set(),
    "institutions.view":   {ADMIN, SUPPORT, FINANCE},
    "institutions.manage": {ADMIN},
    "research.view":    {ADMIN, SUPPORT, FINANCE},
    "research.manage":  {ADMIN},                 # quote, assign, decline, record refunds
    "research.work":    {SPECIALIST},            # only requests assigned to them
    "academy.view":     {ADMIN, SUPPORT, FINANCE},
    "academy.manage":   {ADMIN},                 # categories, instructors, publishing, enrolling people
    "plans.view":       {ADMIN, FINANCE},
    "plans.manage":     set(),          # Super Admin only: limits and plan changes affect every customer
}

# Dashboard sections and the permission each needs (the UI only shows what the role can open).
SECTIONS = [
    ("overview", "Overview", "overview.view"),
    ("users", "Users", "users.view"),
    ("plans", "Plans and limits", "plans.view"),
    ("institutions", "Institutions", "institutions.view"),
    ("research", "Research help", "research.view|research.work"),
    ("academy", "Academy", "academy.view"),
    ("jobs", "Processing", "jobs.view"),
    ("feedback", "Feedback", "feedback.view"),
    ("system", "System", "system.view"),
    ("staff", "Staff", "staff.view"),
    ("audit", "Audit log", "audit.view"),
]

BLOCKED_STATUSES = ("suspended", "banned")


def role_has(role: Optional[str], permission: str) -> bool:
    if role == SUPER_ADMIN:
        return True
    return bool(role) and role in PERMISSIONS.get(permission, set())


def permissions_for(role: Optional[str]) -> list[str]:
    return sorted(p for p in PERMISSIONS if role_has(role, p))


def sections_for(role: Optional[str]) -> list[dict]:
    return [{"id": sid, "label": label} for sid, label, perm in SECTIONS
            if any(role_has(role, p) for p in perm.split("|"))]


def is_owner_email(email: Optional[str]) -> bool:
    return bool(email) and email.strip().lower() in Config.SUPER_ADMIN_EMAILS


def role_of_user(user: Optional[dict]) -> Optional[str]:
    """The staff role of an account record, or None. Owner emails count only once the email is verified, so nobody
    can claim Super Admin by registering an unverified password account with the owner's address."""
    if not user or (user.get("account_status") or "active") in BLOCKED_STATUSES:
        return None
    if is_owner_email(user.get("email")) and user.get("email_verified"):
        return SUPER_ADMIN
    role = user.get("staff_role")
    return role if role in ROLES else None


def current_admin() -> Optional[dict]:
    """Who is using the admin dashboard right now, or None. Checked on every admin request."""
    from utils.session import is_admin
    if is_admin():   # break-glass operator login
        return {"kind": "operator", "role": SUPER_ADMIN, "uid": None, "email": None,
                "name": Config.ADMIN_USERNAME or "Operator", "actor": "operator:" + (Config.ADMIN_USERNAME or "admin")}
    if not session.get("uid"):
        return None
    from accounts import auth
    user, err = auth.current_user_record()
    if err or not user:
        return None
    role = role_of_user(user)
    if not role:
        return None
    return {"kind": "staff", "role": role, "uid": user["uid"], "email": user.get("email"),
            "name": user.get("name") or user.get("email"), "actor": "staff:" + user["uid"]}


def describe(admin: dict) -> dict:
    """What the dashboard page needs to know about the signed-in admin."""
    return {"name": admin["name"], "email": admin.get("email"), "kind": admin["kind"], "role": admin["role"],
            "role_label": ROLES[admin["role"]], "permissions": permissions_for(admin["role"]),
            "sections": sections_for(admin["role"])}
