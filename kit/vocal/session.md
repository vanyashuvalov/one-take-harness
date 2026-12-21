# Voice · a cappella, song and stems

Keep editable takes for producer handoff. For standalone a cappella, remove the guide and identify what sustains pitch, pulse and development. A single voice, ensemble or breath can carry the piece.

**Song.** Let voices and instruments answer each other. Try dropping the backing melody during a line and returning it in gaps. If tension disappears, examine shared motion and deliberate collisions. Compare the first and last appearances of a line. What changes with a new bass, addressee, ensemble or exposed delivery? A recurring way of pronouncing words can anchor a song without a repeating chorus.

**Voices.** Decide what a double contributes. Summing a duplicate in phase doubles amplitude. Ensemble depth needs performance differences. Trace each harmony as its own line over chord changes and non-chord lead notes. Consider unison, responses, a pedal or silence alongside parallel thirds. Check consonant attacks and long vowel releases together, especially where sibilants accumulate. [Doubling](https://izotope.com/community/blog/what-is-double-tracking) · [Harmony](https://izotope.com/community/blog/tips-for-mixing-vocal-harmonies)

**Editing and mixing.** Choose takes by whole thought. An edit within a vowel can reveal a pitch, room or formant shift. Check breaths at joins. Distinguish uneven delivery from arrangement conflicts. Word gain, compression, de-essing and clearing space in the backing address different causes. Compare direct sound and effect tails during a dense phrase and a gap. Excessive de-essing changes diction. [Mixing](../sound/mix.md) · [Effects](../sound/effects.md)

**Delivery.** Keep dry originals, independent doubles and harmonies for collaboration. To transfer an approved balance, print processed groups with a common start and end including pauses and tails. Count vocal returns once. Label dry lead, processed a cappella, instrumental and full mix clearly. Deliver only authorized versions.

```python
from vocal.parts import sum_stems
import numpy as np
# Aligned stereo arrays from one pass before shared nonlinear mastering.
acappella = sum_stems(lead_bus, backing_bus, vocal_return)
mix = sum_stems(acappella, instrumental)
assert mix.shape == premaster.shape
error_peak = float(np.max(np.abs(mix - premaster)))
```

Judge residuals relative to mix level. Independent normalization breaks the balance. For shared compression, cross-sends and sidechains, print groups in one pass with control signals active. A limited mix may differ from independently limited stems summed afterward. If a standalone version needs no ducking from a missing instrument, mix it separately and label it unsuitable for exact reconstruction.
