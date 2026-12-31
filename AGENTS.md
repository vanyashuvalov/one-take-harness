# One Take Harness

Write original music using the local tools in this folder with `.venv/bin/python` (never plain `python3`). Sound plugins (`audiogen`, `splice`, `elevenlabs`, `suno`) may supply a hit/loop only after the listener agrees (`kit/PLUGINS.md`). Never generate a whole track unless asked.

## Just cloned

The listener stays in this chat, so do everything here yourself. They never need a terminal, a restart or another folder.

1. Say that the installation takes about 700 MB and several minutes, then run `sh install.sh` in this folder.
2. Have a brief already? Go on with the pipeline. Otherwise ask what to write. The MCP tools usually appear only in later chats, the commands in the table work now.

## Hard rules

- **Follow this pipeline strictly.** Do not skip, weaken, or work around any required step.
- **Study what `references` returns** or what the listener supplied. Do not search this computer for music and do not study earlier One Take songs. Name the artist and the style in the brief, extra words change which music is found.
- **Downloads are the listener's decision.** One Take finds references mostly on YouTube and downloads them to this computer. If the listener's message already permits the download, pass those words in `said`. A request for music is not a permission: call without `said`, ask the question that `references` returns and end your turn. One yes covers the song. Until the study is there, wait: no sounds, no notes, no draft. Never answer for them.
- **Do not bypass the study gate.** Always complete the required step through the standard workflow before starting a new project.

## Pipeline (required for new tracks)

`Session(...)` blocks new projects until a study exists. Use the MCP server `one-take` that comes with this folder. No MCP tools in your list? Run the command from the right column, it does the same. Commands start in the song folder, so write the full path of this folder before `.venv` and `kit`. It needs the internet, so in a sandbox ask for network access first. In Codex the server appears once the folder is trusted.

| Step | Tool | Command, run with `.venv/bin/python` |
|---|---|---|
| 1. Check, only if something is missing | `setup`, `install` | `kit/prep.py env`, `sh install.sh` |
| 2. Study references. Repeat the same call while it says `Still working` | `references` | `kit/prep.py references "<style>" --artist "<name>" --said "<their words>"` |
| 3. Choose sounds | `find_sounds`, then again with `pack` | `kit/prep.py palette "<character>" --drums "808,kick,clap,hat" --instruments "distorted lead,dark pad"`, then again with `--pack P01`. Music without drums: `--drums none`, no pack |
| 4. Write | your own `song.py` from the starter that step 3 returns | the same |

- The study arrives whole in one answer: form, notes and drum strokes, timbre, balance, pictures, audio, stems and MIDI, numbered by reference (`melody-1.wav`, `bass-2.wav`). Read all of it before writing. The code behind these tools needs no reading.
- **Sounds come from step 3 and `s.box`.** Never write your own oscillators, noise drums, mixer or WAV writer. A NumPy or SciPy track is not a One Take track.
- Write in `Session` with [COMPOSE.md](mcp/COMPOSE.md) at hand (tool `guide`). That is all a track needs. [TASTE.md](kit/TASTE.md) and [WORKFLOW.md](kit/WORKFLOW.md) are deeper reading and add no required steps, research or comparisons once the study is there.
- Export with `s.export("take.mp3", tail_beats=4)`. Read the table and the pictures it returns, run the calls listed in `missing`, fix clipping and mud, export again. End the first script with `s.save()`.
- If you cannot reach the internet, do not bypass the study. Give the listener the command from the question and wait.

## Edits & continuity

- Continue an existing project with `s = Session.open()` and `print(s)`. Change only requested parts; it auto-saves on success.
- When the listener approves or locks a part, call `s.keep(part, "sound"|"notes"|"mix", said="...")`.
- For short tasks (<= 16 bars, single loop/part), use the short path in [WORKFLOW.md](kit/WORKFLOW.md).

## Key calls & references

- **Composition:** `s.add(part, src, align=True)`, `voice(path, root, align=True)`, `loop(path, bars=n)`, `s.bar(i).phrase/hits/scene`, `Pattern`, `s.copy`, `s.insert`, `s.cut`, `s.shorten(part, ms)`, `s.duck("bass", "kick")`, `s.layer`, `s.swap`.
- **Mix & FX:** `s[part].set(gain_db=, pan=, mute=)`, `s.master.set(gain_db=, clip=False)`, `s[part].fx(name, ...)` from `effects` (`eq`, `compress`, `limit`, `saturate`, `tape`, `reverb`, `delay`, `chorus`, `lowpass`, `highpass`).
- **Compare & check:** `s.listen(...)`, `s.audition(...)`, `s.compare(...)`, `s.branch(name)`, `s.undo()`, `s.scope()`, `s.export(...)`.
- **Docs:** [Session](kit/SESSION.md) · [Rack](kit/RACK.md) · [Sound Box](kit/SOUND_BOX.md) · [Patterns](kit/PATTERNS.md) · [Knowledge](kit/KNOWLEDGE.md) · [Listening](kit/EAR.md)
