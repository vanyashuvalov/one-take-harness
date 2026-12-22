# One Take Harness

**Write music worth hearing again.** Give the music time. As you write each part, imagine its sound, texture and place in the mix. Find your own angle within the style. Let the brief tell you how adventurous to be. Follow discoveries as you play.

Use expressive presets, sampled instruments and drum samples from the first sketch. Hand-coded synths and drums often sound flat.

Read the entire tool guide below before working. For a new piece read [Musical taste](kit/TASTE.md) and [Production pipeline](kit/WORKFLOW.md) in full, then follow the pipeline in order. For edits preserve the original take and its sources first, work on a copy and keep everything outside the request intact.

For every new original, start with the [sketchbook](kit/WORKFLOW.md#1-open-the-brief) automatically. Use a fresh sketch agent when available. A sketch agent works alone and stops after returning the pair. If the host already supplied the sketchbook pair, go straight to research. Skip this step for edits and faithful reconstructions.

The user's brief comes first. Choose form, instruments and processing freely. Use Python and linked manuals as needed.

## How to judge sound

Assume you cannot hear. Ground sound choices in Sound Box and Scope. Names, intuition and successful audio calls prove nothing about timbre. Native audio can supplement measurements.

Before choosing, bring full cards and legible plots into context. For comparisons inspect both sides, including drum hits. Split large outputs across calls. Never hide, shorten or silently store the cards instead of reading them. Flag unavailable evidence. Choose by musical intent.


## Tool guide · required reading

### Explore and hear

- Web search · In code mode use `text(await tools.web__run(request))` directly. For a shorter excerpt from result `r`, use `text((typeof r==="string"?r:JSON.stringify(r)).slice(0,n))`. Never assume a `.content` array.
- [Study](kit/reference/tools.md#study-a-passage) · Load in a separate cell `store("study",(await tools.exec_command({cmd:"cat kit/reference/study.js"})).output)`. Call `await eval(load("study"))(source, startSeconds)` with a URL, local path or `yt:VIDEO_ID`. Inspect the whole recording map, estimated stems and MIDI when available. Audio covers up to one minute per call. Add `true` for tutorial audio and frames.
- [References](kit/reference/tools.md) · `python3 kit/reference/video.py URL` lists chapters. Select a passage for frames and audio. In the same folder, `analyze.py` maps pulse, grid, bands and stereo. `pitches.py` estimates notes or compares a reference and aligned draft.
- [Listening](kit/EAR.md#audio-input) · in Codex load `store("hear", (await tools.exec_command({cmd:"cat kit/hear.js"})).output)`. Call `await eval(load("hear"))(pathOrID, startSeconds, seconds)` for cards, waveforms, spectra and native `audio()`. Pass a list or comparison file to hear sources together. Direct files default to eight seconds. Check actual attachments.
- [Knowledge](kit/KNOWLEDGE.md) · `python3 kit/desk.py find "topic"` searches genres, form, technique, synthesis, effects, mix and [vocals](kit/vocal/render.md). Voice scores and stem mixing are local. Singing requires a separate engine.

### Find and play

- Sound Box analyzes imports automatically. Cards show spectral balance, attack, decay, resonances and stereo. For short sounds, `motion` and `texture~` estimate changes in tone and noise. Use these cues when native audio is unavailable.
- [Session](kit/SESSION.md) · `from session import Session, Pattern, voice`. Run `python3 sketch.py` in the prepared room. Start `s=Session(bpm, key=key)`, `box=s.box`. One clock, zero-based bars. Positions and lengths default to beats.
- [Sound Box](kit/SOUND_BOX.md) · Search the web for scene-specific kits. `print(box.packs(*queries))` finds publisher pages. `p=box.pack(page_or_zip)`, `p.find(term)`, `p.pick(name)` import selected audio. For multiple archives inspect `box.pack_links(page)`.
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
- `s.view()`, `s.arrangement()`, `s.song.view(i)`, `s.score().check(mono=parts)` show roles, starts and overlaps. `s.scope(*s.strips, bar=i)` checks the whole rack in one pass. Use `*parts` for a selection. Read `summary`, `plots`, `mix` and `stems`. `s.render(end, solo=parts)` renders beats. `s.export(path, bars=n)` verifies MP3/WAV. `session.deliver` accepts a finished stereo mix.
- [Versions](kit/SESSION.md#project-versions) · `from versions import Versions`. Use `v=Versions()`, `v.save(label, take=path, files=inputs)`, `v.log()`, `v.diff(a,b)`, `v.restore(a, new_folder)`. Save edits with `source=new_folder, parent=a`.
