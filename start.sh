#!/usr/bin/env bash
# Launches the outreach dashboard locally. Run this from anywhere:
#   ./start.sh
# Or: bash /Users/lakshaysharma/Downloads/gtm-job-scraper/outreach-pipeline/start.sh
#
# Safe to run repeatedly -- if the app is already up on this port, it just
# opens your browser to it instead of starting a second copy.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

PORT="${PORT:-8000}"
URL="http://127.0.0.1:${PORT}"
PY312="/opt/homebrew/bin/python3.12"

# ── Already running? Just open it. ─────────────────────────────────────────
if curl -s -o /dev/null -m 1 "${URL}/health" 2>/dev/null; then
    echo "Already running at ${URL}"
    open "${URL}" 2>/dev/null || true
    exit 0
fi

# ── First run: create the venv ─────────────────────────────────────────────
if [ ! -d .venv ]; then
    echo "No .venv found -- creating one (first run only, ~1 min)..."
    if [ -x "$PY312" ]; then
        "$PY312" -m venv .venv
    else
        echo "  ! /opt/homebrew/bin/python3.12 not found, falling back to python3"
        echo "    (system python3 may be older -- see SETUP.md step 2)"
        python3 -m venv .venv
    fi
    .venv/bin/pip install --quiet --upgrade pip
    .venv/bin/pip install --quiet -r requirements.txt
    echo "Done."
fi

# ── .env must exist ─────────────────────────────────────────────────────────
if [ ! -f .env ]; then
    echo "No .env found."
    echo "Run:  cp .env.example .env"
    echo "then fill it in -- see SETUP.md."
    exit 1
fi

# ── Keep dependencies current (fast no-op when nothing changed) ────────────
.venv/bin/pip install --quiet -r requirements.txt

# ── Launch ───────────────────────────────────────────────────────────────
echo "Starting outreach pipeline on ${URL} ..."
( sleep 1.5 && open "${URL}" 2>/dev/null || true ) &

exec .venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port "${PORT}"
