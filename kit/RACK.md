# Instruments and inserts

`Rack(song)` is a live instrument list for a Desk timeline. One name identifies one playable source across its scenes. A source can be a finished file, a mono or stereo array at 44.1 kHz built from any number of layers, or a pitched player callback. Use separate strips when layers need independent timing or automation. Keep multisource or fitted loop lanes on the underlying score if their individual events use different sources. Those lanes appear as "score only" and play through unchanged.

```python
from desk import Song, voice, chain
from rack import Rack
from pedalboard import Delay

song = Song(bpm, key=key)
rack = Rack(song)
drum = rack.add("rim", hit_path, align=True)
keys = rack.add("keys", voice(note_path, root=60))
song.scene(drum.clip("x..."), keys.clip("1 - 3 ."), bars=4)
print(rack.view(bar=0, bars=4))
print(rack["keys"].settings())
keys.patch(voice, path=note_path, root=60, release=.1)
keys.tweak(release=.25).set(gain_db=-2, pan=.1)
keys.fx("echo", chain(Delay(delay_seconds=.3, mix=.15)))
audio = rack.render(end=song.bar(4))
```

For a pitched one-shot with an unwanted quiet lead-in, use `voice(path, root, align=True)`. This trims to the first crossing at −30 dB relative to peak before pitch changes. Check the waveform first. Leave alignment off for intentional soft attacks. For hit samples the switch belongs on `add`.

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

## Change only some bars

```python
s.swap("lead", other_player, bar=8, bars=4)   # another sound for these bars, same notes
s.undo_swap("lead", bar=8)                    # back to the previous sound there
s.isolate("lead", bar=12, bars=1)             # then edit notes in bar 12 only
```

Notes belong to a range by their placement, so a pickup changes together with its bar. Omit `bars` to continue to the end. Ranges on one part cannot overlap. Repeat the same bars to replace a sound. Inserts, level and voice mode stay shared. New notes must suit both the part's own sound and the sound of their bars. `s.view()` lists ranges. `s.compare`, `s.audition` and `s.listen(part, sound=...)` play each candidate in every bar, ignoring ranges.

A live Surge part is one continuous performance, so a changed note alters the oscillator phase of everything after it. `swap` with bars keeps the original performance and splices the new one in with 5 ms fades. The bars before and after keep their audio. The original tail returns at the end of the range, and new notes can ring past it. For note edits call `isolate` before editing. Samples need no isolation. Many Surge patches start from a random phase, so each new render differs slightly. The project therefore keeps every played lane in `.takes/lanes` and reuses it while patch, macros, tempo and notes stay the same, also after a restart. The store holds the latest 2 GB. Clearing it, or restoring a version in a new folder, plays those patches afresh.

## Automation and ducking

```python
s.bar(8).automate("pad", "lowpass", [(0, 8000), (16, 300)])   # beats from bar 8, Hz
s.bar(12).automate("pad", "lowpass", [(0, 20000)])            # open again
s["pad"].automate("gain_db", [(0, -12), (8, 0)])              # beats from the song start
s.duck("bass", "kick", depth_db=6, attack_ms=3, hold_ms=0, release_ms=150)
```

Controls are `gain_db` (added to the fader, -120 to 24), `pan` (-1 to 1), `lowpass` and `highpass` (20 to 20000 Hz, 12 dB per octave). Nothing changes before the first point. Values move in a line, cutoffs by octave. The last value holds until the next move, so write the return explicitly. 20000 turns a lowpass off and 20 a highpass. A move starting inside an older one takes over from there. A jump takes 5 ms. `automate(control, None)` clears it. Order: inserts, filters, fader and pan, ducking.

`duck` follows the written hits of the other part, not its audio level. It works with that part muted or in a solo, and every hit dips by the full depth. For a recorded loop write its hits on a muted guide part. `depth_db=0` removes the link. The master has no automation. Use its inserts.

## Playback and master

Polyphony is the default. `s["bass"].set(mode="mono")` retriggers and cuts the previous dry sound, including its release, before each new onset. `"retrigger"` is an alias. Simultaneous notes are ambiguous in mono. `mode="legato", glide_ms=65` joins touching or overlapping notes with one attack and a continuous pitch transition. Set `glide_ms=0` for an immediate change. A gap starts a new attack. Each connected group uses its first recording with varying playback speed. It cannot extend an exhausted sample. Effects can ring past the cut. A gate overlap from `score().check` describes notation, not the printed tails. Surge patches support poly only. For a mono line end each note before the next.

```python
from effects import highpass, lowpass, delay, reverb, saturate

s[part].fx("space", reverb(size=size, mix=amount))
s[part].fx("echo", delay(beats=interval, bpm=s.song.bpm, mix=amount))
s.master.fx("color", saturate(drive=drive))
s.master.fade_out(seconds=fade_length)
```

All inserts are optional. A named slot can be replaced or removed with `.fx(name, None)`. A standalone `.fx(processor)` appends a slot. `lowpass(hz)` and `highpass(hz)` accept an optional filter order. Custom stereo functions must preserve length and reset their state for each call. The master processes the combined signal even on a solo render. Use `s.render(end, master=False)` for pre-master audio. Scope captures post-insert, pre-master stems and the processed mix from a single pass. Only export and explicit `final=True` calls to render, listen or Scope apply the requested ending fade. No default limiter, normalization or fade.

Session reuses unchanged dry audio for banks, pinned hits and arrays within a bounded memory cache. Edits to notes, sources, timing or voice modes invalidate that lane. Surge lanes are reused by patch, macros and notes. Custom players and effects run again. Use the same Session for repeated previews. `s.branch()` shares cached dry audio but keeps its own controls.

## Surge XT · optional local bank

Use an existing One Take Composer checkout with the macOS arm64 TaktSurge library, headers and preset resources. Once per trusted workspace on Apple Silicon with Xcode command line tools, run `.venv/bin/python kit/surge.py install /path/to/Takt`. The local host in `.surge` reads Composer's bank in place. To share an installation set `ONE_TAKE_SURGE` to its absolute directory. Keep this directory private. No binaries or factory patches ship with the kit.

```python
import surge
print(surge.categories())  # names to search for
print(surge.find(*terms))  # case-insensitive substrings of category, name, author or macro
source = surge.Patch(preset_id)
s.add(part, source)
# Once the part has notes, compare the same performance over the same backing.
options = {p: surge.Patch(p) for p in candidate_ids}
trial = s.compare(part, sources=options, bar=i, bars=n, match=True)
print(trial['file'], trial['stems'])
s[part].set(source=options[chosen_id])
```

Use the actual phrase, register and context. Inspect the played stems in Sound Box. Match levels for previews only. Check the chosen patch level in the mix. Some patches are much louder than others. Use `surge.Patch(preset_id, macros={control_name: value}, voices=count)` for macro values 0–1 and 1–16 voices. A unique macro name or index 0–7 works. `source.identity()` records the patch hash and settings.

Keep the strip in poly mode. Patch voicing, internal effects and modulation run continuously on the session clock. Use whole MIDI keys and nonnegative starts. Gain is velocity from 0 to 1, more plays as 1. An invalid key or voice mode is rejected as you write it, and the part stays unchanged. Note changes can lag by a DSP block. Simultaneous pans are averaged on the shared output. For independent panning use separate strips. Leave space for release tails. Preserve the exact audio alongside the score when saving versions. See the [Surge FAQ](https://surge-synthesizer.github.io/faq/) for music and software terms.

Reinstall after upgrading the host. The installer also links Composer's optional CC0 acoustic recordings. Sound Box maps each recording to its closest register and compensates its measured tuning. No recording enters a project until picked.

A live Surge patch checks three pitches on first use per setting. A consistent offset is corrected inside the synth only if replay confirms it. The patch keeps its octave and modulation. Inspect `source.tuning()`. Uncertain estimates keep the original. For intentional detuning use `surge.Patch(preset_id,tune=False)`.

Installation measures two registers per patch at velocity 0.8, one second held plus one second released. Rebuild just the private search metadata with `.venv/bin/python kit/patchtags.py`. `surge.profile(preset_id)` gives rise to half peak, held level, observed release above 5% of peak (capped at one second), spectral centroid, top-three bin share, spectral movement and channel correlation. A tag is a search clue. Pitch, tempo, macro changes and playing style can change the sound. Search aliases such as warm for dark are approximate.
