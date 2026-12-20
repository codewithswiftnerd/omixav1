import base64
import json

import pytest

from scripts.firebase_env import build, parse_web_config

SNIPPET = """// Your web app's Firebase configuration
const firebaseConfig = {
  apiKey: "AIzaTEST",
  authDomain: "omixa-test.firebaseapp.com",
  projectId: "omixa-test",
  storageBucket: "omixa-test.appspot.com",
  messagingSenderId: "123",
  appId: "1:123:web:abc"
};"""
SA = {"type": "service_account", "project_id": "omixa-test", "private_key": "-----BEGIN PRIVATE KEY-----\nX\n-----END PRIVATE KEY-----\n",
      "client_email": "x@omixa-test.iam.gserviceaccount.com"}


def test_parses_console_snippet():
    cfg = parse_web_config(SNIPPET)
    assert cfg["apiKey"] == "AIzaTEST" and cfg["appId"] == "1:123:web:abc"


def test_build_outputs_single_line_values_the_app_can_read():
    out = build(json.dumps(SA, indent=2), SNIPPET)
    assert out["FIREBASE_PROJECT_ID"] == "omixa-test"
    assert "\n" not in out["FIREBASE_SERVICE_ACCOUNT_JSON"]
    assert json.loads(base64.b64decode(out["FIREBASE_SERVICE_ACCOUNT_JSON"]))["private_key"] == SA["private_key"]
    from accounts.store import _load_service_account
    assert _load_service_account(out["FIREBASE_SERVICE_ACCOUNT_JSON"])["client_email"] == SA["client_email"]
    assert json.loads(out["FIREBASE_WEB_CONFIG_JSON"])["authDomain"] == "omixa-test.firebaseapp.com"


def test_rejects_mismatched_projects():
    with pytest.raises(SystemExit):
        build(json.dumps({**SA, "project_id": "other"}), SNIPPET)
