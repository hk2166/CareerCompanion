#!/usr/bin/env python3
"""Checks that the app can send through Gmail with what's in .env.

    python scripts/check_gmail.py

Prints `ok: <detail>` and exits 0, or `error: <detail>` and exits 1. With an
App Password it logs in to Gmail and disconnects; with Google Cloud OAuth it
refreshes the token. Nothing is sent, and no secret is printed.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import gmail_client  # noqa: E402


def main():
    ok, detail = gmail_client.check_connection()
    print(f"{'ok' if ok else 'error'}: {detail}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
