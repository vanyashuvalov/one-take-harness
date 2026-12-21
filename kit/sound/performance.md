# Performance between notes

**Use a difficult gesture from the piece with its neighbors.** What starts over, what continues and what does the player damp? Compare the source, dry part and processed mix separately.

| Passage | Check | Try |
|---|---|---|
| Repeated hits | Light and heavy hits after gain compensation. How does the open hat close? | Select a velocity layer, then a take within it. Link choking to hand or pedal motion. Keep exact repetition when it drives the groove |
| Guitar | String count, fingering changes, pick contact and note endings | Seek both open and muted articulations for that contrast. Filtering and shortening an open note is an approximation. Check the riff before the amp and after the cabinet. Use independent takes for double tracking |
| Bow, wind or voice | Is each connected note getting a fresh attack? | Choose breaths, bow changes and consonant boundaries. Seek recorded transitions or maintain continuous excitation |
| Keys and bass | Do attack, release and overlap respond to register, pedal and effort? | Check extreme notes, zone crossings, premature cutoffs and interaction with the previous note |
| Melody feels offbeat | Compare note-on, energy buildup and perceived accent against drums. Substitute short clicks at the same positions | If displacement persists, inspect phrasing. Otherwise check leading silence and effect latency. Avoid aligning everything to peaks |

Check the fundamental against the MIDI map. Octave labels vary and the strongest peak may be an overtone. Doubling playback speed raises pitch an octave and halves duration. [Sampler zones](https://www.ableton.com/en/packs/sampler/) · [SFZ round robin](https://sfzformat.com/opcodes/seq_length/).

## Optional code

```python
from performance import Zone, choose, player
# Use the instrument's actual layer boundaries. These are illustrative.
zones = [Zone(path, 52, "open", 1, 80) for path in soft_takes]
zones += [Zone(path, 52, "open", 81, 127) for path in hard_takes]
path, root, count = choose(zones, 53, "open", 95, take=1)
song.note("part", 0, 53, 1, player(zones, "open", 95, take=1))
```

Bind `take` to the event. It cycles through takes in the nearest eligible zone. A single path provides one take. Missing strokes and velocity layers raise errors. Set `reach` to limit transposition in semitones. Set gain separately. For one recording use `studio.voice(path, root)`. For `prefix_60.wav` and similar roots use `studio.instrument(prefix, folder)`. These helpers cannot create legato or extend short recordings. You can implement the playing directly.
