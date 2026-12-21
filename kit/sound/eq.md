# EQ · frequency conflicts

Identify bandwidth, duration and the parts involved. For a single event, compare a local edit with global correction.

**Unwanted ring.** Track it across notes. If it follows pitch, inspect the harmonic, waveform, gesture or sample layer. A fixed notch will affect different harmonics on different notes. If it stays put, check body, room or effect resonances. Cross-check on another system before compensating for your room. A strong narrow boost can make almost any band unpleasant. Confirm the hypothesis with a small cut in context.

**One part obscures another.** Identify the missing attack, pitch or release. Lower the competitor briefly. For a whole sound, check gain. For overlapping tails, check length. For a specific band, adjust the part that needs it less. Compare the conflict and an exposed passage. Overlap may create a desired blend. [Hafezi and Reiss on masking](https://aes.org/publications/elibrary/elibrary-page/?id=17637)

| Goal | Tool and trade-off |
|---|---|
| Adjust warmth, clarity or tilt | A broad bell affects a region around its center. A shelf affects the range beyond its transition. Compare with a fader change |
| Reduce a ring | Higher bell Q usually narrows the band. Excessive selectivity can add ringing. Check transients |
| Remove rumble or excess top | High-pass attenuates lows and low-pass attenuates highs. Cutoff sits within the transition. The dB per octave slope describes the roll-off farther away. Check fundamentals and related layers |
| Make space intermittently | Automate known events. Use dynamic EQ for recurring excess and an external detector when another part triggers the conflict. Check color between events |

**Phase and summing.** Minimum-phase filters shift phase near the transition. Parallel layers can change attack and bass. Linear-phase FIR introduces latency and may cause pre-ringing. Offline `scipy.signal.sosfiltfilt(..., axis=0)` runs a stereo array forward and backward. The squared magnitude response doubles the adjustment in dB. For one pass use `sosfilt(..., axis=0)` with state carried between blocks.

At comparable loudness, check that the detail emerges without thinning adjacent notes or the transition. An analyzer locates a frequency and duration. Decide musical priority in context.

[FabFilter on EQ and phase](https://www.fabfilter.com/learn/equalization) · [SciPy documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.filtfilt.html)
