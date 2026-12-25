# Session · write, compare, keep

Run scripts with `.venv/bin/python sketch.py`. A quoted shell heredoc works too. In a prepared room without `.venv` use plain `python3`. All bars and beats count from 0.

```python
from session import Session, Pattern, voice, chord

s = Session(124, key="A minor")
s.add("lead", s.box.pick(preset_id))               # see Sound Box for finding IDs
s.add("kick", s.box.pick(hit_id), align=True)
b = s.bar(0)
b.phrase("lead", [(0, "A3", 1), (1, 57, .5), (2, "5", 1, .8), (3, chord("Am7"), 1)])
b.hits("kick", [0, 2, (3.5, .6)])
s.copy(0, bars=1, to=1, repeats=3)
print(s.listen(bar=0, bars=2)["file"])
s.save()
```

- A phrase row is (beat, pitch, length[, gain]), a hit is a beat or (beat, gain). `"5"` and `"#4"` are degrees of the key, `"Eb4"` and `57` are absolute. Beats can be fractional and notes can cross bar lines.
- `s.bar(i, key=other)` changes the key locally. `b.note` and `b.hit` write one event with `pan`, and `rate` for hits.
- Reusable phrases, grids such as `"x...x..."`, variations and rolls: [Patterns](PATTERNS.md). Pitch and timing conventions: [Desk](DESK.md). Recorded loops and breaks: [Rack](RACK.md#loops-and-breaks).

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
- Custom Python players and effects cannot be stored. `fx` says so at once, opening names them, and they must be set again. Prefer picks, banks, `voice`, Surge patches, `effects` and `chain` with Pedalboard's own processors.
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

`s.status()` and every export report `draft` or `complete`. `missing` lists sounds whose card was never shown, bars that Scope has not checked since the last change, a file shorter than the song, clipping and effects that were not reloaded. Each entry has a `fix`. A draft is a valid file. Export again under the same name: the earlier file moves to `.takes/earlier`. A name taken by another variant or by a file from elsewhere is refused. `complete` means the technical evidence is current. It says nothing about the music, which the listener judges.

## Compare

```python
trial = s.audition("lead", within=other_players, bar=i)      # sounds, levels matched
trial = s.compare("lead", patterns=motifs, bar=i, bars=2)    # phrases
trial = s.compare("lead", patches=setups, bar=i)             # sound, level and effects together
print(trial["file"])
```

Each option plays against the same backing, one after another. Labels are your dictionary keys. A patch is a function that changes a private copy of the part, such as `lambda p: p.set(source=player).fx("room", reverb(size=.4, mix=.2))`. The song stays unchanged. `s.compare` needs at least two options and leaves the current version out, so add it if you want to hear it. Levels stay as played unless `match=True`. Open the file with [hear](EAR.md#audio-input). Larger experiments are [variants](#variants).

## Check and deliver

```python
report = s.scope()                                           # every part and bar
print(report["summary"], report["plots"])
print(s.export("take.mp3", tail_beats=4, mono=["bass"]))
```

Export renders the song, checks the decoded file and reports level, `lufs`, ending and overlaps. MP3 is 320 kbps, WAV is float. `mono=` names parts whose notes must not overlap. Nothing is changed for you. Files credit One Take Harness as the software, artist and title stay free. `deliver(path, stereo_audio)` accepts your own finished 44.1 kHz mix.

## Project versions

`song.json` already keeps every revision of the arrangement. Use Versions for a self-contained copy with audio and scripts. Include `song.json`, `.soundbox` and any scripts, samples and credits needed to edit the take, with project-relative names. `.soundbox` may hold extra private media, so keep versions local.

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

Each save is a full selection, so name unchanged files again. Identical files are stored once. Restoring needs a new subfolder, returns the path of the original audio and never runs code. The saved take is exact, but custom code, plug-ins and random sources can sound different when rebuilt. Freeze irreplaceable parts as audio.
