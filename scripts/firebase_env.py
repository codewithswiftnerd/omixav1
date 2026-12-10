"""Turn the two things you download from Firebase into the three Railway variables Omixa needs.

    python scripts/firebase_env.py path/to/service-account.json path/to/web-config.txt

service-account.json  Firebase console > Project settings > Service accounts > Generate new private key.
web-config.txt        Firebase console > Project settings > General > Your apps > (web app) > SDK setup and
                      configuration > Config. Copy the whole `const firebaseConfig = { ... };` block into a
                      text file. Plain JSON works too.

It prints three lines. Paste them into Railway > your web service > Variables > Raw Editor, then deploy.
The service account goes in as base64 on one line, so Railway can't cut it short (multi-line JSON breaks there).

The output contains a private key: paste it into Railway and don't save it anywhere else, don't commit it.
"""
import base64
import json
import re
import sys

NEEDED_WEB = ("apiKey", "authDomain", "projectId", "appId")


def parse_web_config(text: str) -> dict:
    """Accepts the `const firebaseConfig = {...}` snippet from the console, or plain JSON."""
    text = text.strip()
    try:
        cfg = json.loads(text)
        if isinstance(cfg, dict):
            return cfg
    except ValueError:
        pass
    body = text[text.find("{") + 1: text.rfind("}")] if "{" in text else text
    cfg = {}
    for key, value in re.findall(r'["\']?([A-Za-z]+)["\']?\s*:\s*["\']([^"\']*)["\']', body):
        cfg[key] = value
    return cfg


def build(service_account_text: str, web_text: str) -> dict:
    sa = json.loads(service_account_text)
    for k in ("project_id", "private_key", "client_email"):
        if not sa.get(k):
            raise SystemExit(f"That service-account file has no '{k}'. Download it again from "
                             "Project settings > Service accounts > Generate new private key.")
    web = parse_web_config(web_text)
    missing = [k for k in NEEDED_WEB if not web.get(k)]
    if missing:
        raise SystemExit("The web config is missing: " + ", ".join(missing) +
                         ". Copy the whole firebaseConfig block from Project settings > General > Your apps.")
    if web["projectId"] != sa["project_id"]:
        raise SystemExit(f"The web config is for project '{web['projectId']}' but the service account is for "
                         f"'{sa['project_id']}'. Both must come from the same Firebase project.")
    one_line = json.dumps(sa, separators=(",", ":"))
    return {
        "FIREBASE_PROJECT_ID": sa["project_id"],
        "FIREBASE_SERVICE_ACCOUNT_JSON": base64.b64encode(one_line.encode()).decode(),
        "FIREBASE_WEB_CONFIG_JSON": json.dumps(web, separators=(",", ":")),
    }


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 1
    with open(argv[1], encoding="utf-8") as f:
        sa_text = f.read()
    with open(argv[2], encoding="utf-8") as f:
        web_text = f.read()
    for k, v in build(sa_text, web_text).items():
        print(f"{k}={v}")
    print("\n# Paste the three lines above into Railway > Variables > Raw Editor. Then delete the downloaded "
          "service-account file or keep it somewhere private: it is a password to your database.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
