#!/usr/bin/env python3
"""One-time Gmail OAuth consent -> a refresh token (the advanced sending
route; the default is a Gmail App Password, set up by ./setup.sh).

Run this ONCE on your own machine. It opens a browser, you approve, and the
server then refreshes access tokens on its own -- no browser needed again.

    python3 scripts/gmail_auth.py path/to/client_secret.json --write-env
        saves GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN
        into .env without printing them (what ./setup.sh runs)
    python3 scripts/gmail_auth.py path/to/client_secret.json
        prints the three values to paste into .env yourself

Scope is gmail.send only: this can send mail as you and cannot read it.
"""

import json
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

sys.path.insert(0, str(Path(__file__).resolve().parent))

import envfile  # noqa: E402

SCOPES = ["https://www.googleapis.com/auth/gmail.send"]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    write_env = "--write-env" in argv
    paths = [a for a in argv if a != "--write-env"]
    if len(paths) != 1:
        print(__doc__)
        print("ERROR: pass the path to the OAuth client JSON you downloaded "
              "from Google Cloud Console (SETUP.md step 6).")
        sys.exit(1)

    secrets_path = Path(paths[0]).expanduser()
    if not secrets_path.exists():
        print(f"ERROR: {secrets_path} not found.")
        sys.exit(1)

    data = json.loads(secrets_path.read_text())
    block = data.get("installed") or data.get("web") or {}
    client_id = block.get("client_id", "")
    client_secret = block.get("client_secret", "")
    if not client_id:
        print("ERROR: that file does not look like an OAuth client JSON. "
              "It must contain an 'installed' or 'web' key.")
        sys.exit(1)

    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), SCOPES)
    # port=0 picks a free port; the redirect URI must be a loopback address,
    # which is what "Desktop app" client type allows by default.
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")

    if not creds.refresh_token:
        print("\nNo refresh token returned. Revoke the app's access at "
              "https://myaccount.google.com/permissions and run this again "
              "-- Google only issues a refresh token on first consent.")
        sys.exit(1)

    if write_env:
        for key, value in (("GOOGLE_CLIENT_ID", client_id),
                           ("GOOGLE_CLIENT_SECRET", client_secret),
                           ("GOOGLE_REFRESH_TOKEN", creds.refresh_token)):
            envfile.set_value(envfile.ENV_FILE, key, value)
        print("Saved GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, "
              "GOOGLE_REFRESH_TOKEN to .env")
        return

    print("\n" + "=" * 68)
    print("Add these to your .env (and to Render's Environment tab):\n")
    print(f"GOOGLE_CLIENT_ID={client_id}")
    print(f"GOOGLE_CLIENT_SECRET={client_secret}")
    print(f"GOOGLE_REFRESH_TOKEN={creds.refresh_token}")
    print("=" * 68)
    print("\nKeep these secret. The refresh token can send email as you until "
          "you revoke it.")


if __name__ == "__main__":
    main()
