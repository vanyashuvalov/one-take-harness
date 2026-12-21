# One Take Harness

Tools and production guides for writing, arranging, inspecting and exporting music. Start from [the agent guide](AGENTS.md) and [workflow](kit/WORKFLOW.md).

This repository contains the standalone author package. The approved kit lives on `main`. Experiments stay on topic branches until reviewed. [Source and file hashes](release.json) identify the exact packaged version.

## Run locally

Use a fresh project directory per song. The tested environment uses Python 3.14 and FFmpeg with ffprobe on PATH.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install --no-deps basic-pitch==0.4.0
export PYTHONPATH="$PWD/kit:$PWD/kit/arrival"
python -c 'from session import Session, Pattern; from soundbox import SoundBox; from reference.pitches import model; model()'
```

The second install supplies the verified ONNX model file. The arrival hook inspects new audio files written by Python. Start your agent here with this environment and a music brief. [Session](kit/SESSION.md) and [Sound Box](kit/SOUND_BOX.md) also work from ordinary Python.

Web access, native media attachments and provider credentials depend on the host. The isolated author kit excludes the private Freesound host helper. Configure the documented provider environment variables only in a trusted local environment. Avoid committing project files, credentials or third-party sounds. Check source rights before distribution.
