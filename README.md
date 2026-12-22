# One Take Harness

One Take Harness is a music production agent for LLMs. Give it a brief or a reference recording and it writes a track, exports an MP3 and keeps the score, instruments and mix editable.

The idea is to work on music together. If you like the groove but the lead feels too bright, you can try a different sound over the same performance. The agent handles timing, playback and audio analysis. You decide what stays.

![From the brief through research, sound selection, arrangement and export. Your feedback guides the next edit.](docs/workflow.svg)

## Fast install

**For an LLM** · Copy this into an agent with terminal access.

```prompt
Clone https://github.com/vanyashuvalov/one-take-harness.git into a new folder. Read AGENTS.md, run sh install.sh, verify Core is ready and use .venv/bin/python for this project.
```

**Terminal** · Requires GitHub access, Python 3.14 and FFmpeg with ffprobe.

```sh
git clone https://github.com/vanyashuvalov/one-take-harness.git
cd one-take-harness
sh install.sh && source .venv/bin/activate
```

| Download | Included | System |
| --- | --- | --- |
| [**Full ↓**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v1.0.0/One-Take-Full-macOS-arm64.zip) | Core + 607 live Surge XT presets and 15 recorded acoustic instruments | Apple Silicon · macOS 14+ · Xcode Command Line Tools |
| [**Core only ↓**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v1.0.0/One-Take-Core.zip) | Agent, sequencer, sampler, effects, Sound Box and reference tools | Tested on macOS |

[Checksums and source](https://github.com/vanyashuvalov/one-take-harness/releases/tag/v1.0.0) · Cloning `main` gives you Core.

For either ZIP, unzip it and run `sh install.sh` inside the extracted folder. Full installs the banks automatically. Expect `607 15`. Keep `Banks/` in place.

## One-shot tracks

One user prompt per track. Original MP3s, no human edits.

| Track | Prompt | Time |
| :--- | :--- | ---: |
| [**Sly**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Sly.mp3) | Make an original Boris Brejcha type high-tech minimal techno track. Send me the finished MP3. | 4:44 |
| [**The Long Exhale**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/The-Long-Exhale.mp3) | Compose an original intimate chamber neoclassical piece that grows from quiet unease to a sense of relief. Send me the finished MP3. | 1:57 |
| [**Multiball**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Multiball.mp3) | Make a 90-second instrumental math rock track that sounds like a pinball machine breaking its own high score. Send me the finished MP3. | 1:30 |
| [**After the Last Light**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/After-the-Last-Light.mp3) | Make an original deep house track for a night drive as the city gives way to open road. Keep it intimate and a little bittersweet, with a groove that pulls me forward. I want a moment when the whole track opens up and something familiar feels different when it comes back. Send me the finished MP3. | 3:02 |
| [**Last Exit**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Last-Exit.mp3) | Make an original atmospheric drum and bass track that feels like racing home just before sunrise. Send me the finished MP3. | 2:32 |

## How it works

### [Reference analysis](kit/reference/tools.md)

The agent maps a recording, then studies individual passages. In *Sly*, the kick drops out at 2:03 and returns at 2:49. Looking at the whole track puts that 46-second break in context.

![Sly waveform with the first drop, break, return and outro marked in time.](docs/references.svg)

### [Sound Box](kit/SOUND_BOX.md)

Sound Box searches samples and instrument banks, then compares candidates in the same groove. For *Sly*, the agent chose Kick A because its shorter tail left room for the bass.

![The first 500 milliseconds of two kicks from Warehouse Nine. Kick A fades earlier than Kick B.](docs/sounds.svg)

### [Sequencer](kit/SESSION.md)

Notes, instruments and effects can change independently. Here the same phrase moves from electric piano to grand piano with every note, rest and duration intact.

![Two piano parts with identical timing and pitches played on different instruments.](docs/sequencer.svg)

## First track

Open the folder in your agent and load [AGENTS.md](AGENTS.md). Put any reference audio in the same folder.

> Write a deep house track for the last few people on the dance floor. Send me the MP3 and keep the editable project.

> Keep the drums and bass. Play the same eight bars on two different keyboards.

### Codex CLI (optional)

Sign in to Codex CLI, save your brief in `brief.txt` and run `python compose.py < brief.txt`. This uses two sessions on your account, one for sketches and one for production.

Audio processing runs locally. Your host may send prompts, files or previews to its model provider.

[Workflow](kit/WORKFLOW.md) · [Versions](kit/versions.py)

### Stem separation (optional)

Review the [model terms](kit/reference/tools.md#study-a-passage) before downloading Demucs.

```sh
curl -fL https://huggingface.co/HRSadeghi/demucs-onnx/resolve/9128f6ee0f1b8e333b5b8d12613aefb3bebc249a/htdemucs.onnx \
  -o .venv/htdemucs.onnx
export ONE_TAKE_DEMUCS="$PWD/.venv/htdemucs.onnx"
```

## Recording credits

- **Sly** uses [Warehouse Nine](https://audizer.com/free-drum-kits/warehouse-nine/) and [Surge XT](https://surge-synthesizer.github.io/).
- **The Long Exhale** pairs a [VCSL](https://github.com/sgossner/VCSL) grand with [VSCO Community Edition](https://github.com/sgossner/VSCO-2-CE) strings.
- **Multiball** uses FluidR3 guitars, bass and glockenspiel, Octal percussion, [Acoustic Synth Kick 2 by Hard3eat](https://freesound.org/people/Hard3eat/sounds/339825/) and [acoustic snare.wav by KEVOY](https://freesound.org/people/KEVOY/sounds/82249/). Both Freesound recordings are CC0.
- **After the Last Light** uses Octal drums and a pitched, gated and echoed FluidR3 vibraphone.
- **Last Exit** uses [Rollout](https://audizer.com/free-drum-kits/rollout/), the VCSL grand and Surge XT.

[FluidR3 GM](https://github.com/gleitz/midi-js-soundfonts/tree/gh-pages/FluidR3_GM) by Frank Wen, rendered by gleitz, [CC BY 3.0 US](https://creativecommons.org/licenses/by/3.0/us/). The recordings were sequenced, processed and mixed into the tracks.
