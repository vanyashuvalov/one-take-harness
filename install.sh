#!/bin/sh
# Run from a Core checkout or an extracted release. Keep dependencies local.
set -eu
cd "$(dirname "$0")"
mode=${1:---full}
case "$mode" in
    --full|--core|--build) ;;
    *) echo "Usage: sh install.sh [--full|--core|--build]" >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then echo "Choose one edition" >&2; exit 2; fi
if [ "$mode" != --core ]; then
    command -v curl >/dev/null || { echo "Full needs curl. See INSTALL.md." >&2; exit 1; }
fi
# Intel macOS wheels for Pedalboard and ONNX Runtime stop at CPython 3.13.
python=python3.14
if [ "$(uname -sm)" = "Darwin x86_64" ]; then python=python3.13; fi
for tool in "$python" ffmpeg ffprobe; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
"$python" -m venv .venv
# Python can seed a pip version affected by PYSEC-2026-3721.
.venv/bin/python -m pip install --upgrade "pip>=26.2"
.venv/bin/python -m pip install -r requirements.txt
# Basic Pitch only supplies the model. ONNX Runtime is already pinned above.
.venv/bin/python -m pip install --no-deps basic-pitch==0.4.0
# Limit automatic audio inspection to this project's interpreter.
.venv/bin/python - <<'PY'
from pathlib import Path
import sysconfig
kit = Path.cwd() / "kit"
(Path(sysconfig.get_path("purelib")) / "one_take.pth").write_text(
    str(kit) + "\n" + str(kit / "arrival") + "\n"
)
PY
.venv/bin/python -c 'from session import Session; from reference.pitches import model; model(); print("Core ready")'
if [ "$mode" = --full ]; then
    .venv/bin/python kit/banks.py
elif [ "$mode" = --build ]; then
    .venv/bin/python kit/banks.py --build
fi
echo "Next, for the agent: AGENTS.md, section Just cloned. Ask the listener in the chat:"
.venv/bin/python kit/prep.py allow || true
