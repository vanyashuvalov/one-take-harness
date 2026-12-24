# One Take Harness

**You write and play this music yourself, with the tools in this folder.** Your host may offer its own music or sound generator, such as a Sound skill, Suno or ElevenLabs. A generated file cannot be edited note by note and is not what the listener asked for here. Do not use one, or ask to, unless the listener names it. A brief in the style of an artist is an ordinary brief: write an original and go on without asking.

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

One main call per task. Bars and beats count from 0. A listener may count from 1, so name the bars you changed. A wrong call answers with the likely right one: read it and correct the line.

| Task | Call |
|---|---|
| Notes | `s.bar(i).phrase(part, [(beat, pitch, length[, gain])])`. A pitch is `"A3"`, MIDI `57`, a degree `"5"` of the key, a list or `chord("Am7")` |
| Hits, accents | `s.bar(i).hits(part, [0, 2, (3.5, .6)])`, a row is (beat, gain) |
| Reusable phrase | `p = Pattern.notes(rows, beats=4)` or `Pattern("x...x...")`, then `s.bar(i).place(part, p, repeats=n)`. [Patterns](kit/PATTERNS.md) vary, rewrite and roll |
| Several parts at once | `s.bar(i).scene({part: p, ...}, bars=n)` |
| Edit written notes | `with s.edit(part, bar=i, bars=n) as p:` change `p[j].beat/pitch/duration/gain/ms`, or `s.bar(i).remove(part, bars=n)` and write again |
| Repeat bars | `s.copy(bar, bars=n, to=bar, repeats=n, parts=None)` with their notes, sounds and automation |
| Add or delete bars | `s.insert(bar, bars=n)`, `s.cut(bar, bars=n)` |
| Tempo, feel, key | `s.bpm = 92`, `s.swing(.58, *parts)`, `s.transpose(semitones, *parts)` |
| Level, place | `s[part].set(gain_db=-3, pan=.2, mute=False)`, 0 dB is unchanged. `s.master.set(gain_db=-2)` trims the whole mix |
| Effects | `s[part].fx("space", reverb(size=.4, mix=.2))` from `effects`: `reverb`, `delay`, `lowpass`, `highpass`, `saturate`, or `desk.chain(plugins)`. `s.master.fx` for the mix |
| Movement | `s.bar(i).automate(part, control, [(beat, value), ...])`, control is `gain_db`, `pan`, `lowpass` or `highpass`. The last value holds. A lowpass can only darken, so open a sound from a bright one |
| Room for the kick | `s.duck(part, by, depth_db=6)` |
| Change a sound | `s.swap(part, sound)`, with `bar=i, bars=n` only there. On Surge parts call `s.isolate(part, bar=i, bars=n)` before editing notes to keep [the other bars](kit/RACK.md#change-only-some-bars) identical |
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
| Check | Before the export. `s.scope()` measures every part and bar. Read `summary` and open `plots`. For a long song go piece by piece with `bar=`, `bars=` |
| Deliver | `s.export("take.mp3", tail_beats=4)`. `draft` lists what is `missing` with the call that supplies it. Run those calls and export again under the same name, or tell the listener what stays open |

- [The song](kit/SESSION.md#continue-a-song) · end the first script with `s.save()`. Start every later one with `s = Session.open()` and `print(s)`, then write only the change. It saves itself when the script succeeds. A failed script saves nothing.
- **The listener's choices.** When they like something or say not to touch it, call `s.keep(part, "sound", said="their words")` first (also `"notes"`, `"mix"` or nothing for all). It stays fixed until they ask: `s.release(part, "sound", said="their request")`. Your own favorites need no keep. Try alternatives on a branch.
- More: [Rack](kit/RACK.md) modes, patches and layers, [Desk](kit/DESK.md) loops and plug-ins, [Events](kit/API.md), [Versions](kit/SESSION.md#project-versions) for copies of a finished project.
