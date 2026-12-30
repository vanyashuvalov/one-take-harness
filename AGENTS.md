# One Take Harness

Write original music using the local tools in this folder with `.venv/bin/python` (never plain `python3`). Sound plugins (`audiogen`, `splice`, `elevenlabs`, `suno`) may supply a hit/loop only after the listener agrees (`kit/PLUGINS.md`). Never generate a whole track unless asked.

## Hard rules

- **Follow this pipeline strictly.** Do not skip, weaken, or work around any required step, even if doing so would finish the task faster.
- **Never bypass the study gate:** never write or edit `.study/reference_ready.json` manually, never call internal functions such as `refs._write_ready_manifest(...)`, never pass `_opening=True` to start a new project, never pass `--target-recordings 0 --target-lessons 0`, and never render outside `Session(...)` to avoid checks.
- **Never fake references:** never substitute drum one-shots, local samples, or `.soundbox/audio/` files for reference recordings or lessons.
- **Stop cleanly when blocked:** if your environment or policy prevents running `kit/prep.py scan`/`study`, stop **before** composing, state the exact blocker honestly, and give the user the single command `<harness>/.venv/bin/python <harness>/kit/prep.py auto "<brief>"` to run in the project folder. Never report a skipped or bypassed step as "unavailable" or "complete".

## Pipeline (required for new tracks)

`Session(...)` blocks new projects until `.study/reference_ready.json` exists. Follow this order:

1. **Check environment**
   `.venv/bin/python kit/prep.py env`
   If `.venv` is missing or tools fail, run `sh install.sh` or follow [INSTALL.md](INSTALL.md). Report missing `surge_xt` / `htdemucs` honestly; work with what is available.
2. **Scan candidates** (blind IDs only)
   `.venv/bin/python kit/prep.py scan "<brief>"`
3. **Study selected IDs** (writes `RESEARCH.md`)
   `.venv/bin/python kit/prep.py study --recordings R01,R02 --lessons L01`
   Fallback only if unable to choose: `--skip`. Read the digest and open any linked plots before composing.
   *If you cannot run `scan`/`study` in your environment:* do not bypass the gate or give up. Give the user this one command to run in the project folder, wait for them to say done, then read `RESEARCH.md` and continue:
   `<harness>/.venv/bin/python <harness>/kit/prep.py auto "<brief>"`
4. **Pick sounds after study** (match the studied character)
   `.venv/bin/python kit/prep.py palette "<character>" --roles "808,kick,clap,hat,snare"`
   `.venv/bin/python kit/prep.py palette "<character>" --pack P01 --roles "808,kick,clap,hat,snare"`
   Apply printed `s.shorten(...)` hints when 808/kick tails exceed beat spacing.
5. **Compose, inspect, export**
   - Build in `Session(bpm, key=key)` with `s.box` (read [WORKFLOW.md](kit/WORKFLOW.md) and [TASTE.md](kit/TASTE.md)).
   - Check low-end/mono overlaps with `s.score().check(mono=['808'])`.
   - Measure full mix and stems with `s.scope()` — read `summary` and open `plots`. Fix clipping and mud before finishing.
   - Export with `s.export("take.mp3", tail_beats=4)` (and `.wav` if requested). End the first script with `s.save()`.

## Edits & continuity

- Continue an existing project with `s = Session.open()` and `print(s)`. Change only requested parts; it auto-saves on success.
- When the listener approves or locks a part, call `s.keep(part, "sound"|"notes"|"mix", said="...")`.
- For short tasks (<= 16 bars, single loop/part), use the short path in [WORKFLOW.md](kit/WORKFLOW.md).

## Key calls & references

- **Composition:** `s.add(part, src, align=True)`, `voice(path, root, align=True)`, `loop(path, bars=n)`, `s.bar(i).phrase/hits/scene`, `Pattern`, `s.copy`, `s.insert`, `s.cut`, `s.shorten(part, ms)`, `s.duck("bass", "kick")`, `s.layer`, `s.swap`.
- **Mix & FX:** `s[part].set(gain_db=, pan=, mute=)`, `s.master.set(gain_db=, clip=False)`, `s[part].fx(name, ...)` from `effects` (`eq`, `compress`, `limit`, `saturate`, `tape`, `reverb`, `delay`, `chorus`, `lowpass`, `highpass`).
- **Compare & check:** `s.listen(...)`, `s.audition(...)`, `s.compare(...)`, `s.branch(name)`, `s.undo()`, `s.scope()`, `s.export(...)`.
- **Docs:** [Session](kit/SESSION.md) · [Rack](kit/RACK.md) · [Sound Box](kit/SOUND_BOX.md) · [Patterns](kit/PATTERNS.md) · [Knowledge](kit/KNOWLEDGE.md) · [Listening](kit/EAR.md) · [Reference tools](kit/reference/tools.md)
