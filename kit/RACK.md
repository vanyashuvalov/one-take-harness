# Rack · parts, movement, effects

`s["bass"]` is one part: a sound, notes, effects, level and place. `print(s)` lists all of them. Every row below also works inside an opened song.

| Operation | Effect |
|---|---|
| `s.add(name, source)` | New part. A source is a hit path, an array at 44.1 kHz or a player for notes. `align=True` trims leading silence of a hit. For a pitched recording use `voice(path, root, align=True)`. Leave it off for a soft attack |
| `s.swap(name, source)` | Another sound, same notes and effects. `s.undo_swap(name)` goes back |
| `s.shorten(name, 300)` | A hit ends 300 ms after its attack with a soft fade, so a kick stops ringing under the bass. `s.undo_swap(name)` brings the tail back |
| `s[name].set(gain_db=-3, pan=.2, mute=True)` | Level, place, mute |
| `s[name].fx("space", reverb(...))`, `.fx("space", None)` | Add or replace an effect by its slot name, or remove it. They run in the order added |
| `s[name].bypass.add("space")`, `.discard("space")` | Turn one effect off and on |
| `s[name].settings()` | The current sound, its card and parameters |
| `s.remove(name)` | Remove the part |

A layer that needs its own timing, effects or automation is a separate part.

## Loops and breaks

```python
from session import loop
s.add("break", loop(path, bars=2))                      # prints its tempo, hits and strongest notes
s.bar(0).phrase("break", [(0, 0, 32)])                  # from the loop's beat 0 for 32 beats, it repeats itself
s.bar(8).phrase("break", [(0, 0, 1.5), (1.5, 4, .5), (2, 1, 1), (3, 5, .25), (3.25, 5, .75)])   # chopped
```

A row is (beat, beat inside the loop, length[, gain]): the place in the recording stands where a pitch would. Everything else is an ordinary part: `s.edit`, `s.copy`, effects, `swap`, the sequencer. The loop follows `s.bpm`. A cut near a hit moves onto it, so pieces keep their attack and groove, and neighbours join without a seam.

- Length: `bars=` of 4 beats, `beats=` in other meters, or `bpm=` for a file that rings past its last bar. A tempo in the file name is enough. `start=12.4` with `bpm=` takes a passage from a longer recording.
- `fit="stretch"` keeps the pitch and suits melodic loops. `"hits"` moves every drum hit untouched, best for breaks. `"speed"` changes pitch with tempo like a turntable. `"free"` ignores tempo and hides the seam: rain, vinyl noise, crowds.
- Fit bass and chords to the printed notes of a melodic loop. `semitones=3` moves it into your key, later `s.transpose(3, "sample")`. A whole-song transpose leaves loops alone.
- Find them with `box.packs("drum breaks")` or `box.packs("soul loops")`, then `p.find(...)`. To duck by a loop write its kicks on a muted part.

## Double a part

`s.layer("lead", "second", voice(other_path, root=60), gain=.5, bar=2, bars=2, transpose=12)` copies the notes into a new part. Effects, ducking and mono mode are not copied, set them on the new part. Without `bars` it copies to the end. Later edits are independent. `s.arrangement(bar=0, bars=8)` shows attacks per bar, held notes and parts that move together.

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

`duck` follows the written hits of the other part, not its audio level. It works with that part muted or in a solo, and every hit dips by the full depth. `depth_db=0` removes the link. The master has no automation. Use its inserts.

## Playback and master

Samples and sampled banks have three modes. Polyphony is the default. `s[name].set(mode="mono")` cuts the previous note at each new one. `mode="legato", glide_ms=65` joins touching notes with one attack and a pitch glide. A gap starts a new attack.

**Surge patches are poly only** and control their own voicing. For a mono line end each note before the next one starts. `s.score().check(mono=[name])` finds overlaps.

Master effects process the whole signal, also in a solo. `s.master.fade_out(seconds=n)` fades the ending on export. `s.render(end, master=False)` gives audio before the master.

**Soft clipper.** A new song ends with one, as in One Take Composer: effects, `gain_db`, fade, clipper. Below -6 dBFS audio passes unchanged. Louder peaks bend and settle near -0.9 dBFS, so a hot mix gains crunch instead of breaking up. `s.master.set(gain_db=...)` decides how hard it works, `clip=False` removes it. Quiet acoustic or wide-dynamic music may not need it. Scope and export say how much it takes and in which bars. Songs saved with 1.2 or earlier open without it.

### Ready effects

A slot is a name: the same name replaces it, `None` removes it. A compressor lowers the level, so bring it back with its `gain_db`. To make a mix louder raise `s.master.set(gain_db=...)` and read `lufs` in the export report.

Import them from `effects`. `song.json` stores their settings, so the next script opens the song with them. A hand-written function or an outside plug-in is not stored and must be added again in every script.

| Effect | Settings and defaults |
|---|---|
| `eq` | `low_cut=hz`, `high_cut=hz`, `bells=[(hz, db[, q])]`, `low_shelf=(hz, db)`, `high_shelf=(hz, db)` |
| `compress` | `threshold_db=-18, ratio=4, attack_ms=10, release_ms=120, gain_db=0, mix=1`. `gain_db` restores the level, a lower `mix` is parallel compression |
| `limit` | `ceiling_db=-1, gain_db=0, release_ms=100`. Look-ahead, no gain of its own |
| `saturate` | `drive, mix=1`. 1 is soft, 4 is heavy. It reacts to the level coming in, so a quiet sound needs more. The level stays close to the original |
| `tape` | `amount=.4, tone=.5`. Warm colour from One Take Composer. Lower tone is darker |
| `reverb` | `size, mix, damping=.5, width=1` |
| `delay` | `beats, bpm=s.bpm` or `seconds`, then `mix, feedback=0` |
| `chorus`, `phaser` | `rate_hz, depth, mix`, phaser also `feedback` |
| `crush` | `bits=8, rate_hz=44100, mix=1` |
| `width` | `amount`. 0 is mono, 1 unchanged, 2 doubles the sides. Narrow a bass or a pad that vanishes in mono |
| `lowpass`, `highpass` | `hz, order=2` |

A custom stereo function must keep the length and reset its state on each call. Use the same Session for repeated previews: unchanged sounds are cached.

## Surge XT · optional local bank

The full install brings Surge XT presets and CC0 acoustic recordings. Search them by role and tone together:

```python
print(s.box.find("dark wide pad", keys=[50, 57], sources="surge"))   # tags after ~ come from measurements
s.add("pad", s.box.pick(pick_id))
```

- Inspect `hear(pick_id)` or play the part before deciding. Tags and names are search clues. Some patches are much louder than others, so check the level in the mix.
- `import surge`: `surge.categories()` names the groups, `surge.find("bass", "sub")` filters names. `surge.Patch(preset_id, macros={name: value}, voices=8)` sets macros from 0 to 1 and the number of voices. Swap it in with `s.swap`.
- Gain is velocity from 0 to 1 here. To go louder raise `gain_db`. Keys are whole MIDI notes. Notes at the same moment share one pan, so use separate parts for separate places. Leave space for release tails.
- Tuning is checked on first use and corrected when an offset is certain. `source.tuning()` shows it, `surge.Patch(preset_id, tune=False)` keeps an intentional detune.
- `surge.profile(preset_id)` gives measured rise, held level, release and brightness.

Installation problems: [INSTALL.md](../INSTALL.md). `ONE_TAKE_SURGE` points to a shared installation folder.
