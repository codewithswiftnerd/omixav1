"""
Send ONE plain-text email through the configured mail server (Resend or SMTP).

  python scripts/send_custom_email.py you@example.com "Subject line" "Message body"

Quote the subject and body. Use \\n for a new line inside the body, for example:
  python scripts/send_custom_email.py you@example.com "Welcome to Omixa" "Hi there,\\n\\nThanks for signing up.\\n\\nEmmanuel"

On Railway, run it in the service console:
  python scripts/send_custom_email.py you@example.com "Subject" "Body"

Exit code 0 = the mail server accepted the message. Secrets are never printed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("FLASK_ENV", "development")   # this tool does not need the production secret-key check

from utils import mailer  # noqa: E402


def main() -> int:
    if len(sys.argv) != 4:
        print('Usage: python scripts/send_custom_email.py you@example.com "Subject" "Body"')
        return 2
    to, subject, body = sys.argv[1].strip(), sys.argv[2].strip(), sys.argv[3]
    body = body.replace("\\n", "\n")          # let \n in the command line mean a new line

    if not mailer.valid_address(to):
        print("That recipient address is not valid.")
        return 2
    if not subject:
        print("The subject cannot be empty.")
        return 2

    problems = mailer.config_problems()
    if problems:
        for p in problems:
            print(" -", p)
        return 2

    result = mailer.send_email(to, subject, body)
    if result.ok:
        print("The mail server accepted the message. Check the inbox (and spam folder) of the recipient.")
        return 0
    print(f"Sending failed: {result.code} - {result.detail}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
