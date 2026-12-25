# Desk

One musical clock. Positions and lengths use quarter-note beats from zero. Audio arrays are stereo float at 44.1 kHz. `desk.Song` adds no master processing or fixed palette. With `kit` on PYTHONPATH, the main entry point is `desk.Song`. Its underlying [events](API.md) remain editable.

[Instrument list and effects](RACK.md) · [Scope](EAR.md)

**Use [Session](SESSION.md) for a song.** It wraps this layer, saves the work and adds undo, variants and checks. `s.song` is the `Song` described here. Call it directly only for something Session lacks. Without Session, `Rack(song)` from `rack` plays its strips through `rack.render(end=...)`, since `song.render` skips the strips' effects and levels.

## Patterns and scenes

```python
from desk import Song, Clip, voice, mix

song = Song(120, key="D minor")
rim = Clip("rim", hit_path, "x... ..x.")
line = Clip("lead", voice(note_path, root=60), "1 - #7 . 3+5 . Eb4 .", step=.5)
song.scene(rim, line, bars=2)
song.scene(rim.change(pattern="..x. x..."), line, at=song.bar(2), key="E major")
print(song.view(2))
audio = mix(song, 0, song.bar(3))
```

This is a syntax example. Paths are session inputs. A clip with a sample uses `x` for hits and ignores spaces. A clip with a synth callback uses space-separated pitches, `+` for chords and `-` to extend a note. A dot rests for one step. Default step is .25 beats. Each clip repeats for the specified scene length. Non-fitting cycles fail before insertion. `change` returns a variant. A placed scene is a snapshot. New scenes default to beat 0, so specify `at` to append. Use `gain`, `pan`, `octave` and `shift` in beats as needed. Durations and release tails may cross boundaries.

## Pitch and time

| Input | Meaning |
|---|---|
| `"1"`, `"3"`, `"#7"`, `"b2"` | One-based degrees relative to the current scale. In D minor these are D, F, C-sharp and E-flat. Accidentals shift the degree by one semitone |
| `"0"`, `"8"` | One scale step below the tonic, one octave above. Default tonic octave 4 |
| `"Eb4"`, `"F#3"`, numeric `63` | Absolute pitches with no scale correction. A number in a phrase is MIDI, a numeric string is a degree. Use uppercase B for the note B3 since b3 means flattened third |
| `song.modulate("Bb dorian")` | Change the default for future insertions only. A scene or phrase can override `key` locally. Major, natural minor (`minor`), harmonic minor, ascending melodic minor, dorian, phrygian, lydian, mixolydian and locrian are built in |
| `song.bar(index, beat=0)` | Zero-based bar to beat conversion. `beats_per_bar=3.5` represents 7/8. Use `song.frames(beats)` at audio boundaries |

## Free playing and comparison

```python
from desk import take, previews

song.hits("drums", hit_path, positions, align=True)
song.phrase("bass", bass_voice, [(0, "1", .5), (.76, "b2", .25), (1, 38, .5)], octave=2)
song.loop("break", loop_path, source_bpm=165, repeats=2)
print(song.check(mono=["bass", "break"]))
other = take(song, "bass", other_voice)
files = previews("takes-01", {"first": mix(song, 0, end), "second": mix(other, 0, end)})
```

A phrase row is (beat, pitch or list of pitches, duration[, gain]). `at` offsets a phrase or hits. `transpose` adds semitones. `song.copy(start, end, to, part)` copies events at their resolved pitches. `song.view(bar)` shows onsets and signed timing offsets. `song.inspect(start,end)` includes exact beat lengths.

- `loop` fits a trimmed source to `beats` or infers whole beats from `source_bpm`. Conflicting evidence raises an error. Pitch preservation uses Pedalboard. `preserve_pitch=False` changes speed and pitch together. Repeats start at the loop length. No inferred downbeat or internal warp markers.
- `onset_ms(source)` estimates the first crossing 30 dB below peak. `align=True` skips the lead-in of hits. Soft attacks can be intentional. Recheck offsets after a source swap.
- `check(mono=["bass"], grid=.25)` reports lane, beat, issue and milliseconds. Grid is optional. Only requested lanes get overlap checks. Synth gates exclude releases. `fork(song).trim_mono("bass")` shortens overlapping gates on a copy. Keep intentional legato or human timing as written.

| Operation | Behavior |
|---|---|
| `.venv/bin/python kit/desk.py sounds FOLDER [terms...] --limit 20` | Local paths, approximate lengths in seconds and channel counts. [Sound sources](sound/source.md) · [Scope](EAR.md) |
| `voice(path, root)` · `instrument(prefix, folder)` | Pitched one-shot with MIDI root or nearest sample named prefix_MIDI.wav. [Multisamples and articulation](sound/performance.md) |
| `fork(song)` · `take(song, part, source, span=(start,end))` | Independent event lists with shared audio and callbacks. Replacement selects onsets only. A pitched part takes a callable, hits take a file or array. Distinct paths avoid stale sample cache entries. The original song remains available |
| `mix(song, start, end, solo=["keys"], mute=[], fx={})` | Isolated or combined parts. Effects run from beat zero for continuity. Longer end times allow tails. No implicit gain changes |
| `previews(new_folder, renders, match=False)` | Label to path mapping for float WAVs. Optional loudness matching affects preview copies only. [Native audio input](EAR.md) |
| `.venv/bin/python kit/desk.py find "topic"` | [Notes on demand](KNOWLEDGE.md) |

## Optional plug-ins

```python
from desk import chain, play
from pedalboard import Gain, load_plugin

processed = mix(song, 0, end, fx={"keys": chain(Gain(gain_db=trim))})
synth = load_plugin(trusted_instrument_path)
audio = play(synth, midi_notes, tempo, end)
song.sample("instrument", 0, audio)
```

`chain` accepts Pedalboard effects or compatible installed plug-ins. `play` takes (beat, integer MIDI pitch or name, duration, velocity 1–127) rows and returns one audio stem. Parameters and presets belong to the plug-in. Hosts require pedalboard, MIDI playback also requires mido. Third-party plug-ins execute native code and need a trusted installation compatible with the host and session permissions. No plug-ins are installed by the harness.
