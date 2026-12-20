# Plans, limits and plan changes

## Where the numbers live

1. **Defaults:** `config.py`, overridable with Railway variables. Examples: `OMIXA_QNR_FREE_MAX_LIVE`, `OMIXA_QNR_FREE_RESPONSES_PER_MONTH`, `OMIXA_CREDITS_FREE_PER_DAY` and `OMIXA_FREE_MAX_UPLOAD_MB`.
2. **Admin changes:** go to /admin, then **Plans and limits**. Only a Super Admin can make changes; Administrators and Finance can see the page. Changes are stored in Firestore at `settings/plans` and apply within about 15 seconds on every worker.
3. **Plan changes (transitions):** stored in Firestore at `plan_transitions/*`. They are the only way to take something away from Free.

Every check in the code goes through `accounts/features.py` (`can()` and `limit()`), so the API enforces the same rules as the pages.

## What an admin can do at once

- Raise any limit, for Free or Pro.
- Make a Pro-only feature free.

## What needs a plan change (at least 30 days' notice)

- Moving a free feature to Pro.
- Lowering a Free limit.

When you announce a change:

- It takes effect on the date you pick, at least 30 days after the announcement.
- Accounts that already used the feature, or had an account for a limit change, before the announcement:
  - get an email (when SMTP is configured) and a personal notice in the app;
  - keep the old terms until the grace date you choose, or for good;
  - have this recorded on their account (`users/<uid>.grace`) and in `transition_notices/*`, including whether the email was accepted and when they read the notice.
- Everyone else on Free sees a general notice in the app.
- Cancelling a change restores the old terms for everyone and tells the people who were notified.
- You can give one account longer, or keep it on the old terms for good: open the user in **Users**, then choose **Extend old terms**.

Nothing runs on a timer. A change takes effect by comparing its date with the clock on every check, so there is no job that can fail.

## Never paid, never part of a plan change

- Downloading your questionnaire responses (CSV and Excel)
- Downloading your cleaned file
- Exporting your account

Both the settings code and the plan-change code refuse these.

## Audit

Every change shows in **Audit log**, under **Plan changes**. The audit log is in the SQL database. On SQLite, it resets when Railway redeploys. The plan changes themselves are kept in Firestore.

## Tests

- `tests/test_plan_changes.py`
- `tests/test_plans_pilot.py`

## Billing (Paystack)

- **Plans:** Pro monthly, Pro yearly and Team. Checkout always goes through Paystack.
- **Activating Pro:** happens only after Paystack confirms the payment, either through the signed webhook or a server-side verify on return. It's recorded once per payment reference.
- **Renewals:** Paystack charges the card. Each `charge.success` extends Pro from the current end date.
- **Failed payments:** recorded and emailed at most once a day. Pro continues until the paid period ends.
- **Cancel or not renewing:** Pro continues to the end of the paid period, then the account returns to Free. Nothing is deleted.
- **Switching plans** (monthly ↔ yearly, or to Team), from the pricing page:
  - You can't buy the plan you're already on.
  - The new plan's period starts when the current one ends, so no paid days are lost.
  - Once the first payment succeeds, the old Paystack subscription is switched off, so you're never billed twice.
  - If Paystack can't be reached, the switch-off is retried on the next webhook and by the daily job (`scripts/send_expiry_reminders.py`).
  - Webhooks for the closed subscription are ignored.
- **Admin override ("Give free Pro"):** adds Pro until a date, with a reason (pilot, making up for a problem, partner or staff) and a note. Both are audited. A paid plan underneath is never changed.

## Tests

- `tests/test_plan_switch.py`
- `tests/test_pro_accounts.py`

## Naira passes and fixed-price expert help (December 2026)

Pro is sold as **one-off naira passes**, paid through Paystack's normal checkout (bank transfer, USSD, card, Opay), never renewing:

| Pass | Example price | Length |
|---|---|---|
| 1-month pass | ₦3,000 | 30 days |
| Project pass | ₦15,000 | 180 days |
| 1-year pass | ₦25,000 | 365 days |

- Code: `accounts/prices.py` (the price list, Firestore `settings/prices`), `accounts/passes.py` (checkout and webhook), `POST /api/billing/pass` with `{"pass": "month"|"project"|"year"}`, return at `/api/billing/pass/return`.
- A paid pass sets `users/<uid>.pass_until`; entitlements show plan `pro_pass` while it runs. Buying again adds time on top. The webhook checks the amount and claims each payment reference once.
- Someone whose Pro subscription renews by itself can't buy a pass (409), so nobody pays twice.
- **Monthly/yearly auto-renew is off by default.** Turn it back on in Admin > Plans > Prices (or `OMIXA_SUBSCRIPTIONS_ON=1`). Existing subscribers keep renewing either way.
- Expert help packages (Methodology check, Chapter 4 analysis, Results explained, Full project review) are priced in the same list. Choosing one skips the quote and goes straight to payment; price 0 hides a package. "Something else" still gets a quote.
- All prices are **examples** until a Super Admin changes them in Admin > Plans > Prices (changes are audited).
