# One Take Harness

A music production agent for LLMs. Turn a brief or reference recording into an editable arrangement and an MP3.

![Brief, research, sound selection, arrangement, mix and export. Feedback can reopen sound selection.](docs/workflow.svg)

## Tracks

| Track | Genre | Time |
| :--- | :--- | ---: |
| [**Sly**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Sly.mp3) | High-Tech Minimal | 4:44 |
| [**The Long Exhale**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/The-Long-Exhale.mp3) | Chamber neoclassical | 1:57 |
| [**Multiball**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Multiball.mp3) | Math rock | 1:30 |
| [**After the Last Light**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/After-the-Last-Light.mp3) | Deep house | 3:02 |
| [**Last Exit**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Last-Exit.mp3) | Atmospheric drum and bass | 2:32 |

**Sly** · 125 BPM · One mark per active bar

![Instrument activity across 148 bars of Sly](docs/session.svg)

## Install

| Download | Included | System |
| --- | --- | --- |
| [**Core ↓**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/One-Take-Core.zip) | Agent, sequencer, sampler, effects, Sound Box and reference tools | Tested on macOS |
| [**Full ↓**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/One-Take-Full-macOS-arm64.zip) | Core + 607 live Surge XT presets and 15 recorded acoustic instruments | Apple Silicon · macOS 14+ · Xcode Command Line Tools |

[Checksums and source](https://github.com/vanyashuvalov/one-take-harness/releases/tag/v0.1.1) · Cloning `main` gives you Core.

Use an LLM host with access to local files and Python. Install Python 3.14 and FFmpeg with ffprobe. Unzip either edition and run these commands in its folder.

```sh
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install --no-deps basic-pitch==0.4.0
export PYTHONPATH="$PWD/kit:$PWD/kit/arrival"
python -c 'from session import Session; from reference.pitches import model; model(); print("Core ready")'
```

In each new shell, reactivate the environment and set `PYTHONPATH` again.

<details>
<summary>Full edition · Enable the instrument banks</summary>

```sh
python kit/surge.py install Banks
python -c 'import surge, acoustic; print(sum(bool(p["tags"]) for p in surge.find()), len(acoustic.catalog()[1]))'
```

Expected output is `607 15`. Keep `Banks/` in place. Rerun the installer if you move it. To share the banks across projects, set `ONE_TAKE_SURGE` to the absolute path of this folder’s `.surge` directory.

</details>

<details>
<summary>Optional · Stem separation</summary>

Review the [model terms](kit/reference/tools.md#study-a-passage) before downloading Demucs.

```sh
curl -fL https://huggingface.co/HRSadeghi/demucs-onnx/resolve/9128f6ee0f1b8e333b5b8d12613aefb3bebc249a/htdemucs.onnx \
  -o .venv/htdemucs.onnx
export ONE_TAKE_DEMUCS="$PWD/.venv/htdemucs.onnx"
```

</details>

## First track

Open the folder in your agent and load [AGENTS.md](AGENTS.md). Put any reference audio in the same folder.

> Write a deep house track for the last few people on the dance floor. Send me the MP3 and keep the editable project.

> Keep the drums and bass. Play the same eight bars on two different keyboards.

<details>
<summary>Optional · Codex CLI</summary>

Sign in to Codex CLI, save your brief in `brief.txt` and run `python compose.py < brief.txt`. This uses two sessions on your account, one for sketches and one for production.

</details>

Audio processing runs locally. Your host may send prompts, files or previews to its model provider.

[Workflow](kit/WORKFLOW.md) · [References](kit/reference/tools.md) · [Sound Box](kit/SOUND_BOX.md) · [Session](kit/SESSION.md) · [Versions](kit/versions.py)

<details>
<summary>Recording credits</summary>

- **Sly** uses [Warehouse Nine](https://audizer.com/free-drum-kits/warehouse-nine/) and [Surge XT](https://surge-synthesizer.github.io/).
- **The Long Exhale** pairs a [VCSL](https://github.com/sgossner/VCSL) grand with [VSCO Community Edition](https://github.com/sgossner/VSCO-2-CE) strings.
- **Multiball** uses FluidR3 guitars, bass and glockenspiel, Octal percussion, [Acoustic Synth Kick 2 by Hard3eat](https://freesound.org/people/Hard3eat/sounds/339825/) and [acoustic snare.wav by KEVOY](https://freesound.org/people/KEVOY/sounds/82249/). Both Freesound recordings are CC0.
- **After the Last Light** uses Octal drums and a pitched, gated and echoed FluidR3 vibraphone.
- **Last Exit** uses [Rollout](https://audizer.com/free-drum-kits/rollout/), the VCSL grand and Surge XT.

[FluidR3 GM](https://github.com/gleitz/midi-js-soundfonts/tree/gh-pages/FluidR3_GM) by Frank Wen, rendered by gleitz, [CC BY 3.0 US](https://creativecommons.org/licenses/by/3.0/us/). The recordings were sequenced, processed and mixed into the tracks.

</details>
