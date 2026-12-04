#!/usr/bin/env bash
# Sets up CareerCompanion on this machine. From this folder, run:
#
#   ./setup.sh
#
# It walks through eight short steps: an older copy to import, Python, the
# packages, AI keys, storage, contacts, Gmail and (optionally) LinkedIn.
# Safe to re-run: anything already done is skipped, and a value already in
# .env is never overwritten (edit .env to change one). Setup only clears a
# placeholder, a lone Supabase value or leftover OAuth values, on purpose.
#
# Secrets are typed hidden, saved to .env through scripts/envfile.py on
# stdin, and never printed or passed as command-line arguments.
#
# Written for macOS's built-in bash 3.2 as well as Linux bash.

if [ -z "${BASH_VERSION:-}" ]; then
  echo "Run this with bash:  ./setup.sh"
  exit 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PY="$ROOT/.venv/bin/python"
ENV_FILE="${CAREER_ENV_FILE:-$ROOT/.env}"   # CAREER_ENV_FILE: tests only
PY_SYS=""   # the Python 3.11/3.12 that builds .venv (step 1)
GMAIL_STATE=""  # step 6 outcome: ok, failed, or empty when not checked

# ── Helpers ────────────────────────────────────────────────────────────────

say() { printf '%s\n' "$*"; }

warn() { printf '  ! %s\n' "$*"; }

header() {
  printf '\n== [%s/7] %s ==\n' "$1" "$2"
}

# trim TEXT: prints TEXT without leading or trailing whitespace.
trim() {
  local s=$1
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "$s"
}

# ask VAR "prompt": reads one line into VAR. When input runs out (no
# terminal, or Ctrl-D) setup stops and says what's left, instead of looping.
ask() {
  local __ask_reply=""
  printf '%s ' "$2"
  if ! IFS= read -r __ask_reply; then
    printf '\n'
    [ -n "$__ask_reply" ] || stop_no_input
  elif [ ! -t 0 ]; then
    printf '\n'   # piped input isn't echoed, so end the prompt's line
  fi
  printf -v "$1" '%s' "$(trim "$__ask_reply")"
}

# ask_secret VAR "prompt": like ask, but the typing isn't shown.
ask_secret() {
  local __ask_secret=""
  printf '%s ' "$2"
  if ! IFS= read -r -s __ask_secret; then
    printf '\n'
    [ -n "$__ask_secret" ] || stop_no_input
  else
    printf '\n'
  fi
  printf -v "$1" '%s' "$(trim "$__ask_secret")"
}

# yes_no DEFAULT "prompt": DEFAULT is y or n and is used for a bare Enter.
yes_no() {
  local answer
  ask answer "$2"
  case "$answer" in
    [Yy]|[Yy][Ee][Ss]) return 0 ;;
    [Nn]|[Nn][Oo]) return 1 ;;
    *) [ "$1" = y ] ;;
  esac
}

# open_url URL: opens it in the browser, and always prints it as well, for
# machines with no browser to open (a server, an SSH session).
open_url() {
  say "  Opening $1"
  if [ "$(uname -s)" = Darwin ] && command -v open >/dev/null 2>&1; then
    open "$1" >/dev/null 2>&1 && return 0
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$1" >/dev/null 2>&1 && return 0
  fi
  say "  (Couldn't open a browser here; copy the link above into one.)"
}

# The Python that runs the .env helper: the project's own once it exists.
env_py() {
  if [ -x "$VENV_PY" ]; then
    printf '%s' "$VENV_PY"
  elif [ -n "$PY_SYS" ]; then
    printf '%s' "$PY_SYS"
  else
    command -v python3 2>/dev/null
  fi
}

# env_get KEY: prints KEY's value in .env (empty when unset).
env_get() {
  local py
  py="$(env_py)"
  [ -n "$py" ] || return 0
  "$py" "$ROOT/scripts/envfile.py" get "$1"
}

# env_set KEY VALUE: saves KEY=VALUE in .env. The value goes on stdin
# (printf is a bash builtin), so it never appears in a process listing.
env_set() {
  local py
  py="$(env_py)"
  if [ -z "$py" ] || ! printf '%s' "$2" | "$py" "$ROOT/scripts/envfile.py" set "$1"; then
    say "  Couldn't save $1 to .env. Fix the error above and run ./setup.sh again."
    exit 1
  fi
}

# have KEY [quiet]: true when KEY has a value in .env or is exported in
# this shell. A shell value wins over .env when the app starts, so say so.
have() {
  local key=$1 file shell
  file="$(env_get "$key")"
  shell="$(printenv "$key" 2>/dev/null)"
  if [ -n "$shell" ]; then
    if [ "$2" != quiet ]; then
      if [ -z "$file" ]; then
        say "  $key was found in your shell environment; the app will use it."
      elif [ "$shell" != "$file" ]; then
        say "  Note: $key is also exported in your shell, and the app uses that value over the one in .env."
      fi
    fi
    return 0
  fi
  [ -n "$file" ]
}

# value_of KEY: the value the app will see -- the shell's, else .env's.
# Only for values that aren't secret (an email address, a URL).
value_of() {
  local v
  v="$(printenv "$1" 2>/dev/null)"
  [ -n "$v" ] || v="$(env_get "$1")"
  printf '%s' "$v"
}

# normalize_path RAW: a folder path as typed or dragged into Terminal ->
# the plain path. Trims whitespace, drops one pair of surrounding quotes,
# turns \<char> into <char>, expands a leading ~ and drops a trailing /.
normalize_path() {
  local p out c q
  p="$(trim "$1")"
  q="${p:0:1}"
  if [ ${#p} -ge 2 ] && { [ "$q" = "'" ] || [ "$q" = '"' ]; } \
      && [ "${p:$((${#p} - 1))}" = "$q" ]; then
    p="${p:1:$((${#p} - 2))}"
  fi
  out=""
  while [ -n "$p" ]; do
    c="${p:0:1}"
    p="${p:1}"
    if [ "$c" = "\\" ] && [ -n "$p" ]; then
      c="${p:0:1}"
      p="${p:1}"
    fi
    out="$out$c"
  done
  case "$out" in
    "~") out="$HOME" ;;
    "~/"*) out="$HOME/${out#"~/"}" ;;
  esac
  while [ ${#out} -gt 1 ] && [ "${out%/}" != "$out" ]; do
    out="${out%/}"
  done
  printf '%s\n' "$out"
}

# Values the older .env.example shipped. A copy imported from an older
# version may still hold them, and they would read as real settings.
is_placeholder() {
  case "$1" in
    "https://YOUR-PROJECT.supabase.co" | your_service_role_key | \
    sk-ant-your-key | sk-your-openai-key | sk-your-deepseek-key | \
    your_enrich_so_key | your_prospeo_key | \
    xxxxx.apps.googleusercontent.com | your_client_secret | \
    your_refresh_token | you@gmail.com | "abcd efgh ijkl mnop")
      return 0 ;;
  esac
  return 1
}

clear_placeholders() {
  local key value cleared=""
  for key in SUPABASE_URL SUPABASE_SERVICE_KEY ANTHROPIC_API_KEY \
      OPENAI_API_KEY DEEPSEEK_API_KEY ENRICH_API_KEY PROSPEO_API_KEY \
      GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET GOOGLE_REFRESH_TOKEN \
      SENDER_EMAIL GMAIL_APP_PASSWORD; do
    value="$(env_get "$key")"
    if is_placeholder "$value"; then
      env_set "$key" ""
      cleared="$cleared $key"
    fi
  done
  value=""
  [ -z "$cleared" ] || say "  Cleared example values left in .env:$cleared"
}

python_version() {
  "$1" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null
}

gmail_configured() {
  have SENDER_EMAIL quiet \
    && { have GMAIL_APP_PASSWORD quiet || have GOOGLE_REFRESH_TOKEN quiet; }
}

# Prints what setup still needs, one line each (nothing when all is done).
missing_items() {
  if [ ! -x "$VENV_PY" ]; then
    say "  - Python 3.11/3.12 and the packages (steps 1-2)."
    return
  fi
  have ANTHROPIC_API_KEY quiet || have OPENAI_API_KEY quiet \
    || have DEEPSEEK_API_KEY quiet \
    || say "  - an AI key: Claude, OpenAI or DeepSeek (step 3). Nothing can be drafted without one."
  have ENRICH_API_KEY quiet \
    || say "  - ENRICH_API_KEY (step 5). Without it nothing can be sent."
  if [ "$GMAIL_STATE" = failed ]; then
    say "  - Gmail (step 6): saved, but the login check failed. Sending stays off until it works."
  elif ! gmail_configured; then
    say "  - Gmail (step 6). Sending stays off until it's connected."
  fi
}

stop_no_input() {
  local todo
  say ""
  say "Setup stopped: no more input."
  todo="$(missing_items)"
  if [ -n "$todo" ]; then
    say "Still to do:"
    say "$todo"
  fi
  say "Run ./setup.sh again to finish. Steps already done are skipped."
  exit 1
}

on_interrupt() {
  [ -t 0 ] && stty echo 2>/dev/null
  printf '\nSetup stopped. Run ./setup.sh again to pick up where you left off.\n'
  exit 130
}

# ── Step 0: an older copy ──────────────────────────────────────────────────

# import_item OLD NAME: copies OLD/NAME here, asking before replacing ours.
import_item() {
  local old=$1 name=$2 backup
  [ -e "$old/$name" ] || return 1
  if [ -e "$ROOT/$name" ]; then
    if ! yes_no n "  $name already exists here. Replace yours? [y/N]"; then
      say "  Kept your $name."
      return 0
    fi
    backup="$ROOT/.setup-backup/$(date +%Y%m%d-%H%M%S)"
    if ! mkdir -p "$backup" || ! mv "$ROOT/$name" "$backup/"; then
      warn "Couldn't move your $name aside, so it was kept."
      return 0
    fi
    say "  Moved yours to ${backup#"$ROOT/"}/$name"
  fi
  if cp -Rp "$old/$name" "$ROOT/$name"; then
    say "  Copied $name"
  else
    warn "Some of $name couldn't be copied (see above)."
  fi
  return 0
}

step_import() {
  header 0 "Older copy"
  local raw old f found=""
  say "Updating from an older copy of CareerCompanion? Its keys, sent history,"
  say "CV and saved resume can come across, so nobody is emailed twice."
  while :; do
    ask raw "Drag its folder here and press Enter, or just press Enter to skip:"
    old="$(normalize_path "$raw")"
    if [ -z "$old" ]; then
      say "  Skipped."
      return 0
    fi
    if [ ! -d "$old" ]; then
      say "  Can't find a folder at: $old"
      continue
    fi
    if [ "$(cd "$old" && pwd -P)" = "$(cd "$ROOT" && pwd -P)" ]; then
      say "  That's this folder. Drag in the older copy's folder instead."
      continue
    fi
    break
  done
  import_item "$old" .env && found=1
  import_item "$old" data && found=1
  import_item "$old" profile && found=1
  for f in "$old"/client_secret*.json; do
    [ -f "$f" ] || continue
    import_item "$old" "$(basename "$f")" && found=1
  done
  import_item "$old" .linkedin_profile && found=1
  [ -n "$found" ] || say "  Nothing to bring over in $old (no .env, data, profile, client_secret*.json or .linkedin_profile)."
}

# ── Step 1: Python ─────────────────────────────────────────────────────────

find_python() {
  local c v
  for c in python3.12 python3.11 /opt/homebrew/bin/python3.12 \
      /opt/homebrew/bin/python3.11 /usr/local/bin/python3.12 \
      /usr/local/bin/python3.11 python3; do
    command -v "$c" >/dev/null 2>&1 || continue
    v="$(python_version "$c")"
    case "$v" in
      3.11|3.12)
        PY_SYS="$(command -v "$c")"
        return 0 ;;
    esac
  done
  return 1
}

no_python() {
  say "No Python 3.11 or 3.12 found (CareerCompanion is tested on those two)."
  if [ "$(uname -s)" = Darwin ]; then
    if command -v brew >/dev/null 2>&1; then
      if yes_no y "Install Python 3.12 with Homebrew now (brew install python@3.12)? [Y/n]"; then
        brew install python@3.12 && find_python && return 0
        say "Homebrew didn't finish. Run: brew install python@3.12"
      fi
    else
      say "Install it from https://www.python.org/downloads/macos/"
      say "(or install Homebrew from https://brew.sh, then: brew install python@3.12)"
    fi
  elif command -v apt-get >/dev/null 2>&1; then
    say "Install it with:  sudo apt install python3.12 python3.12-venv"
  elif command -v dnf >/dev/null 2>&1; then
    say "Install it with:  sudo dnf install python3.12"
  else
    say "Install Python 3.12 with your system's package manager."
  fi
  say "Then run ./setup.sh again."
  exit 1
}

step_python() {
  header 1 "Python"
  local v
  if [ -x "$VENV_PY" ]; then
    v="$(python_version "$VENV_PY")"
    case "$v" in
      3.11|3.12)
        say "  .venv already uses Python $v."
        return 0 ;;
    esac
    say "  .venv uses Python ${v:-(broken)}, which isn't supported. Rebuilding it."
    rm -rf "$ROOT/.venv"
  elif [ -e "$ROOT/.venv" ]; then
    say "  .venv is incomplete. Rebuilding it."
    rm -rf "$ROOT/.venv"
  fi
  find_python || no_python
  say "  Using $PY_SYS (Python $(python_version "$PY_SYS"))."
}

# ── Step 2: packages ───────────────────────────────────────────────────────

step_packages() {
  header 2 "Packages"
  if [ ! -x "$VENV_PY" ]; then
    say "  Creating .venv ..."
    if ! "$PY_SYS" -m venv "$ROOT/.venv" </dev/null; then
      rm -rf "$ROOT/.venv"
      say "  Couldn't create .venv."
      if command -v apt-get >/dev/null 2>&1; then
        say "  On Debian/Ubuntu this needs:  sudo apt install python3.12-venv"
      fi
      exit 1
    fi
  fi
  say "  Installing packages (a few minutes the first time) ..."
  if ! "$VENV_PY" -m pip install --quiet --disable-pip-version-check \
      -r "$ROOT/requirements.txt" </dev/null; then
    say "  Package install failed (see above). Check your internet connection"
    say "  and run ./setup.sh again."
    exit 1
  fi
  say "  Packages are installed."
}

# ── Step 3: AI keys ────────────────────────────────────────────────────────

# ask_key KEY "label" URL [why]: asks for KEY unless it's set already.
# Returns 0 when KEY ends up set, 1 when skipped.
ask_key() {
  local key=$1 label=$2 url=$3 value
  if have "$key"; then
    say "  $label: already set."
    return 0
  fi
  say "  $label: get a key at $url"
  ask_secret value "  Paste it (hidden), or press Enter to skip:"
  if [ -z "$value" ]; then
    say "  Skipped.${4:+ $4}"
    return 1
  fi
  env_set "$key" "$value"
  value=""
  say "  Saved $key."
  return 0
}

ensure_env_file() {
  [ -f "$ENV_FILE" ] && return 0
  # .env.example ships with every secret empty, so nothing reads as set.
  cp "$ROOT/.env.example" "$ENV_FILE" && chmod 600 "$ENV_FILE" \
    && say "  Created .env from .env.example."
}

# key_status KEY "label": one status line for a key, without asking.
key_status() {
  if have "$1"; then
    say "  $2: set."
  else
    say "  $2: not set."
  fi
}

step_ai_keys() {
  header 3 "AI keys"
  ensure_env_file
  clear_placeholders
  local any
  # Done once any provider has a key; a re-run doesn't ask for the others.
  if have ANTHROPIC_API_KEY quiet || have OPENAI_API_KEY quiet \
      || have DEEPSEEK_API_KEY quiet; then
    key_status ANTHROPIC_API_KEY "Claude (Anthropic)"
    key_status OPENAI_API_KEY "OpenAI"
    key_status DEEPSEEK_API_KEY "DeepSeek"
    say "  (To add or change a key, edit .env.)"
    return 0
  fi
  say "Emails are drafted, and CVs read, by an AI model. Add a key for at least"
  say "one provider; if one fails, the next one with a key takes over."
  while :; do
    any=""
    ask_key ANTHROPIC_API_KEY "Claude (Anthropic)" \
      "https://console.anthropic.com/settings/keys" && any=1
    ask_key OPENAI_API_KEY "OpenAI" \
      "https://platform.openai.com/api-keys" && any=1
    ask_key DEEPSEEK_API_KEY "DeepSeek" \
      "https://platform.deepseek.com/api_keys" && any=1
    [ -n "$any" ] && return 0
    say ""
    say "  At least one AI key is needed. Paste one of the three to continue."
  done
}

# ── Step 4: storage ────────────────────────────────────────────────────────

local_data_in_use() {
  [ -d "$ROOT/data/db" ] && [ -n "$(ls -A "$ROOT/data/db" 2>/dev/null)" ]
}

# ask_supabase_key VAR: asks for the project's secret key (hidden) and asks
# again if the publishable key is pasted, which can't bypass row-level security.
ask_supabase_key() {
  local __sb_key
  while :; do
    ask_secret __sb_key "  Secret key (starts with sb_secret_; hidden):"
    case "$__sb_key" in
      sb_publishable_*)
        say "  That's the publishable key. This app needs a secret key:" \
          "Project Settings -> API Keys -> Secret keys." ;;
      *) break ;;
    esac
  done
  printf -v "$1" '%s' "$__sb_key"
  __sb_key=""
}

step_storage() {
  header 4 "Storage"
  local url key ref has_url="" has_key=""
  # config also takes the URL from NEXT_PUBLIC_SUPABASE_URL.
  { have SUPABASE_URL || have NEXT_PUBLIC_SUPABASE_URL; } && has_url=1
  # SUPABASE_SERVICE_KEY is the key's old name; config still reads it.
  { have SUPABASE_SECRET_KEY || have SUPABASE_SERVICE_KEY; } && has_key=1
  if [ -n "$has_url" ] && [ -n "$has_key" ]; then
    say "  Supabase: already set."
    return 0
  fi
  if [ -n "$has_url$has_key" ]; then
    say "  Only one of SUPABASE_URL and SUPABASE_SECRET_KEY is set. The app"
    say "  needs both (Supabase) or neither (local files)."
  elif local_data_in_use; then
    say "  Local files in data/db (already in use)."
    say "  To move to Supabase later, paste its .env block (Connect -> Copy"
    say "  all) into .env. Existing data isn't moved; Supabase starts empty."
    return 0
  else
    say "Your data (jobs, contacts, drafts, sent history) is kept in local files"
    say "under data/db. Supabase is an optional hosted database instead."
  fi

  if ! yes_no n "Use Supabase? [y/N]"; then
    # Clear a lone value in .env, or the app refuses to start.
    local k
    for k in SUPABASE_URL NEXT_PUBLIC_SUPABASE_URL SUPABASE_SECRET_KEY \
        SUPABASE_SERVICE_KEY; do
      [ -z "$(env_get "$k")" ] || env_set "$k" ""
    done
    if [ -n "$(printenv SUPABASE_URL)$(printenv NEXT_PUBLIC_SUPABASE_URL)$(printenv SUPABASE_SECRET_KEY)$(printenv SUPABASE_SERVICE_KEY)" ]; then
      warn "SUPABASE_URL or SUPABASE_SECRET_KEY is exported in your shell."
      warn "Remove it from your shell profile, or the app will refuse to start."
    fi
    say "  Using local files (data/db)."
    return 0
  fi

  say "  In your Supabase project, click Connect: its .env block lists"
  say "  SUPABASE_URL and SUPABASE_SECRET_KEY. Those two are all the app needs."
  say "  (No project yet? Create one at https://supabase.com/dashboard/projects.)"
  while :; do
    ask url "  Project URL (https://<ref>.supabase.co):"
    url="${url%/}"
    case "$url" in
      "") break ;;
      https://supabase.com/*|https://app.supabase.com/*)
        say "  That's the dashboard's address. The project URL is under" \
          "Project Settings -> Data API and looks like https://<ref>.supabase.co" ;;
      https://*) break ;;
      *) say "  The project URL starts with https://" ;;
    esac
  done
  ask_supabase_key key
  if [ -z "$url" ] || [ -z "$key" ]; then
    key=""
    say "  Both are needed, so nothing was saved. Using local files (data/db)."
    return 0
  fi
  env_set SUPABASE_URL "$url"
  env_set SUPABASE_SECRET_KEY "$key"
  key=""
  say "  Saved SUPABASE_URL and SUPABASE_SECRET_KEY."

  say "  Now create the tables, once:"
  case "$url" in
    https://*.supabase.co)
      ref="${url#https://}"
      ref="${ref%%.*}"
      open_url "https://supabase.com/dashboard/project/$ref/sql/new" ;;
    *)
      open_url "https://supabase.com/dashboard/projects"
      say "  Open your project's SQL Editor -> New query." ;;
  esac
  if command -v pbcopy >/dev/null 2>&1 && pbcopy <"$ROOT/supabase_schema.sql"; then
    say "  supabase_schema.sql is on your clipboard: paste it into the editor"
    say "  and click Run."
  else
    say "  Paste the whole of supabase_schema.sql (in this folder) into the"
    say "  editor and click Run."
  fi
  ask url "  Press Enter once it says Success."
}

# ── Step 5: contacts ───────────────────────────────────────────────────────

step_contacts() {
  header 5 "Contacts"
  # Done once enrich.so has a key; a re-run doesn't ask for Prospeo again.
  if have ENRICH_API_KEY quiet; then
    key_status ENRICH_API_KEY "enrich.so"
    key_status PROSPEO_API_KEY "Prospeo (optional)"
    return 0
  fi
  say "enrich.so finds the CEO / CTO / HR contact at each company and checks"
  say "every address before an email goes to it."
  ask_key ENRICH_API_KEY "enrich.so" "https://enrich.so" \
    "Without an enrich.so key nothing can be sent: finding contacts and checking addresses both need it."
  say "Prospeo is an optional second source when enrich.so finds nobody."
  ask_key PROSPEO_API_KEY "Prospeo (optional)" "https://prospeo.io" || true
}

# ── Step 6: Gmail ──────────────────────────────────────────────────────────

GMAIL_DETAIL=""

# Runs scripts/check_gmail.py; GMAIL_DETAIL gets its one-line answer.
check_gmail() {
  local out rc
  out="$("$VENV_PY" "$ROOT/scripts/check_gmail.py" </dev/null 2>&1)"
  rc=$?
  GMAIL_DETAIL="${out#ok: }"
  GMAIL_DETAIL="${GMAIL_DETAIL#error: }"
  return $rc
}

gmail_app_password() {
  local pw
  if [ -n "$(env_get GOOGLE_REFRESH_TOKEN)" ]; then
    say "  .env also holds Google Cloud (OAuth) values, which the app uses"
    say "  before an app password."
    if yes_no y "  Remove them so the app password is used? [Y/n]"; then
      env_set GOOGLE_CLIENT_ID ""
      env_set GOOGLE_CLIENT_SECRET ""
      env_set GOOGLE_REFRESH_TOKEN ""
    fi
  fi
  say "  1. App passwords need 2-Step Verification on your Google account."
  open_url "https://myaccount.google.com/signinoptions/twosv"
  ask pw "     Turn it on if it's off, then press Enter."
  say "  2. Create an app password (call it CareerCompanion) and copy it."
  open_url "https://myaccount.google.com/apppasswords"
  while :; do
    ask_secret pw "  Paste the app password (hidden), or press Enter to skip:"
    if [ -z "$pw" ]; then
      say "  Skipped. Sending stays off until you run ./setup.sh again."
      return 1
    fi
    env_set GMAIL_APP_PASSWORD "${pw// /}"
    pw=""
    say "  Saved. Logging in to Gmail to check it (nothing is sent) ..."
    if check_gmail; then
      say "  Gmail connected: $GMAIL_DETAIL"
      return 0
    fi
    say "  That didn't work: $GMAIL_DETAIL"
    yes_no y "  Try again with a new app password? [Y/n]" || return 1
  done
}

# Waits up to 10 minutes for a client_secret*.json newer than MARKER to land
# in ~/Downloads; prints its path.
wait_for_client_json() {
  local marker=$1 i=0 found
  while [ $i -lt 300 ]; do
    found="$(find "$HOME/Downloads" -maxdepth 1 -name 'client_secret*.json' \
      -newer "$marker" 2>/dev/null | head -n 1)"
    if [ -n "$found" ]; then
      printf '%s' "$found"
      return 0
    fi
    sleep 2
    i=$((i + 1))
  done
  return 1
}

gmail_google_cloud() {
  local project="" q="" marker found json f
  for f in "$ROOT"/client_secret*.json; do
    [ -f "$f" ] || continue
    if yes_no y "  Use $(basename "$f"), already in this folder? [Y/n]"; then
      json="$f"
    fi
    break
  done

  if [ -z "$json" ]; then
    if command -v gcloud >/dev/null 2>&1 \
        && [ -n "$(gcloud auth list --filter=status:ACTIVE --format='value(account)' 2>/dev/null </dev/null)" ]; then
      project="cc-mail-$(date +%s)"
      say "  Creating Google Cloud project $project with gcloud ..."
      if gcloud projects create "$project" --quiet </dev/null \
          && gcloud services enable gmail.googleapis.com --project "$project" --quiet </dev/null; then
        q="?project=$project"
        say "  Project created and the Gmail API is on."
      else
        project=""
        warn "gcloud couldn't do it; do it in the console instead."
      fi
    fi
    if [ -z "$project" ]; then
      say "  1. Create a project (any name), and keep it selected:"
      open_url "https://console.cloud.google.com/projectcreate"
      say "  2. Turn on the Gmail API for it: click Enable."
      open_url "https://console.cloud.google.com/apis/library/gmail.googleapis.com"
      ask f "  Press Enter when both are done."
    fi

    marker="$(mktemp "${TMPDIR:-/tmp}/cc-setup.XXXXXX")"
    say ""
    say "  In the Google Cloud console (the project above selected):"
    say "  a. Branding: https://console.cloud.google.com/auth/branding$q"
    say "     Get started -> App name: CareerCompanion, support email: yours"
    say "     -> Audience: External -> contact email: yours -> agree -> Create."
    say "  b. Audience: https://console.cloud.google.com/auth/audience$q"
    say "     Test users -> Add users -> your Gmail address -> Save."
    say "     Then Publish app -> Confirm (otherwise sign-in expires in 7 days)."
    say "  c. Clients: https://console.cloud.google.com/auth/clients$q"
    say "     Create client -> Application type: Desktop app -> Create"
    say "     -> Download JSON."
    open_url "https://console.cloud.google.com/auth/branding$q"
    say ""
    say "  Waiting for client_secret*.json in ~/Downloads (up to 10 minutes;"
    say "  Ctrl-C to stop) ..."
    if found="$(wait_for_client_json "$marker")"; then
      rm -f "$marker"
      json="$ROOT/$(basename "$found")"
      if ! mv "$found" "$json"; then
        say "  Couldn't move $found into this folder."
        return 1
      fi
      say "  Found it; moved it to $(basename "$json")."
    else
      rm -f "$marker"
      say "  No client_secret*.json arrived. Once you have it, move it into"
      say "  this folder and run ./setup.sh again."
      return 1
    fi
  fi

  say "  A browser opens: sign in as the Gmail you'll send from and allow it."
  say "  (\"Google hasn't verified this app\" is expected: Advanced -> Go to ...)"
  if ! "$VENV_PY" "$ROOT/scripts/gmail_auth.py" "$json" --write-env </dev/null; then
    say "  Google sign-in didn't finish. Run ./setup.sh again to retry."
    return 1
  fi
  if check_gmail; then
    say "  Gmail connected: $GMAIL_DETAIL"
    return 0
  fi
  say "  That didn't work: $GMAIL_DETAIL"
  return 1
}

step_gmail() {
  header 6 "Gmail"
  local email choice
  if have SENDER_EMAIL; then
    say "  Sending from: $(value_of SENDER_EMAIL)"
  else
    while :; do
      ask email "Gmail address to send from (Enter to skip for now):"
      if [ -z "$email" ]; then
        say "  Skipped. Sending stays off until you run ./setup.sh again."
        return 0
      fi
      case "$email" in
        *@*.*) break ;;
      esac
      say "  That doesn't look like an email address."
    done
    env_set SENDER_EMAIL "$email"
  fi

  if gmail_configured; then
    say "  Checking the Gmail connection (nothing is sent) ..."
    if check_gmail; then
      GMAIL_STATE=ok
      say "  Gmail connected: $GMAIL_DETAIL"
      return 0
    fi
    say "  Not working yet: $GMAIL_DETAIL"
  fi

  say "How should the app send your mail?"
  say "  [1] App password (recommended): a password Google makes just for this app"
  say "  [2] Google Cloud (advanced): your own OAuth app, for when app passwords"
  say "      are turned off (some work or school accounts)"
  ask choice "Choose 1 or 2 [1]:"
  case "$choice" in
    2) gmail_google_cloud ;;
    *) gmail_app_password ;;
  esac
  if [ $? -eq 0 ]; then
    GMAIL_STATE=ok
  elif gmail_configured; then
    GMAIL_STATE=failed
  fi
  return 0
}

# ── Step 7: LinkedIn (optional) ────────────────────────────────────────────

step_linkedin() {
  header 7 "LinkedIn (optional)"
  if "$VENV_PY" -c 'import playwright' >/dev/null 2>&1 </dev/null; then
    say "  Playwright is installed; checking Chromium ..."
    if "$VENV_PY" -m playwright install chromium </dev/null; then
      say "  LinkedIn is ready."
    else
      warn "Chromium install failed (see above). Run ./setup.sh again to retry."
    fi
    return 0
  fi
  say "The LinkedIn page messages founders among your own connections through"
  say "a browser on this machine. It needs Playwright and Chromium (~150 MB)."
  if ! yes_no n "Set it up now? [y/N]"; then
    say "  Skipped. Run ./setup.sh again any time to add it."
    return 0
  fi
  if "$VENV_PY" -m pip install --quiet --disable-pip-version-check \
      playwright==1.64.0 </dev/null \
      && "$VENV_PY" -m playwright install chromium </dev/null; then
    say "  LinkedIn is ready."
  else
    warn "Install failed (see above). Run ./setup.sh again to retry."
  fi
}

# ── Main ───────────────────────────────────────────────────────────────────

main() {
  cd "$ROOT" || exit 1
  trap on_interrupt INT
  say "CareerCompanion setup. Press Ctrl-C any time; running it again"
  say "picks up where you left off."

  step_import
  step_python
  step_packages
  step_ai_keys
  step_storage
  step_contacts
  step_gmail
  step_linkedin

  local todo
  todo="$(missing_items)"
  say ""
  say "== Done =="
  if [ -n "$todo" ]; then
    say "Still to do (run ./setup.sh again any time):"
    say "$todo"
    say ""
  fi
  say "Start the app with:"
  say ""
  say "  ./start.sh"
  say ""
  say "Then upload your CV in Settings (the dashboard links to it)."
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
