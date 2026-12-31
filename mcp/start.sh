#!/bin/sh
# Starts the server with the installed Python, or with the system one before the installation.
here=$(cd "$(dirname "$0")/.." && pwd)
if [ -x "$here/.venv/bin/python" ]; then exec "$here/.venv/bin/python" "$here/mcp/server.py"; fi
PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:/usr/bin"
for python in python3.14 python3.13 python3; do
    if command -v "$python" >/dev/null 2>&1; then exec "$python" "$here/mcp/server.py"; fi
done
echo "One Take needs Python 3. See INSTALL.md" >&2
exit 1
