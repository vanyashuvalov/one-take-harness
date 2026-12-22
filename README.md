# One Take Harness

**A music production agent for LLMs.** Give it a brief, a recording or a vocal. It researches the music, auditions instruments and writes a track you can keep editing. Ask for a different bass sound and keep the notes. Move a break without losing the groove.

[Listen](#listen) · [Inside Sly](#inside-sly) · [Install](#install) · [First track](#first-track) · [Tool guide](AGENTS.md)

## Listen

Five original MP3s from different stages of the project. Each link downloads the agent’s own export.

| Track | Genre | Time |
| :--- | :--- | ---: |
| [**Sly** ↗](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Sly.mp3) | High-Tech Minimal | 4:44 |
| [**The Long Exhale** ↗](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/The-Long-Exhale.mp3) | Chamber neoclassical | 1:57 |
| [**Multiball** ↗](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Multiball.mp3) | Math rock | 1:30 |
| [**After the Last Light** ↗](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/After-the-Last-Light.mp3) | Deep house | 3:02 |
| [**Last Exit** ↗](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Last-Exit.mp3) | Atmospheric drum and bass | 2:32 |

[Recording credits](#recording-credits)

## Inside Sly

![Selected parts in Sly across 148 bars. The kick drops out at 2:03 and returns at 2:49.](docs/session.svg)

At **2:03** the kick drops out. A plucked melody takes the foreground. The kick comes back at **2:49** and the open hat waits another eight bars. Listen for the change in energy at **3:04**.

The two bass parts use the same Surge XT patch. The lower part stays focused under the kick. A second part plays higher notes through saturation and a phaser. You can change either part independently.

## Install

| Download | Included | System |
| --- | --- | --- |
| [**Core ↓**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/One-Take-Core.zip) | Agent, sequencer, sampler, effects, Sound Box and reference tools | Tested on macOS |
| [**Full ↓**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/One-Take-Full-macOS-arm64.zip) | Core + 607 live Surge XT presets and 15 recorded acoustic instruments | Apple Silicon · macOS 14+ · Xcode Command Line Tools |

Both downloads use the same agent. Sign in to GitHub with access to this repository. [Checksums and engine source](https://github.com/vanyashuvalov/one-take-harness/releases/tag/v0.1.1) are in the same release. Cloning `main` gives you Core.

### Set up either download

Use an LLM host that can read instructions, edit files and run Python locally. Web access enables reference research and sample searches. Codex is the tested host. The optional two-session launcher requires Codex CLI.

Unzip the download and open a terminal in the extracted folder. Install Python 3.14 and FFmpeg with ffprobe. Run the following commands to set up the local tools.

```sh
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install --no-deps basic-pitch==0.4.0
export PYTHONPATH="$PWD/kit:$PWD/kit/arrival"
python -c 'from session import Session; from reference.pitches import model; model(); print("Core ready")'
```

The separate Basic Pitch install supplies its ONNX file. The arrival hook analyses audio files written by Python. In a new terminal, activate the environment and set `PYTHONPATH` again.

Core users can [make a track](#first-track).

### Activate Full

Run once from the extracted Full folder. The instrument files are already in `Banks/`.

```sh
python kit/surge.py install Banks
python -c 'import surge, acoustic; print(sum(bool(p["tags"]) for p in surge.find()), len(acoustic.catalog()[1]))'
```

Expect `607 15`. Keep the banks folder in place. Run the installer again if you move it. Installation builds the local synth host, links the recordings and measures each patch in two registers. To reuse this installation in another song folder, set `ONE_TAKE_SURGE` to the absolute path of this checkout’s `.surge` directory.

<details>
<summary>Optional for either edition · Separate drums, bass, vocals and other parts</summary>

This optional model is a separate download. The reference tools can map a mix directly. For four estimated stems, review the [model and export terms](kit/reference/tools.md#study-a-passage), then download the compatible graph. The adapter checks its SHA-256 before inference.

```sh
curl -fL https://huggingface.co/HRSadeghi/demucs-onnx/resolve/9128f6ee0f1b8e333b5b8d12613aefb3bebc249a/htdemucs.onnx \
  -o .venv/htdemucs.onnx
export ONE_TAKE_DEMUCS="$PWD/.venv/htdemucs.onnx"
```

</details>

## First track

Open the folder in your agent with the environment above active. If your host does not load [AGENTS.md](AGENTS.md) automatically, ask it to read that file first. Put any reference audio in the folder and start with a brief.

> Write a deep house track for the last few people on the dance floor. Send me the MP3 and keep the editable project.

Then edit the same performance.

> Keep the bass and drums. Play the chords on two different instruments over the same eight bars. Let me compare them before you change the track.

Use a fresh folder for each song. Keep the sources, recordings and original bounce together. [Versioning](kit/versions.py) saves a take and the files you select.

<details>
<summary>CLI · Start a new composition with a separate sketchbook</summary>

With Codex CLI signed in, save the request as `brief.txt` and run `python compose.py < brief.txt`. This starts two ephemeral sessions and uses your account. The first writes 20 sketches. The producer receives the brief and two randomly chosen, optional ideas. It researches the music before choosing a direction. Use `python compose.py --pair-only < brief.txt` for the suggestions alone. For revisions, stay in your existing conversation.

</details>

## How it works

| Stage | What the agent can do | Inspect |
| --- | --- | --- |
| Research | Compare recordings and lessons, map sections, estimate notes and isolate parts when available | [References](kit/reference/tools.md) |
| Find sounds | Search local instruments, external sources and your samples. Compare candidates on the same phrase | [Sound Box](kit/SOUND_BOX.md) |
| Write | Play notes, place patterns, edit bars and change instruments independently | [Session](kit/SESSION.md) |
| Listen and revise | Inspect a solo or the full arrangement, change the performance and export another take | [Workflow](kit/WORKFLOW.md) |

## Instruments in Full

![607 Surge XT factory presets by family. Leads 131, plucks 111, polysynths 104, pads 65, bass 59, sequences 45 and other families 92.](docs/bank.svg)

Search by character with `box.find("bright wide moving lead", sources="surge")`. Open the matching patch with `box.pick(hit)`. The synth responds to the notes you write. Its preview is a separate recording.

Tags describe a short performance at factory settings. Register, playing style and macros can change the result. [Inspect the measurements](kit/RACK.md#surge-xt--optional-local-bank) and compare the sound in the song.

### What stays local

The sequencer, instrument host and analysis run on your machine. Your agent may send prompts, files or previews to its model provider. Online search, audio attachments and provider credentials depend on the host. The standalone launcher uses your CLI permissions. Review source rights before sharing music, and keep credentials and third-party audio out of Git.

[Agent instructions](AGENTS.md) · [Production workflow](kit/WORKFLOW.md) · [Release manifest](release.json)

## Recording credits

- **Sly** uses [Warehouse Nine](https://audizer.com/free-drum-kits/warehouse-nine/) and [Surge XT](https://surge-synthesizer.github.io/).
- **The Long Exhale** pairs a [VCSL](https://github.com/sgossner/VCSL) grand with [VSCO Community Edition](https://github.com/sgossner/VSCO-2-CE) strings.
- **Multiball** uses FluidR3 guitars, bass and glockenspiel, Octal percussion, [Acoustic Synth Kick 2 by Hard3eat](https://freesound.org/people/Hard3eat/sounds/339825/) and [acoustic snare.wav by KEVOY](https://freesound.org/people/KEVOY/sounds/82249/). Both Freesound recordings are CC0.
- **After the Last Light** uses Octal drums and a pitched, gated and echoed FluidR3 vibraphone.
- **Last Exit** uses [Rollout](https://audizer.com/free-drum-kits/rollout/), the VCSL grand and Surge XT.

[FluidR3 GM](https://github.com/gleitz/midi-js-soundfonts/tree/gh-pages/FluidR3_GM) by Frank Wen, rendered by gleitz, [CC BY 3.0 US](https://creativecommons.org/licenses/by/3.0/us/). The recordings were sequenced, processed and mixed into the tracks.
