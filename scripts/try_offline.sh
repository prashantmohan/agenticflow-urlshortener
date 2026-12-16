#!/usr/bin/env bash
# Keyless local trial: sets up a venv, runs the whole pipeline with the offline provider,
# approves the deploy gate for you, then starts the generated shortener.
#   scripts/try_offline.sh [PORT]        (default 8000)
# Needs Python 3.11+. Set VENV_FLAGS / PIP_FLAGS to pass extra options to venv / pip.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${1:-8000}"
RUN_ID="local-$(date +%H%M%S)"

[ -d .venv ] || python3 -m venv ${VENV_FLAGS:-} .venv
# shellcheck disable=SC1091
. .venv/bin/activate
pip install -q -e ".[dev]" ${PIP_FLAGS:-}

agentflow run scenarios/greenfield.md --provider offline --run-id "$RUN_ID" --no-prompt || true
agentflow approve "$RUN_ID-apr-0001" --decision approve --comment "approved by try_offline.sh"
agentflow resume "$RUN_ID" --provider offline
echo
sed -n '/## Release evidence/,/## Not verified/p' "runs/$RUN_ID/SUMMARY.md"
echo "Full summary: runs/$RUN_ID/SUMMARY.md   Report: agentflow report $RUN_ID"
echo
echo "Starting the generated shortener on http://127.0.0.1:$PORT  (Ctrl-C to stop)"
cd "runs/$RUN_ID/workspace"
exec python -m app --port "$PORT"
