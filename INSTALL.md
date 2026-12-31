# Installing One Take Harness

One Take runs music tools on your computer. Your AI agent supplies the language model. If you already use an agent that can read project files and run terminal commands, you can keep using it. A chat that can only exchange messages cannot run this setup.

## Choose an edition

**Full** is the default. It includes Core, 607 live Surge XT presets, 15 sampled acoustic instruments, [stem separation](#stem-separation) and the runtime that YouTube links need. **Core** skips these. Both editions use the same agent, sequencer, Sound Box and effects. In Core, studies cover the mix alone and YouTube links need Node.js. Singing needs a [separate engine](kit/vocal/render.md) and a voice of your choice in both.

## Requirements

Use Git, FFmpeg with ffprobe and Python 3.14 (3.13 on Intel Macs). Full also needs curl. The installer selects a prebuilt engine for the current platform.

| System | Setup for Full |
| --- | --- |
| macOS | macOS 14 or later on Apple Silicon or Intel. |
| Linux | x86-64 or ARM64 with glibc 2.35 or newer. On Ubuntu, install `curl`, `git`, `ffmpeg` and Python 3.14 with venv support. |
| Windows | Use [WSL2 with Ubuntu](https://learn.microsoft.com/windows/wsl/install). Follow the Linux instructions inside Ubuntu. Clone under your Linux home folder and run your agent there. Native PowerShell is unsupported. |

Check the tools in the same terminal your agent will use.

```sh
git --version
python3.14 --version  # Intel Mac: python3.13 --version
ffmpeg -version
ffprobe -version
```

## Install

Paste the [install prompt](README.md#fast-install-full) into your agent or run these commands yourself.

```sh
git clone https://github.com/vanyashuvalov/one-take-harness.git
cd one-take-harness
sh install.sh
```

For Core only, replace the last command with `sh install.sh --core`. To add the rest later, run `sh install.sh` in the same folder. Running `--core` again keeps any installed banks.

The installer creates a local environment in `.venv`. For Full, wait past `Core ready` until you see `Full ready`. A failed step stops the installation. Run the same command again to continue. Finished downloads are kept.

The first run downloads the [bank archive](https://github.com/vanyashuvalov/one-take-harness/releases/tag/v1.0.2) and a [platform package](https://github.com/vanyashuvalov/one-take-harness/releases/tag/surge-hosts-v1) with the Surge engine and measured preset profiles. One Take checks both downloads against pinned SHA-256 hashes, matches profiles to the factory patches, plays a test note and verifies the acoustic samples. Keep `Banks` in place for reinstalls.

### Local build

On other platforms the installer tries a local build. To request it explicitly use `sh install.sh --build`. This can take several minutes. On macOS install Xcode Command Line Tools. On Ubuntu install `build-essential libasound2-dev libsqlite3-dev`. The build measures every preset locally. If an archive fails verification, installation stops.

## Agent tools (MCP)

The repository brings an MCP server with the agent's instructions and tools for references and sounds. Claude Code, Codex, Cursor and Gemini CLI find it when you open this folder and ask once for your approval. To use it from other folders, see [mcp/README.md](mcp/README.md).

## Start a chat

Send your brief in the chat that installed One Take. If you installed it yourself, open the folder containing `AGENTS.md` in your agent and start a new chat. You can use this prompt with your own brief.

```prompt
Read AGENTS.md and follow the One Take workflow for this project.
Use .venv/bin/python for all music tools. Here’s my brief…
```

Use whichever model you have connected to your agent. The installer sets up the music tools only. If your agent runs in a terminal, start it from the project root using its usual command. If it does not load project instructions automatically, include the prompt above in your first message.

## Stem separation

Demucs estimates four parts from a recording. You can study the drums, bass, vocals and remaining instruments separately. Some sounds may bleed between parts, and two guitars stay together.

Full downloads the 169 MB [model](https://huggingface.co/HRSadeghi/demucs-onnx) to `.venv/htdemucs.onnx` and checks its hash. The [Demucs code](https://github.com/facebookresearch/demucs) is under MIT. The model page describes the weights as non-commercial, so check the terms if you use separated audio beyond study. To use a copy stored elsewhere, set `ONE_TAKE_DEMUCS` to its path.

## Check your setup

Run this from the folder containing `install.sh` to repeat the Core check without starting a model session.

```sh
.venv/bin/python -c 'from session import Session; from reference.pitches import model; model(); print("Core ready")'
```

- **Missing command**. Check the requirements in the same terminal your agent uses.
- **Python cannot import Session**. Confirm the working folder and use `.venv/bin/python`. If you moved the project, rerun `sh install.sh` there.
- **The chat ignores One Take**. Open the project root and ask the agent to read `AGENTS.md` and run the Core check before starting. If it lacks file or terminal access, switch to an agent that has both.

## Custom sketch workers

If your host can start a fresh worker, follow the [sketch task](kit/WORKFLOW.md#1-open-the-brief). The worker returns just the pair.

For a host with its own API integration, run `.venv/bin/python kit/sketchbook.py --worker /absolute/path/to/adapter` with the brief on standard input. Supply your own trusted executable. It receives a JSON object with `task` and `brief`, starts a fresh session and prints a JSON array of 20 strings. The helper returns only the pair. The adapter runs with your permissions in a temporary folder. Keep credentials out of the brief.
