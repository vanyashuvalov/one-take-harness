# Voice · score and render

Keep the vocal part separate from the backing for precise performance control. This example targets [OpenUtau-Chiaki CLI](https://github.com/chiakich/OpenUtau-chiaki/blob/master/OpenUtau.Cli/REFERENCE.md), a distinct build with its own interface. JSON preparation and stem arithmetic were tested locally. The engine was not installed. Verify availability, version and [terms](sources.md).

## Render a phrase

On an installed build, run `OpenUtau.Cli singers`, then `OpenUtau.Cli phonemizers --singer "$SINGER"` and `OpenUtau.Cli expressions --singer "$SINGER"`. On macOS the [developer](https://github.com/chiakich/OpenUtau-chiaki/releases/latest) points to the executable in `/Applications/OpenUtau-Chiaki.app/Contents/MacOS/`. Set SINGER to the bank path and PHONEMIZER to the exact compatible identifier for the lyric language. Inspect expressions for this voice.

Use an English-capable voice for this example. “Light, stay” tests consonant onset, a melisma and a gap. Run from the root with `PYTHONPATH=kit` and the exported environment variables.

```python
from vocal.parts import score
import os, json
from pathlib import Path
part = score([(4, 1, 62, 'Light'), (5, .5, 64, '+'), (6, 2, 60, 'stay')],
             bpm=96, singer=os.environ['SINGER'], phonemizer=os.environ['PHONEMIZER'])
Path('lead.json').write_text(json.dumps(part, ensure_ascii=False), encoding='utf-8')
```

Use one line, absolute positions and durations in quarter notes, 480 ticks per quarter. The first four beats leave space for consonants. For tempo changes, multiple lines or detailed automation, edit native [USTX](https://github.com/openutau/OpenUtau/wiki/USTX-file-format) with a common tempo map or work through serve. Preserve ensemble tempo.

```sh
OpenUtau.Cli ustx lead.json --out lead.ustx
OpenUtau.Cli phonemize lead.ustx --singer "$SINGER"
OpenUtau.Cli render lead.ustx --singer "$SINGER" --load-pitch untuned --seed 73 --out lead.wav
```

Inspect success flags, warnings, phonemes, their boundaries and the actual output paths. Listen without reading the text. The creator recommends C3–G5 for CHiAKi. The untuned mode fills pitch where a curve has yet to be drawn. Check for stale curves after note edits. The all mode overwrites manual edits too. Keep a copy. Fix pronunciation in lyrics or phonemes, and flat delivery through transitions, pitch shape and supported expressions. Compare against a steady version in the mix. Use a separate performance for a double.

The [creator's documentation](https://chiaki.ch/character/chiaki/llms.txt) describes pitch and variation generation. Save version, settings, seed and WAV digest. Process, cache and render order can affect results. CLI defaults to mono WAV by track at 44.1 kHz, 16 bit. Check `outputs`. Import a complete render from common zero with `song.sample('lead', 0, 'lead.wav')`. Account for the start tick of a partial render. Preserve consonants and avoid double offsets. [Session guide](session.md)
