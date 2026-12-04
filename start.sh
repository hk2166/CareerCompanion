#!/usr/bin/env bash
# Starts the CareerCompanion dashboard and opens it in your browser:
#
#   ./start.sh
#
# Run ./setup.sh once before the first start. Safe to run repeatedly: if the
# app is already up on this port, it just opens your browser to it instead of
# starting a second copy. PORT=8001 ./start.sh picks another port.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

PORT="${PORT:-8000}"
URL="http://127.0.0.1:${PORT}"

open_browser() {
    if [ "$(uname -s)" = Darwin ] && command -v open >/dev/null 2>&1; then
        open "$1"
    elif command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$1"
    else
        return 1
    fi
}

# ── Set up yet? ────────────────────────────────────────────────────────────
if [ ! -x .venv/bin/python ]; then
    echo "Run ./setup.sh first."
    exit 1
fi

# ── Already running? Just open it. ─────────────────────────────────────────
if command -v curl >/dev/null 2>&1 \
        && curl -s -o /dev/null -m 1 "${URL}/health" 2>/dev/null; then
    echo "Already running at ${URL}"
    open_browser "${URL}" >/dev/null 2>&1 || true
    exit 0
fi

# ── Keep dependencies current (fast no-op when nothing changed) ────────────
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

# ── Launch ─────────────────────────────────────────────────────────────────
echo "Starting CareerCompanion on ${URL} ..."
echo "(If no browser opens, go to ${URL} yourself. Ctrl-C stops the app.)"
( sleep 1.5 && open_browser "${URL}" >/dev/null 2>&1 || true ) &

exec .venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port "${PORT}"
