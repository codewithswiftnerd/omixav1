# Omixa Institutions

## For the UniPort pilot

1. Ask the person who will run it at UniPort (for example someone in the registrar's office or the department head) to sign in to getomixa.com once.
2. In /admin, open **Institutions**, then **Add an institution**:
   - name: University of Port Harcourt
   - start as: **Pilot**
   - seats: for example 100
   - end date: 12 weeks from now
3. Open the institution. Under **Appoint an institution admin**, enter that person's email.
4. They open **My university** in their dashboard. There they:
   - add faculties and departments;
   - make invite links (lecturers, supervisors, students);
   - share the links, for example in class WhatsApp groups.
5. Each person who joins with a free seat gets Omixa Pro until the pilot's end date. If every seat is taken, people still join, but on Free. The admin can move seats between people.
6. To end the pilot, set the status to **Ended**. To pause it, use **Paused**. People keep their accounts and everything in them; only the university Pro stops.
7. When the university pays, use **Record a payment**: amount, invoice or transfer reference, and the date it's paid up to. The institution becomes **Active** and Pro continues to that date.

## Roles inside a university

| Role | Can |
|---|---|
| Institution admin | Everything for their university: departments, people, roles, seats, invite links, dashboards |
| Lecturer | Invite students to their department, assign supervisors, see their department's people and usage counts |
| Supervisor | See the people assigned to them |
| Student | See their own membership, and leave |

## Privacy

A university sees each member's name, email, role, department and seat, plus usage **counts**: questionnaires, responses this month, cleans this month and research projects. It never sees questionnaire content, responses or files.

People own their data and keep it if they leave or are removed. A person belongs to one university at a time.

## Isolation

Every API call is checked against the caller's own membership. Another institution's ids always return 404. This is covered by `tests/test_institutions.py::test_counts_only_and_isolation`.

## Billing

Universities pay by invoice. Omixa staff record each payment in the admin dashboard. Seats and end dates are set by staff, and every change is in the audit log under **Institutions**.

## Data

Stored in Firestore: `institutions`, `inst_units`, `inst_members`, `inst_invites` and `inst_payments`. On each user's account: `institution`, `inst_role` and `inst_seat_until`.

## Not built yet

- A self-serve "register your university" form. Universities are added by Omixa staff during pilots.
- Automatic joining by email domain. Domains are stored for this.
- Emailing invite links from Omixa. For now, admins copy the links and share them.
