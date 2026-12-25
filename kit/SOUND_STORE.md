# Sound store · details

Read this when a card or a stored file raises a question. For finding and playing sounds use [Sound Box](SOUND_BOX.md).

## Files

- `.soundbox/` keeps exact file bytes and a private SQLite record keyed by SHA-256. Changed bytes get a new ID, the source stays untouched. Keep the folder with `song.json`.
- Files you load, sampled voices, arrays and exports register automatically. Session also collects downloads and unpacked files in the project folder. Archives must be unpacked. Home, symlinks and dependencies are never scanned.
- `box.add(path, credit={"page": page, "license": name, "attribution": text})` records where a file came from. `box.add(new, parent=old, action="trim")` links an edit to its source. `action="reference"` or `"tutorial"` keeps study material out of sound searches. Leave private details out of labels and credits.
- `box.history(path)` lists revisions. If a compressed file fails to decode, FFmpeg prepares a WAV for playback and `box.original` still points to the input.
- `.venv/bin/python kit/soundbox.py recent`, `info ID` and `events` print cards, details and the local log. The log proves preparation, not that anyone listened.

## Reading a card

- Cards describe a signal, never its quality. Noise or an odd resonance can be exactly what the phrase needs.
- Onset is the first crossing of -30 dB relative to the strongest block, attack ends at -3 dB, tail lasts to the last -40 dB block. The tail of a loop can span many hits.
- Spectral peaks can be harmonics. For a steady low sound the card names the note and its error in cents.
- `motion` shows level, share above 4 kHz and three main peaks in windows from the onset. `texture~` gives tentative impressions in the same order, `?` is ambiguous, `-` too little signal.
- Spectral peaks cover the first four seconds when `peaks_first_s` is set. Loudness can be missing on short clips. Full numbers: `box.info(id)["analysis"]`.
- `same_up_to_gain` compares channels after a level adjustment. Root names and tags come from libraries and can be wrong.

## Bank limits

A request fetches up to 16 recorded notes (12 for VSCO), the ones nearest to the written line. Resampling between them also changes attack and decay. `player.describe(notes)` shows the shifts, `player.take(1)` another recorded take. SFZ banks give their recordings and velocity layers, not every setting of the original patch. A failed load keeps the previous instrument, `box.pick(id, retry=True)` tries again.

## Blind comparison

Use it when a name might sway the choice. It needs at least 400 ms of audible material.

```python
trial = s.audition(part, within=others, bar=i, bars=n, blind=True, reel=True)
print(trial)                              # neutral letters
decision = trial.choose(letter)           # fixes the choice, then reveals names and credits
trial.keep()                              # optional, applies the chosen source
```

A later process continues with `s.blind_trial(saved_folder)`. For an independent listener copy only the contents of `trial.folder`. For finished mixes use `preview` and `reopen` from `blind`.
