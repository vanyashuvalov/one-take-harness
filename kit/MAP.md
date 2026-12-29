## Tool guide · required reading

### Explore and hear

- [License policy](license_policy.py) · Run `.venv/bin/python kit/license_policy.py` for source rules and recorded decisions in this brief.
- [Reference Box](reference/tools.md) · `kit/refs.py open ID ...` checks recording matches and lesson chapters. Use `kit/refs.py review` for one document with all current verified passages. See the image instructions above. Search the web for other sources. Report direct coverage separately from a successful export.
- Use host web search. [Study](reference/tools.md#study-a-passage) · `.venv/bin/python kit/reference/study.py SOURCE --start SECONDS` accepts an eligible public page, `yt:VIDEO_ID`, a prepared packet or a project file. Managed C downloads verified recordings and lessons automatically. A listing or download alone proves no study. Inspect the recording map, stems, pitch estimates, timeline and images. Add `--tutorial` for video frames.
- [References](reference/tools.md) · `.venv/bin/python kit/reference/video.py URL` lists chapters. Select a passage for frames and audio. In the same folder, `analyze.py` maps pulse, grid, bands and stereo. `pitches.py` estimates notes or compares a reference and aligned draft.
- [Listening](EAR.md#audio-input) · `.venv/bin/python kit/hear.py FILE_OR_ID ... --start 0 --seconds 8` prints cards, then the plots to open with your image tool and the audio to attach if your host accepts it. "hear" below means this command. In Codex the [JS helpers](EAR.md#audio-input) deliver plots and native audio in one call.
- [Knowledge](KNOWLEDGE.md) · `.venv/bin/python kit/desk.py find "topic"` searches genres, form, technique, synthesis, effects, mix and [vocals](vocal/render.md). Voice scores and stem mixing are local. Singing requires a separate engine.

### Find and play

- Sound Box analyzes imports automatically. Cards include attack, decay, spectrum and stereo. `motion` and `texture~` estimate changes in tone and noise.
- [Session](SESSION.md) · `from session import Session, Pattern, voice, loop`. Start `s=Session(bpm, key=key)`, `box=s.box`. One clock, zero-based bars. Positions and lengths default to beats.
- [Sound Box](SOUND_BOX.md) · Search the web for scene-specific kits. `print(box.packs(*queries))` finds publisher pages. `p=box.pack(page_or_zip)`, `p.find(term)`, `p.pick(name)` import selected audio. For archives use `box.pack_links(page)`.
- [Plugins](PLUGINS.md) · Ask once, `s.allow(service, said="their words")`, then `box.add(file, service=..., prompt=...)`.
- `print(box.find(*queries, keys=pitches))` searches banks and hits. Omit keys for hits. `box.pick(token_or_list)` loads them. `root=` tunes a shot. `similar_to=`, `near`, `alternatives` find neighbors. `box.add` imports. `refresh`, `recent`, `info`, `original`, `history`, `events` show evidence. `instruments` searches banks, `instrument` maps roots. [Sample tools](SAMPLES.md) handle providers, previews, originals and fallback. `desk.py sounds` searches disk.
- [Rack](RACK.md) · `s.add(part, source)` accepts a hit path, array or pitched player. Trim leading silence with `align=True` on hits or `voice(path, root, align=True)` on pitched samples. Use [zones](sound/performance.md) for articulations. `coverage` checks roots. `swap`, `undo_swap`, `layer`, `remove` change the rack.
- [Surge XT](RACK.md#surge-xt--optional-local-bank) and Composer acoustics · Search role and tone with `box.find(*terms,keys=notes)`, inspect `hear(pick_id)`, play `box.pick(pick_id)`. Synth presets stay live.

### Write and arrange

One main call per task. Bars and beats count from 0. A listener may count from 1, so name the bars you changed. A wrong call answers with the likely right one: read it and correct the line.

| Task | Call |
|---|---|
| Notes | `s.bar(i).phrase(part, [(beat, pitch, length[, gain])])`. A pitch is `"A3"`, MIDI `57`, a degree `"5"` of the key, a list or `chord("Am7")` |
| Hits, accents | `s.bar(i).hits(part, [0, 2, (3.5, .6)])`, a row is (beat, gain) |
| Recorded loop, break, texture | `s.add("break", loop(path, bars=2))`, then rows are (beat, beat inside the loop, length): `s.bar(0).phrase("break", [(0, 0, 32)])` repeats it in the song tempo, `[(0, 4, .5), (.5, 1, .5)]` [chops it](RACK.md#loops-and-breaks) |
| Reusable phrase | `p = Pattern.notes(rows, beats=4)` or `Pattern("x...x...")`, then `s.bar(i).place(part, p, repeats=n)`. [Patterns](PATTERNS.md) vary, rewrite and roll |
| Several parts at once | `s.bar(i).scene({part: p, ...}, bars=n)` |
| Edit written notes | `with s.edit(part, bar=i, bars=n) as p:` change `p[j].beat/pitch/duration/gain/ms`, or `s.bar(i).remove(part, bars=n)` and write again |
| Repeat bars | `s.copy(bar, bars=n, to=bar, repeats=n, parts=None)` with their notes, sounds and automation |
| Add or delete bars | `s.insert(bar, bars=n)`, `s.cut(bar, bars=n)` |
| Tempo, feel, key | `s.bpm = 92`, `s.swing(.58, *parts)`, `s.transpose(semitones, *parts)` |
| Level, place | `s[part].set(gain_db=-3, pan=.2, mute=False)`, 0 dB is unchanged. `s.master.set(gain_db=-2)` trims the whole mix. A new song has a soft clipper last on the master: peaks above -6 dBFS bend and gain crunch, quieter sound is untouched. For a clean mix lower `gain_db`, or `s.master.set(clip=False)` |
| Effects | `s[part].fx("space", reverb(size=.4, mix=.2))` from `effects`. `s.master.fx` for the mix. Do not write your own, [these](RACK.md#ready-effects) are ready and saved with the song: `eq(low_cut=35, bells=[(300, -3)])`, `compress(threshold_db=-18, ratio=4)`, `limit(ceiling_db=-1)`, `saturate(2)`, `tape(.4)`, `reverb`, `delay(beats=.5, bpm=s.bpm, mix=.2)`, `chorus()`, `phaser()`, `crush(bits=8)`, `width(.5)`, `lowpass(hz)`, `highpass(hz)` |
| Movement | `s.bar(i).automate(part, control, [(beat, value), ...])`, control is `gain_db`, `pan`, `lowpass` or `highpass`. The last value holds. A lowpass can only darken, so open a sound from a bright one |
| Room for the kick | `s.duck("bass", "kick", depth_db=6)`, the first part dips |
| Change a sound | `s.swap(part, sound)`, with `bar=i, bars=n` only there. On Surge parts call `s.isolate(part, bar=i, bars=n)` before editing notes to keep [the other bars](RACK.md#change-only-some-bars) identical |
| End a hit sooner | `s.shorten("kick", 300)`, milliseconds from the attack with a soft fade. For notes write shorter lengths |
| Double a part | `s.layer(part, new_name, sound)` |

### Compare and finish

| Task | Call |
|---|---|
| Hear | `s.listen(bar=i, bars=n)` the mix, `s.listen(part)` a solo, `s.listen(part, sound=x)` a trial in context. Pass `["file"]` to hear |
| Choose a sound | `s.audition(part, within={"name": sound}, bar=i)` keeps the backing. `s.compare` also takes patterns and patches |
| Offer a choice | `a = s.branch("softer bass")`, change and `a.export("a.mp3")`. It is stored with the song. When the listener decides: `s.choose("softer bass")` |
| Show the listener | `.venv/bin/python kit/ui.py` prints a link to a [micro sequencer](SESSION.md#the-sequencer): hits and notes on the bar grid to add, move and remove, level, pan, mute, solo, tempo, replaceable sounds, undo. Give them the link |
| Take back | `s.undo()` the last change, `s.undo(part)` only that part's. An older sound: `s.swap(part, Session.open(revision=n)[part].source)` |
| Look | `print(s)` parts, bars, mix, variants, history. `s.score().check(mono=parts)` overlaps |
| Check | Before the export. `s.scope()` measures every part and bar: peak, loudness in LUFS, energy by band. Read `summary` with the remarks under it and open `plots`. Export runs it for you if the song has changed since, and returns the table as `scope`. For a long song go piece by piece with `bar=`, `bars=` |
| Deliver | `s.export("take.mp3", tail_beats=4)`. `draft` lists what is `missing` with the call that supplies it. Run those calls and export again under the same name, or tell the listener what stays open |

- [The song](SESSION.md#continue-a-song) · end the first script with `s.save()`. Start every later one with `s = Session.open()` and `print(s)`, then write only the change. It saves itself when the script succeeds. A failed script saves nothing.
- **The listener's choices.** When they like something or say not to touch it, call `s.keep(part, "sound", said="their words")` first (also `"notes"`, `"mix"` or nothing for all). It stays fixed until they ask: `s.release(part, "sound", said="their request")`. Your own favorites need no keep. Try alternatives on a branch.
- More: [Rack](RACK.md) modes, loops, patches and layers, [Desk](DESK.md) plug-ins, [Events](API.md), [Versions](SESSION.md#project-versions) for copies of a finished project.
