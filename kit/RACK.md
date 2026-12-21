# Instruments and inserts

`Rack(song)` is a live instrument list for a Desk timeline. One name identifies one playable source across its scenes. A source can be a finished file, a mono or stereo array at 44.1 kHz built from any number of layers, or a pitched player callback. Use separate strips when layers need independent timing or automation. Keep multisource or fitted loop lanes on the underlying score if their individual events use different sources. Those lanes appear as "score only" and play through unchanged.

```python
from desk import Song, voice, chain
from rack import Rack
from pedalboard import Delay

song = Song(tempo, key=tonality)
rack = Rack(song)
drum = rack.add("rim", hit_path, align=True)
keys = rack.add("keys", voice(note_path, root=60))
song.scene(drum.clip(rhythm), keys.clip(phrase), bars=length)
print(rack.view(bar=0, bars=length))
print(rack["keys"].settings())
keys.patch(voice, path=note_path, root=60, release=.1)
keys.tweak(release=.25).set(gain_db=-2, pan=.1)
keys.fx("echo", chain(Delay(delay_seconds=.3, mix=.15)))
audio = rack.render(end=song.bar(length))
```

Names, paths and musical values are session inputs. `view` counts starts, including each note of a chord. It does not measure loudness or sustain.

| Operation | Effect |
|---|---|
| `rack.add(name, source)` | New or restored strip. An existing same-name lane uses this source on playback. Source type must match |
| `strip.set(source=other)` | Replace the instrument across the lane while keeping notes and effects. Clears any old parameter recipe |
| `strip.patch(factory, **params)` · `strip.tweak(**changes)` | Create or adjust a playable callback. `settings()` exposes the named parameters passed via patch. Arbitrary callbacks have no inferred knobs |
| `strip.fx(name, fn)` · `strip.fx(name, None)` | Add or replace a stereo processor in place, or delete it. Named effects run in order before strip gain and balance. Replace a slot to change its parameters |
| `strip.bypass.add(name)` · `strip.bypass.discard(name)` | Disable or enable one effect |
| `strip.set(mute=True)` · `rack.render(end, solo="keys")` | Mute or isolate. Explicit mute wins over solo |
| `rack.remove(name)` | Remove the strip and silence its lane. Dry events remain. Re-adding starts with fresh controls |
| `rack.score().check(mono=["bass"])` | Check events with active sources. Release tails and effects need an audio check |

Use `rack.render` for previews and export when using a rack. A direct `song.render` bypasses rack controls, source changes and removals. Render past the last attack for effect tails. [Desk](DESK.md) · [Listening](EAR.md)

## Inspect and double a part in Session

```python
print(s.arrangement(bar=0, bars=8))
second = s.layer("lead", "second", voice(other_path, root=60), gain=.5, bar=2, bars=2)
second.set(pan=.2)
print(s.arrangement(bar=2, bars=2))
```

`s.layer(part, name, source, *, gain=1., pan=0., bar=0, bars=None, transpose=0, align=None)` copies the current performance into a new strip. Use a player for notes or a sample for hits. A range includes starts up to the next boundary, excluding that boundary. Without a length, copy through the end. The default whole-part copy includes pickups before zero. Later edits are independent.

Timing, gate, per-event gain and pan, rate and offsets stay intact. Transpose notes in semitones. The new strip starts unmuted with its own linear gain (positive), balance and empty effects chain. Hit alignment follows the original strip unless overridden. When enabled, it replaces event offsets with the new sample's detected onset at playback.

`s.arrangement()` counts attacks per bar. A dash means a written gate continues, a dot means no starts or known gates. Check actual tails and levels by ear. Shared sources use Sound Box assignment IDs, otherwise file paths or the same array or player object. The same recording may sound different through two patches. "Same attacks" groups unmuted parts with identical starts and pitch intervals in a bar. Signed offsets show transposition from the first part in semitones. This comparison ignores gain, duration and processing. Score-only lanes show occupancy without a single assigned instrument.

## Playback and master

Polyphony is the default. `s["bass"].set(mode="mono")` retriggers and cuts the previous dry sound, including its release, before each new onset. `"retrigger"` is an alias. Simultaneous notes are ambiguous in mono. `mode="legato", glide_ms=65` joins touching or overlapping notes with one attack and a continuous pitch transition. Set `glide_ms=0` for an immediate change. A gap starts a new attack. Each connected group uses its first recording with varying playback speed. It cannot extend an exhausted sample. Effects can ring past the cut. A gate overlap from `score().check` describes notation, not the printed tails.

```python
from effects import highpass, lowpass, delay, reverb, saturate

s[part].fx("space", reverb(size=size, mix=amount))
s[part].fx("echo", delay(beats=interval, bpm=s.song.bpm, mix=amount))
s.master.fx("color", saturate(drive=drive))
s.master.fade_out(seconds=fade_length)
```

All inserts are optional. A named slot can be replaced or removed with `.fx(name, None)`. A standalone `.fx(processor)` appends a slot. `lowpass(hz)` and `highpass(hz)` accept an optional filter order. Custom stereo functions must preserve length and reset their state for each call. The master processes the combined signal even on a solo render. Use `s.render(end, master=False)` for pre-master audio. Scope captures post-insert, pre-master stems and the processed mix from a single pass. Only export and explicit `final=True` calls to render, listen or Scope apply the requested ending fade. No default limiter, normalization or fade.

Session reuses unchanged dry audio for banks, pinned hits and arrays within a bounded memory cache. Edits to notes, sources, timing or voice modes invalidate that lane. Custom players and effects run again. Use the same Session for repeated previews. `s.branch()` shares cached dry audio but keeps its own controls.
