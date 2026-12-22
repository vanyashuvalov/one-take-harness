# One Take Harness

Tools and production guides for writing, arranging, inspecting and exporting music. Start from [the agent guide](AGENTS.md) and [workflow](kit/WORKFLOW.md).

This repository contains the standalone author package. The approved kit lives on `main`. Experiments stay on topic branches until reviewed. [Source and file hashes](release.json) identify the exact packaged version.

## Run locally

For optional live Surge and CC0 acoustic instruments, see [local installation](kit/RACK.md#surge-xt--optional-local-bank). Reinstall the host to enable pitch calibration.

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

[Study a recording](kit/reference/tools.md#study-a-passage) maps the available audio and estimates notes locally. The optional HTDemucs graph for stem estimates is a separate installation. No reference media or model weights ship in this tree.

## C · new originals

Run `python compose.py < brief.txt` in a fresh checkout with the kit environment active and Codex CLI signed in. This explicitly starts two ephemeral Codex sessions. A separate sketchbook produces twenty ideas. The producer receives the original brief and only two randomly drawn suggestions, both optional. For an ongoing conversation, the host can call `python compose.py --pair-only < brief.txt` and begin stage 2 in the active chat with those optional suggestions. In both modes, choose the direction in stage 3 after all research. Put user assets in the production directory. Use a normal single session for edits, reconstructions or continuing a project. Standalone launch uses the local CLI configuration and workspace permissions. It does not provide the private study sandbox or guarantee network access.

Web access, native media attachments and provider credentials depend on the host. The isolated author kit excludes the private Freesound host helper. Configure the documented provider environment variables only in a trusted local environment. Avoid committing project files, credentials or third-party sounds. Check source rights before distribution.
