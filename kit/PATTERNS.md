# Bar and Pattern on one timeline

Play directly, capture a passage later or write a reusable phrase first. All three paths work together. The examples assume an existing Session with pitched and sample strips. Variable names stand for your own music.

## Capture and answer

```python
b = s.bar(i)
b.phrase(part, rows)
p = s.pattern(part, bar=i, bars=length)
reply = p.rewrite(cut, notes=ending)
s.bar(j).place(part, reply)
```

Capture reads performed timing, including microtiming, and resolves pitch to MIDI. The snapshot is independent. The original remains where you played it. A captured phrase spans the selected bars.

## Write or vary

- `Pattern(grid, step=beat_length)` reads hits (`x`), rests (`.`), ties (`-`), space-separated notes and chords joined with `+`. Default step is .25 beats. Numbers are MIDI. Degree strings follow the key at placement.
- `p = Pattern(beats=span)` starts empty. Append `p.note(beat, pitch, duration, gain, pan, ms=0)` or `p.hit(beat, gain, rate, pan, duration=None, offset=0, ms=0)`. Gain, rate and pan are optional. Use keywords for hit duration, offset in seconds and microtiming in ms. `Pattern.notes(rows, beats=span)` and `Pattern.hits(rows, beats=span)` take the positional fields.
- `v = p.vary(start, end, transpose=steps, gain=factor, shift=beats, ms=offset)` changes selected starts on a copy. All arguments optional. Semitones for notes (pass `key=` for degrees), `rate=` for hits. Gain and rate multiply. Timing offsets add.
- `v = p.rewrite(start, end, notes=rows)` changes starts in [start, end). Use `hits=` for samples. Replacement rows start at zero relative to the cut. Omit end to change the rest of the phrase. Omit rows for a gap. Notes held from earlier remain.
- `v = p.copy()` makes an editable copy. Index by event, including individual chord tones. `p.at(beat, pitch)` needs a unique match. `p.between(start, end)` returns live points. Edit fields or delete via `del p.events[index]`. `velocity(levels)` cycles gains, `shift(indices, ms=offset)` adjusts timing, `roll(beat, count, span=length)` subdivides one hit or inserts a roll. Nearby ghost hits remain.

## Arrange

```python
parts = {part: p, other: q}
answer = {**parts, part: reply}
s.bar(i).sequence(parts, answer)
s.bar(i).copy([part, other], bars=length, to=j)
s.bar(j).move(other, bars=length, to=k)
s.bar(k).remove(other, bars=length)
```

- `b.place(part, p, repeats=n)` repeats a phrase of any positive length. `b.scene(parts, bars=n)` fills a span. `b.sequence(*blocks, repeats=n)` takes successive dictionaries of Patterns. Each block spans its longest part. Shorter patterns must tile in whole cycles.
- Placement adds by default. `replace=True` replaces starts on specified lanes only. Destinations are absolute bar indices. Direct attacks and grid strings are selected by onset. Patterns are selected by placement start, including pickups and events across bar lines.
- `with s.edit(part, bar=i, bars=n) as take:` commits on successful exit only. Include complete spans of overlapping patterns. Select events inside the block with `take.between`. For a single changed occurrence you can also place a variation with `replace=True`.
- Compare against the same backing with `s.compare(part, patterns=options, bar=i, bars=n)`. Open the returned file with [hear](EAR.md#audio-input).
