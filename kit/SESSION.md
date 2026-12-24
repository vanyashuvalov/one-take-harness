# Play, compare, keep

`.venv/bin/python` imports the tools from any folder. In a prepared room without `.venv`, use plain `python3`. Keep a short editable Python sketch. Run it with `.venv/bin/python sketch.py`. A quoted shell heredoc works for multi-line code. No installation, engine scaffolding or initial sound bank is required.

```python
from session import Session, voice, Pattern

s = Session(tempo, key=tonality)
# Pick a provisional recording from the results for the part you imagined.
s.add("lead", s.box.pick(draft_id))
s.add("hit", s.box.pick(drum_id), align=True)
s.scene({"lead": melody, "hit": rhythm}, bars=length)
print(s.listen("lead", bar=i)["file"])         # solo with source cards
print(s.listen(bar=i)["file"])                 # same passage in the mix
print(s.audition("lead", within=other_players, bar=i))
print(s.audition("hit", within=candidates, bar=i))
print(s.compare("lead", patterns=motifs))
```

Pass each file to [hear](EAR.md#audio-input). `s.listen("lead")` and `s.listen(solo="lead")` are equivalent. Use `solo=["lead", "hit"]` for a group. Adding `sound=` changes the meaning of the part name. `s.listen("hit", sound=candidate)` plays a [temporary replacement](SOUND_BOX.md#listen-and-revisit) with the backing.

[Editable patterns](PATTERNS.md) work with the same Session. Write a grid or use event rows for free timing. Capture direct playing with `s.pattern(part, bar=i, bars=n)`. Use `vary` or `rewrite` for independent answers and `s.bar(i).sequence(*blocks)` to arrange groups of patterns.

```python
p = Pattern.notes(note_rows, beats=span)
p[0].gain *= .8
s.place("lead", p, bar=i, repeats=count)
with s.edit("lead", bar=i, bars=span/s.beats_per_bar) as take:
    take[-1].ms += 9
```

Inputs come from the session. A percussion pattern uses `x` and rests `.`. A pitched pattern uses space-separated degrees, absolute notes, rests `.`, ties `-` and chords joined by `+`. Default step is a quarter of a beat. A strip's `clip(pattern, step=...)` sets another step. Patterns tile the scene. Use `s.song.loop` for audio loops. All Session bar indices start at zero.

For the quick path see [Sound Box](SOUND_BOX.md). Pick IDs from `print(s.box.find(*phrases, keys=played_pitches))` for instruments and `print(s.box.find(*hit_phrases))` for hits. A single file used for notes needs its checked `root` in `pick`. Map each alternative label to a player in `other_players`. Use a bank, `voice(note_path, root=root_midi)` for a single pitched recording, or your own callable. Audition a bar where the part interacts with other players.

For a full instrument comparison use `takes = s.compare(part, patches=alternatives, bar=i, bars=n)`. Each value is a function of a private strip. It may set a sampled player, change gain or add custom effects with `strip.set(source=player).fx(name, process)`. Use fresh state for each processor. The original session stays unchanged. Apply the chosen function to `s[part]` to keep it. All comparison modes provide Scope for each processed lane and return `stems` keyed by label. Listen to `takes["file"]` for the full mixes in order. `s.audition` matches the instrument against its backing by default. `s.compare` keeps performance dynamics unless passed `match=True`. Matching affects preview copies only.

## Continue a song

The whole song lives in `song.json`: tempo, key, parts, sounds, notes, effects, automation, master, kept choices and variants. Recordings stay in `.soundbox`. Build it once, then change it with short scripts.

```python
s = Session(124, key="A minor")   # first script
# add parts, write bars
s.save()
```

```python
s = Session.open()                # every later script
print(s)                          # parts, notes per bar, mix, kept choices, variants, recent changes, last take
s.copy(0, bars=8)                 # play the first eight bars again
s.bar(8).automate("pad", "lowpass", [(0, 8000), (16, 300)])
```

- An opened song saves itself when the script ends. A script that fails saves nothing, so fix it and run all of it again. A script that already succeeded would write its notes twice and stops with an error instead.
- Every save and export adds a revision. `s.undo()` goes back one change per call, `s.undo("bass")` only for that part. `Session.open(revision=n)` shows any revision and saves nothing until you change it or call `s.save()`, which makes it current.
- `s.swing` is a setting over straight notes, so it can be changed or removed at any time. `s.bpm` and `s.transpose` apply to everything written.
- Custom Python players and effects cannot be stored. Opening names them, and they must be set again. Prefer picks, banks, `voice`, Surge patches, `effects` and `chain` with Pedalboard's own processors.
- `Session(bpm)` rebuilds from a script. Its save or export replaces the current song, except for kept material. The replaced revision remains.

### Variants

```python
a = s.branch("softer bass")       # a fork beside the song
a["bass"].set(gain_db=-14)
a.export("softer-bass.mp3")
```

The song itself stays as it was. `print(s)` lists every variant with its changes. Once the listener decides, `s.choose("softer bass")` puts it into the song, in any later script. Choosing another variant swaps them, `s.choose(None)` returns to the original, and edits made to the song meanwhile stay. An unnamed `s.branch()` is a private trial and is never stored.

### What the listener keeps

`s.keep("snare", "sound", said="love that snare")` protects one choice, without a group it protects sound, notes and mix. `said` quotes the listener and later agents read it. `s.release("snare", "sound", said="try another snare")` needs their request in the same way. Changing kept material raises an error, and rerunning an old build script puts the kept choice back and says so. `s.copy`, `s.insert` and `s.cut` move kept notes along with their bars.

If another session saved in the meantime, its changes merge into yours before the next render or save. When both changed the same thing, the saved one stays and yours becomes a separate revision named in the message.

### The sequencer

`.venv/bin/python kit/ui.py` starts a small page for the song in this folder, prints its link and returns. Offer the link in chat, or open it in the host's own browser tool. Every part is a track with its samples or notes on the bar grid, counted from 0 as in your calls. A click adds or removes a hit or note, a drag moves it, in steps of the visible grid. Zoom in for finer ones. The listener can also change level, pan and tempo, mute, solo, try another sample or preset in place and undo. Echoes made with `delay` follow a new tempo there. The page follows every save. Its changes are saved as the listener's own, so `print(s)` shows them and they stay fixed until `release`. Variants are not shown: export them for comparison. Only words typed into the sound search go online. It runs only on this computer. A cloud agent's link does not open on the listener's machine: send the exported files there.

### Draft or complete

`s.status()` and every export report `draft` or `complete`. `missing` lists source cards that were never opened, bars that Scope has not checked since the last change, a file shorter than the song, clipping and effects that were not reloaded. Each entry has a `fix`. A draft is a valid file. Exporting again under a name keeps the earlier file in `.takes/earlier`. Takes of other variants and files from elsewhere are never moved. `complete` means the technical evidence is current. It says nothing about the music, which the listener judges.

## Free timing and generated parts

```python
b = s.bar(i)                         # zero-based bar, beats relative to it
b.note("lead", onset, degree, duration, gain, pan)
b.hit("hit", onset, gain, rate, pan)
b.phrase("lead", note_rows, octave=3)
b.hits("hit", [0, 2, (3.5, .6)])   # beats or (beat, gain) rows
report = s.scope("lead", "hit", bar=i, bars=1)
print(report["summary"], report["plots"])
```

Use any subset. The rack supplies the current instrument. Gains default to 1, pan to 0 and sample speed to 1. Fractional beats, pickups and held notes can cross bar lines. Pass a pitch or list for a chord. Strings such as `"3"` and `"#4"` follow the key. Use `"Eb4"` or numeric MIDI for absolute pitch. Override harmony locally with `s.bar(i, key=local_key)`. Phrase rows are (beat, pitch, duration[, gain]). Use [Desk](DESK.md) for full pitch and timing conventions.

To change the sound or notes in some bars only, automate a control or duck one part under another, see [Rack](RACK.md#change-only-some-bars).

## Compare and deliver

Both `s.export` and `deliver` credit One Take Harness in MP3 (ID3 encoded by) and WAV (RIFF software) metadata. Artist and title stay available for the musician.

- `candidates` and `motifs` are dictionaries of label to source or pattern. A source is a path or array for a hit and a playable callback for a pitched lane. `bar=0, bars=1` selects the comparison window by default. A local key can be supplied for new patterns. Source changes include incoming tails, pattern changes replace direct onsets and whole placements starting in that range. Use short windows and small shortlists. Other lanes render once. Use deterministic voices and effects that reset between renders.
- Each call returns the listening file and labelled start times in seconds. Open that file with [hear](EAR.md#audio-input) to get Scope images, complete cards, the sampled originals and the phrase. Custom players with no sample ID and patch or pattern comparisons show the rendered lanes. `match=True` matches only comparison copies. The original session stays unchanged. The tool does not rank the music.
- Use [Sound Box](SOUND_BOX.md) to find and hear different sources. After listening, set the chosen path or player in the sketch. Check `s.arrangement()` and [layer an existing phrase](RACK.md) where useful. Keep a motif with `s.scene({"lead": motifs[label]}, bar=0, bars=1, replace=True)`. A different range needs the corresponding bar arguments. [Variants](#variants) hold larger experiments. Shared audio and plug-ins should be treated as immutable.
- `s.view()` lists instruments. `s.song.view(0)` shows event starts. `s.score().check(mono=["bass"])` reports gate overlaps. [Rack](RACK.md) controls voice modes, inserts and the master bus. `s.preview(bar=0, bars=2)` makes a fresh listening file including the inserts.
- `print(s.export("take.mp3", tail_beats=tail, mono=["bass"]))` renders the whole song, or its first `bars=n`, checks the decoded file and reports level, ending and timing warnings. WAV is float, MP3 is 320 kbps. No gain changes or automatic fixes. Use a new filename each time. `deliver(path, stereo_audio)` also accepts your own finished 44.1 kHz stereo mix.

## Project versions

`song.json` already keeps every revision of the arrangement. Use Versions for a self-contained copy with audio and scripts. From the project root, save once the files are closed. Include `song.json`, `.soundbox`, the working score if any, local modules, needed samples, patches and credits. Give project-relative names. List only the inputs needed to edit the take. Include the local `.soundbox` folder if your script uses Box IDs or pick tokens. This may include extra private media. Keep history local.

```python
from versions import Versions
v = Versions()
a = v.save(label, take=export_path, files=inputs)
print(v.log(), v.info(a))
old_take = v.restore(a, "revision")
# Work inside revision. Point the script at a new output name.
b = v.save(new_label, source="revision", parent=a, take=new_output, files=updated_inputs)
print(v.diff(a, b))
```

Each save captures a full file selection. Include unchanged dependencies again. Identical bytes occupy one object in `.takes/versions`. Restoring requires a fresh project subfolder. It returns the path of the original audio and never runs code. Use a new destination for each export. Check the restored script for absolute paths and external dependencies. The saved take is exact. Rebuilding custom code, external plug-ins or random sources can sound different. Freeze irreplaceable parts as audio.
