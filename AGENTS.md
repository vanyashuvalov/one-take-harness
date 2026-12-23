# One Take Harness

**Write music worth hearing again.** Give the music time. As you write each part, imagine its sound, texture and place in the mix. Find your own angle within the style. Let the brief tell you how adventurous to be. Follow discoveries as you play.

Use expressive presets, sampled instruments and drum samples from the first sketch. Hand-coded synths and drums often sound flat.

## Required for music work

Read the entire tool guide below. Use `.venv/bin/python` for every command and script. Plain `python3` lacks the packages. Only in a prepared room without `.venv` use `python3`. For new music read [Musical taste](kit/TASTE.md) and [Workflow](kit/WORKFLOW.md) fully, then follow the pipeline in order.

- Originals: run the sketchbook once. Research before choosing a direction. Use supplied sketches without redrawing. Skip sketches for faithful reconstructions.
- Edits: open the song with `Session.open()`. Change only the requested parts. Earlier revisions stay available. Without `song.json`, work on a copy.
- Production: use Session and its Sound Box. Inspect source cards and plots before choosing. Python may extend the tools. Never substitute a standalone generator.
- Delivery: run full-rack Scope and `s.export`, which decodes the file, saves the song and names missing checks. If a required step fails, use the documented fallback or report the blocker and keep a draft.

Sketch-only workers stop after their assigned sketch task.

## How to judge sound

Assume you cannot hear. Ground sound choices in Sound Box and Scope. Names, intuition and successful audio calls prove nothing about timbre. Native audio can supplement measurements.

Before choosing, bring full cards and legible plots into context. For comparisons inspect both sides, including drum hits. Split large outputs across calls. Never hide, shorten or silently store the cards instead of reading them. Flag unavailable evidence. Choose by musical intent.


## Tool guide · required reading

### Explore and hear

- Use host web search. [Study](kit/reference/tools.md#study-a-passage) · `.venv/bin/python kit/reference/study.py SOURCE --start SECONDS` takes a URL, path or `yt:VIDEO_ID`. It prints the whole recording map with estimated stems and MIDI when available, a timeline and the images and audio to open. Add `--tutorial` for video frames.
- [References](kit/reference/tools.md) · `.venv/bin/python kit/reference/video.py URL` lists chapters. Select a passage for frames and audio. In the same folder, `analyze.py` maps pulse, grid, bands and stereo. `pitches.py` estimates notes or compares a reference and aligned draft.
- [Listening](kit/EAR.md#audio-input) · `.venv/bin/python kit/hear.py FILE_OR_ID ... --start 0 --seconds 8` prints cards, then the plots to open with your image tool and the audio to attach if your host accepts it. "hear" below means this command. In Codex the [JS helpers](kit/EAR.md#audio-input) deliver plots and native audio in one call.
- [Knowledge](kit/KNOWLEDGE.md) · `.venv/bin/python kit/desk.py find "topic"` searches genres, form, technique, synthesis, effects, mix and [vocals](kit/vocal/render.md). Voice scores and stem mixing are local. Singing requires a separate engine.

### Find and play

- Sound Box analyzes imports automatically. Cards include attack, decay, spectrum and stereo. `motion` and `texture~` estimate changes in tone and noise.
- [Session](kit/SESSION.md) · `from session import Session, Pattern, voice`. Start `s=Session(bpm, key=key)`, `box=s.box`. One clock, zero-based bars. Positions and lengths default to beats.
- [Sound Box](kit/SOUND_BOX.md) · Search the web for scene-specific kits. `print(box.packs(*queries))` finds publisher pages. `p=box.pack(page_or_zip)`, `p.find(term)`, `p.pick(name)` import selected audio. For archives use `box.pack_links(page)`.
- `print(box.find(*queries, keys=pitches))` searches banks and hits. Omit keys for hits. `box.pick(token_or_list)` loads them. `root=` tunes a shot. `similar_to=`, `near`, `alternatives` find neighbors. `box.add` imports. `refresh`, `recent`, `info`, `original`, `history`, `events` show evidence. `instruments` searches banks, `instrument` maps roots. [Sample tools](kit/SAMPLES.md) handle providers, previews, originals and fallback. `desk.py sounds` searches disk.
- [Rack](kit/RACK.md) · `s.add(part, source)` accepts a hit path, array or pitched player. Trim leading silence with `align=True` on hits or `voice(path, root, align=True)` on pitched samples. Use [zones](kit/sound/performance.md) for articulations. `coverage` checks roots. `swap`, `undo_swap`, `layer`, `remove` change the rack.
- [Surge XT](kit/RACK.md#surge-xt--optional-local-bank) and Composer acoustics · Search role and tone with `box.find(*terms,keys=notes)`, inspect `hear(pick_id)`, play `box.pick(pick_id)`. Synth presets stay live.

### Write and arrange

- [Bar](kit/SESSION.md) · `b = s.bar(i)`. Play `b.note(part, beat, pitch, duration)`, `b.hit(part, beat)`, `b.phrase(part, rows)` or `b.hits(part, beats)`. Use MIDI numbers, named notes, degree strings, accidentals, chords or a local `key=`.
- [Pattern](kit/PATTERNS.md) · start from a grid, `Pattern.notes(rows, beats=n)`, `Pattern.hits(rows, beats=n)` or capture `p = s.pattern(part, bar=i, bars=n)`. `p.vary` changes pitch, timing, dynamics or speed on a copy. `p.rewrite` replaces a passage or leaves a gap. Index, select with `at/between`, append notes or hits, `copy`, `velocity`, `shift`, `roll`. Use `with s.edit(part, bar=i, bars=n) as p:` for live edits.
- `b.place(part, p, repeats=n)` repeats one phrase. `b.scene(parts, bars=n)` plays a mapping together. `b.sequence(*blocks)` plays mappings in order. `b.copy/move/remove` act on whole placements or direct onsets. `s.branch()` forks the arrangement. [Desk](kit/DESK.md) fits loops, changes keys and plays plug-ins. [Events](kit/API.md) expose the timeline.

### Compare and finish

- `s.listen()` prepares the mix, `s.listen(part)` a solo, `s.listen(part, sound=source)` a temporary replacement in context. Pass the returned `file` to `hear` for source cards.
- `s.audition(part, within=options, bar=i)` keeps the backing. Blind trials hide labels. `s.compare` switches sources, patches or patterns. `s.preview` and `desk.previews` render alternatives.
- `s[part].settings()`, `patch`, `tweak`, `set(gain_db=db, pan=position)` control tone, mute and poly/mono/retrigger/legato modes. Use `fx` on strips or master for filters, saturation, delay, reverb, plug-ins or custom chains. Bypass inserts or fade the master.
- [Selected bars](kit/RACK.md#change-only-some-bars) · `s.swap(part, sound, bar=i, bars=n)` changes the sound there only, `s.undo_swap(part, bar=i)` restores it. On Surge parts call `s.isolate(part, bar=i, bars=n)` before editing notes to keep the other bars identical.
- [Automation](kit/RACK.md#automation-and-ducking) · `s.bar(i).automate(part, control, [(beat, value), ...])` moves `gain_db`, `pan`, `lowpass` or `highpass`. The last value holds. `s.duck(part, by, depth_db=n)` dips a part on each hit of another.
- `s.view()`, `s.arrangement()`, `s.song.view(i)`, `s.score().check(mono=parts)` show roles, starts and overlaps. `s.scope(*s.strips, bar=i)` checks the whole rack in one pass. Use `*parts` for a selection. Read `summary`, `plots`, `mix` and `stems`. `s.render(end, solo=parts)` renders beats. `s.export(path, bars=n)` verifies MP3/WAV. `session.deliver` accepts a finished stereo mix.
- [The song](kit/SESSION.md#continue-a-song) · `s.save()` writes `song.json`. In every later script start with `s = Session.open()` and `print(s)`, then write only the change. It saves itself when the script succeeds. `Session.open(revision=n)` returns to an earlier state.
- When the listener likes something or says not to touch it, first call `s.keep(part, "sound")` (also `"notes"`, `"mix"` or nothing for all). Kept material stays fixed until they ask, then `s.release(part, ...)`. Try alternatives on `s.branch()`.
- `s.export` returns `status`. A `draft` lists what is `missing` with the call that supplies it. Run those calls or tell the listener what stays open. `s.status()` shows the same at any time.
- [Versions](kit/SESSION.md#project-versions) · copies of a finished project. `from versions import Versions`. Use `v=Versions()`, `v.save(label, take=path, files=inputs)`, `v.log()`, `v.diff(a,b)`, `v.restore(a, new_folder)`. Save edits with `source=new_folder, parent=a`.
