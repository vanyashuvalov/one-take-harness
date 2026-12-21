## Tool guide · required reading

### Explore and hear

- [References](reference/tools.md) · `python3 kit/reference/video.py URL` lists chapters. Select a passage for frames and audio. In the same folder, `analyze.py` maps pulse, grid, bands and stereo. `pitches.py` estimates notes or compares a reference and aligned draft.
- [Listening](EAR.md#audio-input) · in Codex load `store("hear", (await tools.exec_command({cmd:"cat kit/hear.js"})).output)`. Call `await eval(load("hear"))(pathOrID, startSeconds, seconds)` for cards, waveforms, spectra and native `audio()`. Pass a list or comparison file to hear sources together. Direct files default to eight seconds. Check actual attachments.
- [Knowledge](KNOWLEDGE.md) · `python3 kit/desk.py find "topic"` searches genres, form, technique, synthesis, effects, mix and [vocals](vocal/render.md). Voice scores and stem mixing are local. Singing requires a separate engine.

### Find and play

- `from soundbox import SoundBox` · `box = SoundBox()` lets you explore sounds before choosing a tempo. Imports are analyzed automatically. Cards show spectral balance, attack, decay, resonances and stereo. On short sounds, `motion` and `texture~` suggest how tonal and noise-like components change over time. Compare these cues when native audio is unavailable.
- [Session](SESSION.md) · `from session import Session, Pattern, voice`. Run `python3 sketch.py`. Share the box with `s = Session(bpm, box=box)` or start with `s = Session(bpm)` and use `s.box`. Optional `key=`. Bars start at zero. Times use beats unless marked.
- [Sound Box](SOUND_BOX.md) · Search the web for scene-specific kits. `print(box.packs(*queries))` finds publisher pages. `p=box.pack(page_or_zip)`, `p.find(term)`, `p.pick(name)` import selected audio. For multiple archives inspect `box.pack_links(page)`.
- `print(box.find(*queries, keys=pitches))` searches banks and hits. Omit keys for hits. `box.pick(token_or_list)` loads them. `root=` tunes a shot. `similar_to=`, `near`, `alternatives` find neighbors. `box.add` imports. `refresh`, `recent`, `info`, `original`, `history`, `events` show evidence. `instruments` searches banks, `instrument` maps roots. [Sample tools](SAMPLES.md) handle providers, previews, originals and fallback. `desk.py sounds` searches disk.
- [Rack](RACK.md) · `s.add(part, source)` accepts a hit path, array or pitched player. Use `align=True` for hit alignment, `voice(path, root)` for tuned samples, [zones](sound/performance.md) for articulations. `coverage` checks roots. `swap`, `undo_swap`, `layer`, `remove` change the rack.

### Write and arrange

- [Bar](SESSION.md) · `b = s.bar(i)`. Play `b.note(part, beat, pitch, duration)`, `b.hit(part, beat)`, `b.phrase(part, rows)` or `b.hits(part, beats)`. Use MIDI numbers, named notes, degree strings, accidentals, chords or a local `key=`.
- [Pattern](PATTERNS.md) · start from a grid, `Pattern.notes(rows, beats=n)`, `Pattern.hits(rows, beats=n)` or capture `p = s.pattern(part, bar=i, bars=n)`. `p.vary` changes pitch, timing, dynamics or speed on a copy. `p.rewrite` replaces a passage or leaves a gap. Index, select with `at/between`, append notes or hits, `copy`, `velocity`, `shift`, `roll`. Use `with s.edit(part, bar=i, bars=n) as p:` for live edits.
- `b.place(part, p, repeats=n)` repeats one phrase. `b.scene(parts, bars=n)` plays a mapping together. `b.sequence(*blocks)` plays mappings in order. `b.copy/move/remove` act on whole placements or direct onsets. `s.branch()` forks the arrangement. [Desk](DESK.md) fits loops, changes keys and plays plug-ins. [Events](API.md) expose the timeline.

### Compare and finish

- `s.audition(part, within=options, bar=i)` keeps the backing. Blind trials hide labels. `s.compare` switches sources, patches or patterns. Hear the returned file. `s.listen` includes source cards. `s.preview` and `desk.previews` render alternatives.
- `s[part].settings()`, `patch`, `tweak`, `set(gain_db=db, pan=position)` control tone, mute and poly/mono/retrigger/legato modes. Use `fx` on strips or master for filters, saturation, delay, reverb, plug-ins or custom chains. Bypass inserts or fade the master.
- `s.view()`, `s.arrangement()`, `s.song.view(i)`, `s.score().check(mono=parts)` show roles, starts and overlaps. `s.scope(*s.strips, bar=i)` checks the whole rack in one pass. Use `*parts` for a selection. Read `summary`, `plots`, `mix` and `stems`. `s.render(end, solo=parts)` renders beats. `s.export(path, bars=n)` verifies MP3/WAV. `session.deliver` accepts a finished stereo mix.
