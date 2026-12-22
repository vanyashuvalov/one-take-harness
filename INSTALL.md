# Installing One Take Harness

One Take runs music tools on your computer. Your AI agent supplies the language model. If you already use an agent that can read project files and run terminal commands, you can keep using it. A chat that can only exchange messages cannot run this setup.

## Requirements

Install Python 3.14 and FFmpeg, including ffprobe. You also need Git for the latest version. Check that your terminal can find them.

```sh
python3.14 --version
ffmpeg -version
ffprobe -version
git --version
```

If you want the bundled instruments, go to [Download a ZIP](#download-a-zip). For the latest tools and managed CLI checks, use Git.

## Install Core

You can paste the [install prompt](README.md#fast-install) into your agent or run these commands yourself.

```sh
git clone https://github.com/vanyashuvalov/one-take-harness.git
cd one-take-harness
sh install.sh
```

The installer creates a local Python environment in `.venv` and checks that Session and the pitch model load. Look for `Core ready` and wait for the installer to finish.

## Download a ZIP

| Download | What's included | System |
| --- | --- | --- |
| [Full](https://github.com/vanyashuvalov/one-take-harness/releases/download/v1.0.2/One-Take-Full-macOS-arm64.zip) | Everything in Core, plus 607 Surge XT presets and 15 recorded acoustic instruments | macOS 14 or later on Apple Silicon with Xcode Command Line Tools |
| [Core](https://github.com/vanyashuvalov/one-take-harness/releases/download/v1.0.2/One-Take-Core.zip) | Agent instructions, reference analysis, Sound Box, sequencer, sampler and effects | Tested on macOS. Stereo rendering also passed on Ubuntu. |

The v1.0.2 ZIPs predate the [managed CLI checks](#run-a-track-with-codex-cli). Unzip the download and run `sh install.sh` inside the folder. Full installs the instruments automatically. Keep the `Banks` folder in place. The installer prints `607 15` when it finds all the presets and instruments.

Both editions can [split recordings into stems](#stem-separation). Download the Demucs model separately if you need it. Native Windows isn't supported yet.

[Checksums and source code](https://github.com/vanyashuvalov/one-take-harness/releases/tag/v1.0.2)

## Start a chat

Send your brief in the chat that installed One Take. If you installed it yourself, open the folder containing `AGENTS.md` in your agent and start a new chat. You can use this prompt with your own brief.

```prompt
Read AGENTS.md and follow the One Take workflow for this project.
Use .venv/bin/python for all music tools. Here’s my brief…
```

Your agent runs the tools through the terminal. Its existing model connection handles the conversation. You only need Codex CLI for the automated option below.

## Run a track with Codex CLI

For an automated run, install [Codex CLI](https://developers.openai.com/codex/cli/) and run `codex` once to sign in. Save your request as `brief.txt` in the project root, then run this command from that folder.

```sh
.venv/bin/python compose.py < brief.txt
```

The script calls `codex exec` twice using your existing sign-in. One session sketches ideas and the other produces the track. The script checks research notes, Sound Box cards, Scope, export and the saved project. If a check fails, the draft stays on disk. Use `--pair-only` for just the two ideas.

## Stem separation

Demucs estimates four parts from a recording. You can listen to the drums, bass, vocals and remaining instruments separately. Some sounds may bleed between parts.

Run these commands from the project folder after installation. Start your agent from the same shell so it can find the model.

Check the [model terms](kit/reference/tools.md#study-a-passage) before downloading.

```sh
curl -fL https://huggingface.co/HRSadeghi/demucs-onnx/resolve/9128f6ee0f1b8e333b5b8d12613aefb3bebc249a/htdemucs.onnx \
  -o .venv/htdemucs.onnx
export ONE_TAKE_DEMUCS="$PWD/.venv/htdemucs.onnx"
```

The export applies to this shell and processes launched from it. If you start a new shell, set the variable again.

## Check your setup

Run this from the folder containing `install.sh` to repeat the Core check without starting a model session.

```sh
.venv/bin/python -c 'from session import Session; from reference.pitches import model; model(); print("Core ready")'
```

- **Missing command**. Check the requirements in the same terminal your agent uses.
- **Python cannot import Session**. Confirm the working folder and use `.venv/bin/python`. If you moved the project, rerun `sh install.sh` there.
- **The chat ignores One Take**. Open the project root and ask the agent to read `AGENTS.md` and run the Core check before starting. If it lacks file or terminal access, switch to an agent that has both.
- **The CLI cannot start Codex**. Run `codex login status` in the same terminal and check that the executable is available and signed in.

## Custom sketch workers

If your host can start a fresh worker, follow the [sketch task](kit/WORKFLOW.md#1-open-the-brief). The worker returns just the pair.

For a host with its own API integration, run `.venv/bin/python kit/sketchbook.py --worker /absolute/path/to/adapter` with the brief on standard input. Supply your own trusted executable. It receives a JSON object with `task` and `brief`, starts a fresh session and prints a JSON array of 20 strings. The helper returns only the pair. The adapter runs with your permissions in a temporary folder. Keep credentials out of the brief.
