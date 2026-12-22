# Installing One Take Harness

One Take runs music tools on your computer. Your AI agent supplies the language model. If you already use an agent that can read project files and run terminal commands, you can keep using it. A chat that can only exchange messages cannot run this setup.

## Choose an edition

**Full** is the default. It includes Core, 607 live Surge XT presets and 15 sampled acoustic instruments. **Core** skips the banks and the synth build. Both editions use the same agent, sequencer, Sound Box, effects and reference tools. [Stem separation](#stem-separation) is optional in both.

## Requirements

Use Git, Python 3.14 and FFmpeg with ffprobe. Full also needs curl and a C++ compiler.

| System | Setup for Full |
| --- | --- |
| macOS | Install Xcode Command Line Tools with `xcode-select --install`. Apple Silicon on macOS 14+ uses the prebuilt Surge library. Other Macs build from source. |
| Linux | On Ubuntu, install the build tools with `sudo apt install build-essential curl git ffmpeg libasound2-dev libsqlite3-dev`. Install Python 3.14 with venv support. |
| Windows | Use [WSL2 with Ubuntu](https://learn.microsoft.com/windows/wsl/install). Follow the Linux instructions inside Ubuntu. Clone under your Linux home folder and run your agent there. Native PowerShell is unsupported. |

Check the tools in the same terminal your agent will use.

```sh
git --version
python3.14 --version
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

For Core only, replace the last command with `sh install.sh --core`. To add the banks later, run `sh install.sh` in the same folder. Running `--core` again keeps any installed banks.

The installer creates a local environment in `.venv`. For Full, wait past `Core ready` until you see `Full ready: 607 Surge XT presets and 15 acoustic instruments`. A failed build stops the installation.

The installer checks the SHA-256 of the [release archives](https://github.com/vanyashuvalov/one-take-harness/releases/tag/v1.0.2) and extracts only the Banks folder from the 59 MB Full ZIP. Keep it in place. Source builds also download the 100 MB Surge source archive and compile a local host using CMake and Ninja. The first build can take several minutes.

## Start a chat

Send your brief in the chat that installed One Take. If you installed it yourself, open the folder containing `AGENTS.md` in your agent and start a new chat. You can use this prompt with your own brief.

```prompt
Read AGENTS.md and follow the One Take workflow for this project.
Use .venv/bin/python for all music tools. Here’s my brief…
```

Use whichever model you have connected to your agent. The installer sets up the music tools only. If your agent runs in a terminal, start it from the project root using its usual command. If it does not load project instructions automatically, include the prompt above in your first message.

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

## Custom sketch workers

If your host can start a fresh worker, follow the [sketch task](kit/WORKFLOW.md#1-open-the-brief). The worker returns just the pair.

For a host with its own API integration, run `.venv/bin/python kit/sketchbook.py --worker /absolute/path/to/adapter` with the brief on standard input. Supply your own trusted executable. It receives a JSON object with `task` and `brief`, starts a fresh session and prints a JSON array of 20 strings. The helper returns only the pair. The adapter runs with your permissions in a temporary folder. Keep credentials out of the brief.
