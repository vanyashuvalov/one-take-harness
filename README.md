<img src="docs/harness.svg" width="184" alt="Harness">

# One Take Harness

One Take Harness gives an LLM the tools to write, arrange and mix music. Describe the track you want or share a recording. You get an MP3 and a project you can keep working on together.

You can be specific about what you like and leave the rest to the agent. If the bass line works but the sound feels too heavy, ask it to try another instrument and keep the notes and timing. You can listen to both takes before you decide.

![From the brief through research, sound selection, arrangement and export. Your feedback guides the next edit.](docs/workflow.svg)

## Fast install

You'll need Python 3.14 and FFmpeg with ffprobe. Both methods below install Core.

**With an LLM**

Paste this into an agent that can run terminal commands.

```prompt
Clone https://github.com/vanyashuvalov/one-take-harness.git into a new folder. Read AGENTS.md, run sh install.sh, verify Core is ready and use .venv/bin/python for this project.
```

**From the terminal**

```sh
git clone https://github.com/vanyashuvalov/one-take-harness.git
cd one-take-harness
sh install.sh && source .venv/bin/activate
```

**Download a ZIP**

| Download | What's included | System |
| --- | --- | --- |
| [Full](https://github.com/vanyashuvalov/one-take-harness/releases/download/v1.0.1/One-Take-Full-macOS-arm64.zip) | Everything in Core, plus 607 Surge XT presets and 15 recorded acoustic instruments | macOS 14 or later on Apple Silicon with Xcode Command Line Tools |
| [Core](https://github.com/vanyashuvalov/one-take-harness/releases/download/v1.0.1/One-Take-Core.zip) | Agent instructions, reference analysis, Sound Box, sequencer, sampler and effects | Tested on macOS. Stereo rendering also passed on Ubuntu. |

Unzip the download and run `sh install.sh` inside the folder. Full installs the instruments automatically. Keep the `Banks` folder in place. The installer prints `607 15` when it finds all the presets and instruments.

Both editions can [split recordings into stems](#stem-separation). Download the Demucs model separately if you need it. Native Windows isn't supported yet.

[Checksums and source code](https://github.com/vanyashuvalov/one-take-harness/releases/tag/v1.0.1)

## One-shot tracks

Each track came from a single prompt. These are the original MP3s the agent exported, with no human edits.

| Track | Prompt | Time |
| :--- | :--- | ---: |
| [**Sly**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Sly.mp3) | Make an original Boris Brejcha type high-tech minimal techno track. Send me the finished MP3. | 4:44 |
| [**The Long Exhale**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/The-Long-Exhale.mp3) | Compose an original intimate chamber neoclassical piece that grows from quiet unease to a sense of relief. Send me the finished MP3. | 1:57 |
| [**Multiball**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Multiball.mp3) | Make a 90-second instrumental math rock track that sounds like a pinball machine breaking its own high score. Send me the finished MP3. | 1:30 |
| [**After the Last Light**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/After-the-Last-Light.mp3) | Make an original deep house track for a night drive as the city gives way to open road. Keep it intimate and a little bittersweet, with a groove that pulls me forward. I want a moment when the whole track opens up and something familiar feels different when it comes back. Send me the finished MP3. | 3:02 |
| [**Last Exit**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Last-Exit.mp3) | Make an original atmospheric drum and bass track that feels like racing home just before sunrise. Send me the finished MP3. | 2:32 |

## How it works

### [Reference analysis](kit/reference/tools.md)

The agent can look at a whole recording, then zoom in on a passage to see what changed. In *Sly*, the kick drops out at 2:03 and comes back at 2:49. The waveform shows where that break sits in the arrangement.

![Sly waveform with the first drop, break, return and outro marked in time.](docs/references.svg)

### [Sound Box](kit/SOUND_BOX.md)

The agent can try different samples and presets over the same part. For *Sly*, it compared two kicks from the same kit. Kick A dies away sooner, leaving more room for the bass.

![The first 500 milliseconds of two kicks from Warehouse Nine. Kick A fades earlier than Kick B.](docs/sounds.svg)

### [Sequencer](kit/SESSION.md)

You can change the performance, the instrument or the mix separately. Here the agent switches from electric piano to grand piano. The notes, rests and timing stay the same.

![Two piano parts with identical timing and pitches played on different instruments.](docs/sequencer.svg)

## Working with your agent

Open the project folder in your agent and ask it to read [AGENTS.md](AGENTS.md). You can put reference recordings in the folder or point the agent to files on your computer.

To keep a take you like, ask the agent to [save a version](kit/SESSION.md) with the score, samples and settings. You can restore it in a new folder and try a different arrangement without overwriting the first one.

Audio processing runs locally. Your agent may send prompts, files or previews to its model provider. Use a dedicated project folder and keep credentials elsewhere. Review unfamiliar scripts before running them. They run with your account's permissions.

### Codex CLI

If you use Codex CLI, sign in and save your brief in `brief.txt`. Run `python compose.py < brief.txt` with the virtual environment active. This starts two sessions on your account, one for sketches and one for production.

### Stem separation

Demucs estimates four parts from a recording. You can listen to the drums, bass, vocals and remaining instruments separately. Some sounds may bleed between parts.

Run these commands from the project folder after installation. Start your agent from the same shell so it can find the model.

Check the [model terms](kit/reference/tools.md#study-a-passage) before downloading.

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

<img src="docs/oth.svg" width="66" alt="OTH">
