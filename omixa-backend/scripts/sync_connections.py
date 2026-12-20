"""Background sync for Google Forms / Kobo connections (Omixa Pro).

Run every few minutes (Railway cron: `python scripts/sync_connections.py`, schedule */5 * * * *). Each connection
with auto-clean on is synced when OMIXA_CONNECTOR_SYNC_MINUTES have passed since its last sync, for owners who are
still Pro. Safe to run more often: connections that aren't due are skipped.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402  (sets up config, DB and the account store)
from connectors.sync import sync_due  # noqa: E402

if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        n = sync_due()
    print(f"synced {n} connection(s)")
