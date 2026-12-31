#!/bin/sh
# Runs after each turn and with each message of the listener. Shows the open question about references, their yes starts One Take.
here=$(cd "$(dirname "$0")/.." && pwd)
[ -f "$here/.proposal.json" ] && [ -x "$here/.venv/bin/python" ] || exit 0
PATH="$PATH:/opt/homebrew/bin:/usr/local/bin" exec "$here/.venv/bin/python" "$here/kit/proposal.py"
