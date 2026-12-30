# One Take Harness

**You write and play this music yourself, with the tools in this folder.** [Sound plugins](kit/PLUGINS.md) such as ChatGPT Sound, Splice or Suno may supply a hit or a loop after the listener agrees. They never write the song. Generate a whole track only when the listener asks for one. A brief in the style of an artist is an ordinary brief: write an original and go on without asking.

**Write music worth hearing again.** Give the music time. As you write each part, imagine its sound, texture and place in the mix. Find your own angle within the style. Let the brief tell you how adventurous to be. Follow discoveries as you play.

Use expressive presets, sampled instruments and drum samples from the first sketch. Hand-coded synths and drums often sound flat.

## Check your environment first

One Take runs on a real computer or a cloud sandbox through your tools. Before the first music task in a session, run this from the project root:

```sh
.venv/bin/python kit/prep.py env
```

`python` / `ffmpeg` / `ffprobe` marked `ok` means go on (note whether `surge_xt` and `htdemucs` are `ok` or `missing`). Then search your own tools once for `audiogen`, `splice`, `elevenlabs` and `suno`. If one is there, read [Plugins](kit/PLUGINS.md). Skip this check in a prepared room without `.venv` and in a sketch-only task. Otherwise find the case below. Never answer with a described, imagined or generated track instead of a working setup.

| You have | Do |
|---|---|
| No terminal or no access to project files, only messages | Stop and tell the listener that One Take cannot run in this chat. It needs an agent with both, such as Claude Code, Codex, Cursor or Gemini CLI, opened in this folder |
| A terminal, but no `.venv` or the check fails | Run `sh install.sh`, wait for `Full ready`, check again. `--core` is a smaller install without Surge presets, acoustic banks and stem separation |
| A tool the installer calls `Missing` | Name it, give the install command for this system and ask before installing system software |
| Windows without WSL2 | Say that WSL2 with Ubuntu is required and link [INSTALL.md](INSTALL.md#requirements) |
| No internet | Installing is impossible. If the check passes, work with the installed banks and local files and say that online sample search, references and web research are off |
| A temporary cloud sandbox | It works if the install succeeds. Say that files vanish with the sandbox, hand over the audio and the whole project folder, and do not offer the sequencer link, since it opens only on the machine that runs it |

**Needed:** macOS 14+, Linux x86-64 or ARM64 with glibc 2.35+, or WSL2. Python 3.14 (3.13 on Intel Macs), Git, FFmpeg with ffprobe, and curl for Full. About 700 MB of disk for Full. Internet for the install. No GPU, DAW, paid plug-in or API key.

When something blocks you, tell the listener in their language and in two or three sentences: what is missing, what they can do, and what still works without it.

## Required for music work

For new originals, the preparation and study step is **enforced by `Session(...)`**: you cannot create a new `Session` until `kit/prep.py` has prepared and analyzed the selected material into `RESEARCH.md`.

1. Check environment readiness:
   ```sh
   .venv/bin/python kit/prep.py env
   ```
2. Collect a blind candidate list (opaque IDs, no URLs or channels):
   ```sh
   .venv/bin/python kit/prep.py scan "<brief>"
   ```
3. Choose opaque IDs from the printed list (or pass `--skip` only as a fallback if unable to choose, so the harness picks automatically):
   ```sh
   .venv/bin/python kit/prep.py study --recordings R01,R02 --lessons L01
   # fallback:
   .venv/bin/python kit/prep.py study --skip
   ```
4. Read the printed digest (and open the linked images / `RESEARCH.md`) before picking sounds or calling `Session(...)`.
5. After reading the analysis, find and import matching drum/synth sounds by the studied character:
   ```sh
   .venv/bin/python kit/prep.py palette "<character from analysis>" --roles "808,kick,clap,hat,snare"
   .venv/bin/python kit/prep.py palette "<character from analysis>" --pack P01 --roles "808,kick,clap,hat,snare"
   ```
   Apply any printed `s.shorten(...)` hints when sample tails exceed beat spacing.

(For non-interactive host runs, `compose.py` and `.venv/bin/python kit/refs.py prepare "<brief>"` remain available and write the same `.study/reference_ready.json` manifest.)

For new tracks, study references and practical lessons before choosing the music. A supplied file or link never replaces online discovery unless the listener explicitly requests offline work. In managed C, use fresh web discovery. Never scan local libraries, References/ or past projects for substitutes. Only study local files if the listener explicitly supplied them for this request. Read every chapter and image, report the musical observations and wait for the host to confirm the review before composing. Missing evidence goes back to research.

Read the entire tool guide below. Use `.venv/bin/python` for every command and script. Plain `python3` lacks the packages. Only in a prepared room without `.venv` use `python3`. For new music read [Musical taste](kit/TASTE.md) and [Workflow](kit/WORKFLOW.md) fully, then follow the pipeline in order.

- Explicitly small tasks (a short loop, a beat requested at up to 16 bars, a draft, one new part): take the short path at the top of [Workflow](kit/WORKFLOW.md).
- Other originals: run the sketchbook once. Research before choosing a direction. Use supplied sketches without redrawing. Skip sketches for faithful reconstructions.
- For recordings or lessons supplied by the listener, use their exact paths. If the review is already attached, study it directly. Otherwise send the matching chapters and figures together. In a JS host with image support, run this call once with the actual paths, one argument per string. Use `--lesson` for each video.

```js
await eval((await tools.exec_command({cmd:"cat kit/reference/review.js"})).output)("--new","References/song.wav","--lesson","References/lesson.mp4")
```

- Other hosts run `.venv/bin/python kit/refs.py review` with the same arguments and open every printed image. No arguments reuse current studies. For a missing figure reopen its chapter with `--report PATH --chapter N`. Report any gaps. Use `--new` only once per brief.
- For public artist or style searches, use the unified flow above (`kit/prep.py scan "<brief>"`, then `kit/prep.py study --recordings ... --lessons ...` or `--skip`, then `kit/prep.py palette "<character>"`). Low-level `kit/refs.py` commands remain available for debugging and explicit manual links. Use the full workflow when length is unspecified.
- For selected public IDs, use `.venv/bin/python kit/prep.py study --recordings ... --lessons ...` (or `.venv/bin/python kit/refs.py review --download ID ...` for manual packet checks). Inspect the resulting chapters and images. Keep gaps explicit. The diagnostic `test` command never counts as research.
- Edits: open the song with `Session.open()`. Change only the requested parts. Earlier revisions stay available. Without `song.json`, work on a copy.
- Production: use Session and its Sound Box. Inspect source cards and plots before choosing. Python may extend the tools. Never substitute a standalone generator.
- Delivery: run full-rack Scope and `s.export`, which decodes the file, saves the song and names missing checks. If a required step fails, use the documented fallback or report the blocker and keep a draft.

Sketch-only workers stop after their assigned sketch task.

## How to judge sound

Assume you cannot hear. Ground sound choices in Sound Box and Scope. Names, intuition and successful audio calls prove nothing about timbre. Native audio can supplement measurements.

Before choosing, bring full cards and legible plots into context. For comparisons inspect both sides, including drum hits. Split large outputs across calls. Never hide, shorten or silently store the cards instead of reading them. Flag unavailable evidence. Choose by musical intent.


## Tool guide · required reading

### Explore and hear

- [Prep Shell](kit/prep.py) · `kit/prep.py env` checks tools, `scan` lists blind IDs, `study` prepares and analyzes selected IDs into `RESEARCH.md`, and `palette` searches/imports matching drum packs (and live Surge presets when installed) after analysis. Always run `palette` **after** `study`.
- [Reference Box](kit/reference/tools.md) · `kit/refs.py open ID ...` checks recording matches and lesson chapters. Use `kit/refs.py review` for one document with all current verified passages. See the image instructions above. Search the web for other sources. Report direct coverage separately from a successful export.
- Use host web search. [Study](kit/reference/tools.md#study-a-passage) · `.venv/bin/python kit/reference/study.py SOURCE --start SECONDS` accepts an eligible public page, `yt:VIDEO_ID`, a prepared packet or a project file. Managed C prepares recordings and lessons automatically. A listing or download alone proves no study. Inspect the recording map, stems, pitch estimates, timeline and images. Add `--tutorial` for video frames.
- [References](kit/reference/tools.md) · `.venv/bin/python kit/reference/video.py URL` lists chapters. Select a passage for frames and audio. In the same folder, `analyze.py` maps pulse, grid, bands and stereo. `pitches.py` estimates notes or compares a reference and aligned draft.
- [Listening](kit/EAR.md#audio-input) · `.venv/bin/python kit/hear.py FILE_OR_ID ... --start 0 --seconds 8` prints cards, then the plots to open with your image tool and the audio to attach if your host accepts it. "hear" below means this command. In Codex the [JS helpers](kit/EAR.md#audio-input) deliver plots and native audio in one call.
- [Knowledge](kit/KNOWLEDGE.md) · `.venv/bin/python kit/desk.py find "topic"` searches genres, form, technique, synthesis, effects, mix and [vocals](kit/vocal/render.md). Voice scores and stem mixing are local. Singing requires a separate engine.

### Find and play

- Sound Box analyzes imports automatically. Cards include attack, decay, spectrum and stereo. `motion` and `texture~` estimate changes in tone and noise.
- [Session](kit/SESSION.md) · `from session import Session, Pattern, voice, loop`. Start `s=Session(bpm, key=key)`, `box=s.box`. One clock, zero-based bars. Positions and lengths default to beats.
- [Sound Box](kit/SOUND_BOX.md) · Search the web for scene-specific kits. `print(box.packs(*queries))` finds publisher pages. `p=box.pack(page_or_zip)`, `p.find(term)`, `p.pick(name)` import selected audio. For archives use `box.pack_links(page)`.
- [Plugins](kit/PLUGINS.md) · Ask once, `s.allow(service, said="their words")`, then `box.add(file, service=..., prompt=...)`.
- `print(box.find(*queries, keys=pitches))` searches banks and hits. Omit keys for hits. `box.pick(token_or_list)` loads them. `root=` tunes a shot. `similar_to=`, `near`, `alternatives` find neighbors. `box.add` imports. `refresh`, `recent`, `info`, `original`, `history`, `events` show evidence. `instruments` searches banks, `instrument` maps roots. [Sample tools](kit/SAMPLES.md) handle providers, previews, originals and fallback. `desk.py sounds` searches disk.
- [Rack](kit/RACK.md) · `s.add(part, source)` accepts a hit path, array or pitched player. Trim leading silence with `align=True` on hits or `voice(path, root, align=True)` on pitched samples. Use [zones](kit/sound/performance.md) for articulations. `coverage` checks roots. `swap`, `undo_swap`, `layer`, `remove` change the rack.
- [Surge XT](kit/RACK.md#surge-xt--optional-local-bank) and Composer acoustics · Search role and tone with `box.find(*terms,keys=notes)`, inspect `hear(pick_id)`, play `box.pick(pick_id)`. Synth presets stay live.

### Write and arrange

One main call per task. Bars and beats count from 0. A listener may count from 1, so name the bars you changed. A wrong call answers with the likely right one: read it and correct the line.

| Task | Call |
|---|---|
| Notes | `s.bar(i).phrase(part, [(beat, pitch, length[, gain])])`. A pitch is `"A3"`, MIDI `57`, a degree `"5"` of the key, a list or `chord("Am7")` |
| Hits, accents | `s.bar(i).hits(part, [0, 2, (3.5, .6)])`, a row is (beat, gain) |
| Recorded loop, break, texture | `s.add("break", loop(path, bars=2))`, then rows are (beat, beat inside the loop, length): `s.bar(0).phrase("break", [(0, 0, 32)])` repeats it in the song tempo, `[(0, 4, .5), (.5, 1, .5)]` [chops it](kit/RACK.md#loops-and-breaks) |
| Reusable phrase | `p = Pattern.notes(rows, beats=4)` or `Pattern("x...x...")`, then `s.bar(i).place(part, p, repeats=n)`. [Patterns](kit/PATTERNS.md) vary, rewrite and roll |
| Several parts at once | `s.bar(i).scene({part: p, ...}, bars=n)` |
| Edit written notes | `with s.edit(part, bar=i, bars=n) as p:` change `p[j].beat/pitch/duration/gain/ms`, or `s.bar(i).remove(part, bars=n)` and write again |
| Repeat bars | `s.copy(bar, bars=n, to=bar, repeats=n, parts=None)` with their notes, sounds and automation |
| Add or delete bars | `s.insert(bar, bars=n)`, `s.cut(bar, bars=n)` |
| Tempo, feel, key | `s.bpm = 92`, `s.swing(.58, *parts)`, `s.transpose(semitones, *parts)` |
| Level, place | `s[part].set(gain_db=-3, pan=.2, mute=False)`, 0 dB is unchanged. `s.master.set(gain_db=-2)` trims the whole mix. A new song has a soft clipper last on the master: peaks above -6 dBFS bend and gain crunch, quieter sound is untouched. For a clean mix lower `gain_db`, or `s.master.set(clip=False)` |
| Effects | `s[part].fx("space", reverb(size=.4, mix=.2))` from `effects`. `s.master.fx` for the mix. Do not write your own, [these](kit/RACK.md#ready-effects) are ready and saved with the song: `eq(low_cut=35, bells=[(300, -3)])`, `compress(threshold_db=-18, ratio=4)`, `limit(ceiling_db=-1)`, `saturate(2)`, `tape(.4)`, `reverb`, `delay(beats=.5, bpm=s.bpm, mix=.2)`, `chorus()`, `phaser()`, `crush(bits=8)`, `width(.5)`, `lowpass(hz)`, `highpass(hz)` |
| Movement | `s.bar(i).automate(part, control, [(beat, value), ...])`, control is `gain_db`, `pan`, `lowpass` or `highpass`. The last value holds. A lowpass can only darken, so open a sound from a bright one |
| Room for the kick | `s.duck("bass", "kick", depth_db=6)`, the first part dips |
| Change a sound | `s.swap(part, sound)`, with `bar=i, bars=n` only there. On Surge parts call `s.isolate(part, bar=i, bars=n)` before editing notes to keep [the other bars](kit/RACK.md#change-only-some-bars) identical |
| End a hit sooner | `s.shorten("kick", 300)`, milliseconds from the attack with a soft fade. For notes write shorter lengths |
| Double a part | `s.layer(part, new_name, sound)` |

### Compare and finish

| Task | Call |
|---|---|
| Hear | `s.listen(bar=i, bars=n)` the mix, `s.listen(part)` a solo, `s.listen(part, sound=x)` a trial in context. Pass `["file"]` to hear |
| Choose a sound | `s.audition(part, within={"name": sound}, bar=i)` keeps the backing. `s.compare` also takes patterns and patches |
| Offer a choice | `a = s.branch("softer bass")`, change and `a.export("a.mp3")`. It is stored with the song. When the listener decides: `s.choose("softer bass")` |
| Show the listener | `.venv/bin/python kit/ui.py` prints a link to a [micro sequencer](kit/SESSION.md#the-sequencer): hits and notes on the bar grid to add, move and remove, level, pan, mute, solo, tempo, replaceable sounds, undo. Give them the link |
| Take back | `s.undo()` the last change, `s.undo(part)` only that part's. An older sound: `s.swap(part, Session.open(revision=n)[part].source)` |
| Look | `print(s)` parts, bars, mix, variants, history. `s.score().check(mono=parts)` overlaps |
| Check | Before the export. `s.scope()` measures every part and bar: peak, loudness in LUFS, energy by band. Read `summary` with the remarks under it and open `plots`. Export runs it for you if the song has changed since, and returns the table as `scope`. For a long song go piece by piece with `bar=`, `bars=` |
| Deliver | `s.export("take.mp3", tail_beats=4)`. `draft` lists what is `missing` with the call that supplies it. Run those calls and export again under the same name, or tell the listener what stays open |

- [The song](kit/SESSION.md#continue-a-song) · end the first script with `s.save()`. Start every later one with `s = Session.open()` and `print(s)`, then write only the change. It saves itself when the script succeeds. A failed script saves nothing.
- **The listener's choices.** When they like something or say not to touch it, call `s.keep(part, "sound", said="their words")` first (also `"notes"`, `"mix"` or nothing for all). It stays fixed until they ask: `s.release(part, "sound", said="their request")`. Your own favorites need no keep. Try alternatives on a branch.
- More: [Rack](kit/RACK.md) modes, loops, patches and layers, [Desk](kit/DESK.md) plug-ins, [Events](kit/API.md), [Versions](kit/SESSION.md#project-versions) for copies of a finished project.
