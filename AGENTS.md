# One Take Harness

Write original music using the local tools in this folder with `.venv/bin/python` (never plain `python3`). Sound plugins (`audiogen`, `splice`, `elevenlabs`, `suno`) may supply a hit/loop only after the listener agrees (`kit/PLUGINS.md`). Never generate a whole track unless asked.

## Hard rules

- **Follow this pipeline strictly.** Do not skip, weaken, or work around any required step.
- **Study what `find_references` returns** or what the listener supplied. Do not search this computer for music and do not study earlier One Take songs. Name the artist and the style in the brief, extra words change which music is found.
- **Downloads are the listener's decision.** `study_references` asks them where the app can show a question. Until they answer, wait: no sounds, no notes, no draft. If they decline, stop and ask which references to take instead. Never answer for them, never run `--allow` or write the consent file yourself.
- **Do not bypass the study gate.** Always complete the required step through the standard workflow before starting a new project.

## Pipeline (required for new tracks)

`Session(...)` blocks new projects until a study exists. Use the MCP server `one-take` that comes with this folder. No MCP tools in your list? Run the command from the right column in the song folder, it does the same. It needs the internet, so in a sandbox ask for network access first. In Codex the server appears once the folder is trusted.

| Step | Tool | Command, run with `.venv/bin/python` |
|---|---|---|
| 1. Check, only if something is missing | `setup`, `install` | `kit/prep.py env`, `sh install.sh` |
| 2. Choose references | `find_references` | `kit/prep.py scan "<brief>"` |
| 3. Study them | `study_references` | `kit/prep.py study --recordings R01,R02 --lessons L01` |
| 4. Choose sounds | `find_sounds`, then again with `pack` | `kit/prep.py palette "<character>" --drums "808,kick,clap,hat" --instruments "distorted lead,dark pad"`, then again with `--pack P01` |
| 5. Write | your own `song.py` from the starter that step 4 returns | the same |

- The study arrives whole in one answer: form, notes and drum strokes, timbre, balance, pictures, audio, stems and MIDI, numbered by reference (`melody-1.wav`, `bass-2.wav`). Read all of it before writing. The code behind these tools needs no reading.
- **Sounds come from step 4 and `s.box`.** Never write your own oscillators, noise drums, mixer or WAV writer. A NumPy or SciPy track is not a One Take track.
- Write in `Session` with [COMPOSE.md](mcp/COMPOSE.md) at hand (tool `guide`). For a full track read [TASTE.md](kit/TASTE.md) and the stages after research in [WORKFLOW.md](kit/WORKFLOW.md).
- Export with `s.export("take.mp3", tail_beats=4)`. Read the table and the pictures it returns, run the calls listed in `missing`, fix clipping and mud, export again. End the first script with `s.save()`.
- If you cannot reach the internet or run commands, do not bypass the study. Give the listener one command for the song folder and wait: `<harness>/.venv/bin/python <harness>/kit/prep.py auto "<brief>"`

## Edits & continuity

- Continue an existing project with `s = Session.open()` and `print(s)`. Change only requested parts; it auto-saves on success.
- When the listener approves or locks a part, call `s.keep(part, "sound"|"notes"|"mix", said="...")`.
- For short tasks (<= 16 bars, single loop/part), use the short path in [WORKFLOW.md](kit/WORKFLOW.md).

## Key calls & references

- **Composition:** `s.add(part, src, align=True)`, `voice(path, root, align=True)`, `loop(path, bars=n)`, `s.bar(i).phrase/hits/scene`, `Pattern`, `s.copy`, `s.insert`, `s.cut`, `s.shorten(part, ms)`, `s.duck("bass", "kick")`, `s.layer`, `s.swap`.
- **Mix & FX:** `s[part].set(gain_db=, pan=, mute=)`, `s.master.set(gain_db=, clip=False)`, `s[part].fx(name, ...)` from `effects` (`eq`, `compress`, `limit`, `saturate`, `tape`, `reverb`, `delay`, `chorus`, `lowpass`, `highpass`).
- **Compare & check:** `s.listen(...)`, `s.audition(...)`, `s.compare(...)`, `s.branch(name)`, `s.undo()`, `s.scope()`, `s.export(...)`.
- **Docs:** [Session](kit/SESSION.md) · [Rack](kit/RACK.md) · [Sound Box](kit/SOUND_BOX.md) · [Patterns](kit/PATTERNS.md) · [Knowledge](kit/KNOWLEDGE.md) · [Listening](kit/EAR.md)
