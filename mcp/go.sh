#!/bin/sh
# For the listener: running this is the yes to the last question about references.
here=$(cd "$(dirname "$0")/.." && pwd)
PATH="$PATH:/opt/homebrew/bin:/usr/local/bin" exec "$here/.venv/bin/python" "$here/kit/proposal.py" go
