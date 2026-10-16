#!/usr/bin/env bash
# One-shot Google Cloud setup for Gmail sending. Run it in Google Cloud Shell
# (shell.cloud.google.com), which is already signed in to gcloud:
#
#   bash gcp_setup.sh
#
# Automated: creating the project and enabling the Gmail API.
# Manual (~3 min): the consent screen and the OAuth client. gcloud has no
# command for those on a personal account, so the script prints the exact
# console links and waits for you.
# Then it runs the consent flow and prints GOOGLE_CLIENT_ID,
# GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN for your .env.
#
# Scope is gmail.send only: the token can send as you, never read your mail.

set -euo pipefail

SCOPE="https://www.googleapis.com/auth/gmail.send"
# Desktop OAuth clients accept any loopback redirect without registering it.
# Cloud Shell can't receive it, so you paste the URL back in by hand instead.
REDIRECT_URI="http://localhost:8085"

bold()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
pause() { read -rp $'\nPress Enter when done... ' _; }

ACCOUNT="$(gcloud config get-value account 2>/dev/null || true)"
if [ -z "$ACCOUNT" ]; then
  echo "gcloud isn't signed in. Run: gcloud auth login"
  exit 1
fi
echo "gcloud account: $ACCOUNT"

# ── 1. Project ──────────────────────────────────────────────────────────────
DEFAULT_ID="outreach-pipeline-$(( RANDOM % 9000 + 1000 ))"
read -rp "Project ID to create or reuse [$DEFAULT_ID]: " PROJECT_ID
PROJECT_ID="${PROJECT_ID:-$DEFAULT_ID}"

if gcloud projects describe "$PROJECT_ID" >/dev/null 2>&1; then
  echo "Reusing existing project $PROJECT_ID"
else
  bold "1/5  Creating project $PROJECT_ID"
  gcloud projects create "$PROJECT_ID" --name="Outreach Pipeline"
fi
gcloud config set project "$PROJECT_ID" >/dev/null

# ── 2. Gmail API ────────────────────────────────────────────────────────────
bold "2/5  Enabling the Gmail API"
gcloud services enable gmail.googleapis.com
echo "Done."

AUTH="https://console.cloud.google.com/auth"
Q="?project=$PROJECT_ID"

# ── 3. Consent screen (manual) ──────────────────────────────────────────────
bold "3/5  Consent screen -- do this in the console"
cat <<EOF
Open: $AUTH/overview$Q
  -> Get started
  -> App name: Outreach Pipeline   User support email: your address
  -> Audience: External
       (Sending from a Google Workspace address in this same org? Pick
        Internal instead: no test users, no token expiry, no warning screen.)
  -> Contact email: your address -> agree -> Create
EOF
pause

# ── 4. Scope + publish (manual) ─────────────────────────────────────────────
bold "4/5  Scope and audience"
cat <<EOF
Open: $AUTH/scopes$Q
  -> Add or remove scopes -> search "gmail.send" -> tick .../auth/gmail.send
  -> Update -> Save

Open: $AUTH/audience$Q        (skip if you picked Internal)
  -> Publish app -> Confirm
       Recommended. While the app is in "Testing", Google kills the refresh
       token after 7 days and sending silently stops. Publishing an
       unverified personal app is allowed; you just get a warning screen
       when you approve it.
     If you'd rather stay in Testing: Test users -> Add users -> the Gmail
     you'll send from. Then re-run this script every 7 days.
EOF
pause

# ── 5. OAuth client (manual) ────────────────────────────────────────────────
bold "5/5  OAuth client"
cat <<EOF
Open: $AUTH/clients$Q
  -> Create client -> Application type: Desktop app -> name it anything
  -> Create
  -> Copy the Client ID and Client secret NOW. Google only shows the
     secret once.
EOF
read -rp $'\nClient ID: ' CLIENT_ID
read -rsp "Client secret (typing is hidden): " CLIENT_SECRET; echo
if [ -z "$CLIENT_ID" ] || [ -z "$CLIENT_SECRET" ]; then
  echo "Both the client ID and the secret are required."
  exit 1
fi

# ── Consent + token exchange ────────────────────────────────────────────────
bold "Getting your refresh token"
export CLIENT_ID CLIENT_SECRET SCOPE REDIRECT_URI PROJECT_ID
# Process substitution (not a heredoc on stdin) so input() still reads the
# terminal. Standard library only, so nothing needs installing.
python3 <(cat <<'PY'
import json, os, secrets, sys, urllib.error, urllib.parse, urllib.request

cid = os.environ["CLIENT_ID"].strip()
csec = os.environ["CLIENT_SECRET"].strip()
redirect = os.environ["REDIRECT_URI"]
state = secrets.token_urlsafe(16)

url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
    "client_id": cid, "redirect_uri": redirect, "response_type": "code",
    "scope": os.environ["SCOPE"], "access_type": "offline",
    "prompt": "consent", "state": state,
})

print("a) Open this link and sign in with the Gmail you'll SEND from:\n")
print(url)
print("""
b) "Google hasn't verified this app" is expected for a personal app:
   Advanced -> Go to Outreach Pipeline (unsafe) -> Continue.
c) You end up on a localhost page that FAILS to load ("This site can't
   be reached"). That's expected. Copy the whole URL from the address bar.
""")
pasted = input("Paste that URL here: ").strip()

params = urllib.parse.parse_qs(urllib.parse.urlparse(pasted).query)
if "error" in params:
    err = params["error"][0]
    hint = (" -- the app is in Testing and this Gmail isn't on the Test users "
            "list (step 4)" if err == "access_denied" else "")
    sys.exit(f"\nGoogle returned an error: {err}{hint}")
if "code" in params:
    if params.get("state", [""])[0] != state:
        sys.exit("\nThat URL is from a different attempt. Run the script again.")
    code = params["code"][0]
else:
    code = pasted  # they pasted just the code value

body = urllib.parse.urlencode({
    "code": code, "client_id": cid, "client_secret": csec,
    "redirect_uri": redirect, "grant_type": "authorization_code",
}).encode()
try:
    with urllib.request.urlopen("https://oauth2.googleapis.com/token", body,
                                timeout=30) as resp:
        token = json.load(resp)
except urllib.error.HTTPError as e:
    detail = e.read().decode(errors="replace")
    hint = ("\nThe client ID or secret is wrong. Check for stray spaces."
            if "invalid_client" in detail else
            "\nThe code expired or was already used. Run the script again."
            if "invalid_grant" in detail else "")
    sys.exit(f"\nToken exchange failed ({e.code}): {detail}{hint}")

refresh = token.get("refresh_token")
if not refresh:
    sys.exit("\nGoogle didn't return a refresh token. Remove 'Outreach Pipeline' at "
             "https://myaccount.google.com/permissions and run this again.")

line = "=" * 70
print(f"""
{line}
Success. Paste these into .env on your Mac (and into Render if you use it):

GOOGLE_CLIENT_ID={cid}
GOOGLE_CLIENT_SECRET={csec}
GOOGLE_REFRESH_TOKEN={refresh}
SENDER_EMAIL=<the Gmail address you just approved with>
{line}

Then restart the app (./start.sh). The dashboard's Gmail status should
turn green.

Keep these secret: the refresh token can send email as you until you
revoke it at https://myaccount.google.com/permissions
Project: {os.environ["PROJECT_ID"]}
""")
PY
)
