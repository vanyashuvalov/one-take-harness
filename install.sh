#!/bin/sh
# Run from a Core checkout or an extracted release. Keep dependencies local.
set -eu
cd "$(dirname "$0")"
for tool in python3.14 ffmpeg ffprobe; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
python3.14 -m venv .venv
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
if [ -d Banks ]; then
    .venv/bin/python kit/surge.py install Banks
    .venv/bin/python -c 'import surge, acoustic; print(sum(bool(p["tags"]) for p in surge.find()), len(acoustic.catalog()[1]))'
fi
