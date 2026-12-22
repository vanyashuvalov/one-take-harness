# One Take Harness

One Take Harness is a music production agent for LLMs. Start with a description, a reference track or something you’ve recorded. The agent writes and mixes the music in an editable project, so you can keep what you love and change the rest.

## Fast install

You'll need Python 3.14 and FFmpeg with ffprobe. Both methods below install Core.

**With an LLM**

Paste this into an agent that can run terminal commands.

```prompt
Clone https://github.com/vanyashuvalov/one-take-harness.git into a new folder.
Work from its root. Read AGENTS.md in full, run sh install.sh and verify Core is ready.
Use .venv/bin/python. Wait for my brief.

For every music request in this project, follow AGENTS.md strictly.
For new tracks, read kit/TASTE.md and follow kit/WORKFLOW.md in order.
Use One Take for sound selection, sequencing, analysis, export and versioning.
Keep custom Python inside that workflow. Never replace it with a standalone generator.
If a required step is blocked, try the documented fallback. Report any remaining
blocker and keep the draft. Only call a track finished after the required checks.
```

**From the terminal**

```sh
git clone https://github.com/vanyashuvalov/one-take-harness.git
cd one-take-harness
sh install.sh && source .venv/bin/activate
```

**Run a session**

For chat, open the cloned folder as your project and start a fresh conversation there. Ask the agent to follow [AGENTS.md](AGENTS.md) for your brief. Keep edits in the same project.

For a managed original, sign in to Codex CLI and save your request as `brief.txt` in the project root. Run one job per folder.

```sh
.venv/bin/python compose.py < brief.txt
```

The CLI runs a private sketch session and a producer session. It checks the research notes, Sound Box card generation, full-rack Scope, export and saved project. A missing submission leaves a draft and returns a nonzero exit code. These checks cannot verify listening or artistic quality. Use `--pair-only` to draw just the two ideas.

**Download a ZIP**

| Download | What's included | System |
| --- | --- | --- |
| [Full](https://github.com/vanyashuvalov/one-take-harness/releases/download/v1.0.2/One-Take-Full-macOS-arm64.zip) | Everything in Core, plus 607 Surge XT presets and 15 recorded acoustic instruments | macOS 14 or later on Apple Silicon with Xcode Command Line Tools |
| [Core](https://github.com/vanyashuvalov/one-take-harness/releases/download/v1.0.2/One-Take-Core.zip) | Agent instructions, reference analysis, Sound Box, sequencer, sampler and effects | Tested on macOS. Stereo rendering also passed on Ubuntu. |

For the managed CLI described above, use the Git checkout. The v1.0.2 ZIPs predate those checks. Unzip the download and run `sh install.sh` inside the folder. Full installs the instruments automatically. Keep the `Banks` folder in place. The installer prints `607 15` when it finds all the presets and instruments.

Both editions can [split recordings into stems](#stem-separation). Download the Demucs model separately if you need it. Native Windows isn't supported yet.

[Checksums and source code](https://github.com/vanyashuvalov/one-take-harness/releases/tag/v1.0.2)

## About

One Take gives a language model the tools to work on a song with you. You decide how much direction to give. A single sentence can leave room for the agent to explore. A voice memo and a few references can tell it exactly what you want to keep.

The agent can study how a recording works, try different sounds against the same backing and write individual parts. The tools can show where a note lands or how long a drum rings out. You decide whether it feels right.

- Work with your AI agent in plain language, even if you’ve never studied music theory or used a DAW.
- Produce music locally without a separate music generation service.
- Write songs, game loops and film scores.
- Combine ideas from different genres and reference tracks.
- Build a track around your own vocals, riffs or samples.
- Ask the agent to code custom instruments and effects.
- Change just the snare in the second chorus.
- Compare takes and restore earlier versions.
- Adjust the mix and check for clipping or timing problems.
- Export a 320 kbps MP3, a 32-bit float WAV or separate tracks.

![From the brief and initial ideas through research, sound selection, arrangement and export. Your feedback guides the next edit.](docs/workflow.svg)

[How the agent comes up with ideas](#musical-sketchbook)

## One-shot tracks

Each track came from a single prompt. These are the original MP3s the agent exported, with no human edits.

| Track | Prompt | Time |
| :--- | :--- | ---: |
| [**Sly**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Sly.mp3) | Make an original Boris Brejcha type high-tech minimal techno track. Send me the finished MP3. | 4:44 |
| [**The Long Exhale**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/The-Long-Exhale.mp3) | Compose an original intimate chamber neoclassical piece that grows from quiet unease to a sense of relief. Send me the finished MP3. | 1:57 |
| [**Multiball**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Multiball.mp3) | Make a 90-second instrumental math rock track that sounds like a pinball machine breaking its own high score. Send me the finished MP3. | 1:30 |
| [**After the Last Light**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/After-the-Last-Light.mp3) | Make an original deep house track for a night drive as the city gives way to open road. Keep it intimate and a little bittersweet, with a groove that pulls me forward. I want a moment when the whole track opens up and something familiar feels different when it comes back. Send me the finished MP3. | 3:02 |
| [**Last Exit**](https://github.com/vanyashuvalov/one-take-harness/releases/download/v0.1.1/Last-Exit.mp3) | Make an original atmospheric drum and bass track that feels like racing home just before sunrise. Send me the finished MP3. | 2:32 |

## Use cases

### Finish a demo

Share a rough guitar take. One Take can build the rhythm section and arrange the song around your original performance.

### Build a beat around a vocal

Give the agent an isolated vocal. It can follow your phrasing and place drum fills in the gaps between lines.

### Blend references

Pick what you like in each recording. The agent can study the groove of one track and the string arrangement of another, then write a new piece using both ideas.

### Score a scene

Share the timing of a scene and mark the key moments. The agent can time a musical change or a sudden silence to a specific cut.

### Make a game loop

Describe the setting and how long the loop should run. The agent can write the ending to flow back into the opening and preview the two together.

### Try a different chorus

Keep the vocal melody and ask for two chord progressions. Save each as a separate take so you can compare them.

### Refine a mix

Point out where the kick gets lost under the bass. The agent can inspect both parts in Scope and adjust their timing or balance.

### Continue in your DAW

Ask for separate WAV files with the same start time. Import them together to keep every part in sync.

## How it works

### Musical sketchbook

Ask for a deep house track for a night drive. One idea might be a bass line that finishes a phrase the keys leave open. Another might keep the same bass line all the way through and change the chords under it. Would you still hear the difference if both tracks used the same sounds? That's the question behind the sketchbook.

For a new track, give the agent your brief. It starts the sketchbook automatically. A fresh agent writes 20 short musical ideas, then [a small Python script](kit/sketchbook.py) draws two at random. The producer gets your brief and those two suggestions. The other 18 stay in the sketch session.

The producer studies the recordings and available sounds before committing to a direction. It can use either idea, combine them or take a different route. This gives the same request different starting points without asking you to invent a new prompt every time.

The host needs to load [AGENTS.md](AGENTS.md) and run Python. It can use a native subagent or a separate session through an authorized API adapter. If only one session is available, the same agent writes the list and runs the draw. It has seen all 20 ideas in that case. Edits and faithful recreations skip this step.

![Two of twenty sketches are drawn at random. In one, the bass answers the keys. In the other, the chords change over a repeating bass line.](docs/sketchbook.svg)

### [Research](kit/WORKFLOW.md#2-discover-before-choosing)

The agent follows questions raised by your brief and the sketches. For that night drive, it might look for tracks where the harmony changes how a repeating bass line feels, then study how producers play those parts.

The workflow calls for at least three recordings and two independent lessons. The agent studies at least a minute of each where available, or the full piece if it's shorter. It records the passages it could check and flags gaps in access. It can also consult the [production library](kit/KNOWLEDGE.md) for help with a genre, playing technique or mixing question.

These are the passages the agent studied for *Sly* and the observations it recorded.

![Research notes from three recordings and two production lessons, with a one-minute passage from each.](docs/research.svg)

### [Reference analysis](kit/reference/tools.md)

The agent can look at a whole recording, then zoom in on a passage to see what changed. In *Sly*, the kick drops out at 2:03 and comes back at 2:49. The bass comes back eight bars before the kick. The top row shows the recording. Each mark below it represents a bar in the score where that part plays.

![Sly arrangement with a 24-bar kick break. The bass returns in the last eight bars of the break.](docs/references.svg)

For a closer look, the agent can [separate stems](#stem-separation), estimate notes as MIDI and compare a draft with a recording at the same point in time. Notes can be ambiguous when several instruments overlap.

### [Sound Box](kit/SOUND_BOX.md)

Sound Box keeps your samples, recordings and instrument previews together. The agent can [search for sounds](kit/SAMPLES.md), open drum kits from the web or use files you supply. Each import gets a card showing its attack, decay, spectrum and stereo image. The agent can look for similar sounds or ask for a wider range of alternatives.

The agent can try different samples and presets over the same part. For *Sly*, it compared two kicks from the same kit. In the passage below, the main bass note starts 230 ms after the kick. By then, Kick A has almost faded out. Kick B still has 24% of its energy left.

![The first 500 milliseconds of two kicks from Warehouse Nine. Kick A fades earlier than Kick B.](docs/sounds.svg)

### [Sequencer](kit/SESSION.md)

The agent can play directly into a bar or write a [pattern](kit/PATTERNS.md) and reuse it. A change to the last two beats of a single chorus can live in its own variation. The rest of the song keeps the original part.

You can change the performance, the instrument or the mix separately. In this example, the agent switches from electric piano to grand piano. The notes, rests and timing stay the same.

![Two piano parts with identical timing and pitches played on different instruments.](docs/sequencer.svg)

### [Instruments and effects](kit/RACK.md)

Each part has its own instrument, level, pan and effects. The agent can layer a second sound under a lead, shape the attack of a sample or let a delay trail into the next section. In *Sly*, the bass runs through a low-pass filter and saturation. The clap has its own delay and reverb.

![Three effect chains from Sly. The clap delay lasts 240 ms and the lead delay lasts 360 ms.](docs/effects.svg)

You can also bring a vocal recording and ask for a new backing around it. The [vocal tools](kit/vocal/render.md) cover scoring and mixing. Generating a singing voice requires a separate engine and voice bank.

### [Scope and export](kit/EAR.md)

Scope shows each instrument alongside the full mix over the same passage. If a bass note sounds late, the agent can compare its written start with the actual attack in the recording. This also works when the model can't listen to audio directly.

The agent exports WAV or MP3, then decodes the file to check its duration, channels, peaks and ending. You decide how the music feels.

In bar 13 of *Sly*, the score places the bass 230 ms after the kick. The bars below the audio show the written timing. The export details apply to the whole track.

![One bar of Sly with kick and bass events aligned to the mix. The full stereo MP3 lasts 4 minutes and 44 seconds and peaks at minus 1.03 dBFS.](docs/scope.svg)

### [Project versions](kit/SESSION.md#project-versions)

The agent saves the exported take with the score, samples and settings you need to edit it. If you prefer the drums from an earlier take, the agent can restore that version in a separate folder and compare the two. Keep the project folder when you move the music to another computer. The MP3 alone won't carry the arrangement.

![Example of two edits from the same original. Take A changes the piano and Take B changes the drums.](docs/versions.svg)

## Working with your agent

Open the project folder in your agent and ask it to read [AGENTS.md](AGENTS.md). You can put reference recordings in the folder or point the agent to files on your computer.

Audio processing runs locally. Your agent may send prompts, files or previews to its model provider. Use a dedicated project folder and keep credentials elsewhere. Review unfamiliar scripts before running them. They run with your account's permissions.

### Connecting an agent

If your host can start a fresh worker, follow the [sketch task](kit/WORKFLOW.md#1-open-the-brief). The worker returns just the pair.

For a host with its own API integration, run `python3 kit/sketchbook.py --worker /absolute/path/to/adapter` with the brief on standard input. Supply your own trusted executable. It receives a JSON object with `task` and `brief`, starts a fresh session and prints a JSON array of 20 strings. The helper returns only the pair. The adapter runs with your permissions in a temporary folder. Keep credentials out of the brief.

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
