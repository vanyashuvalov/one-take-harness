#!/bin/sh
# Runs with each message of the listener. A yes to the question about references starts One Take, everything else passes by.
here=$(cd "$(dirname "$0")/.." && pwd)
[ -f "$here/.proposal.json" ] && [ -x "$here/.venv/bin/python" ] || exit 0
PATH="$PATH:/opt/homebrew/bin:/usr/local/bin" exec "$here/.venv/bin/python" "$here/kit/proposal.py"
