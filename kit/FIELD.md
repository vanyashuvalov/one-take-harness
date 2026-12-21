# Research notes

**Predictability.** In pop harmony, surprise interacted with the certainty of expectations. Under uncertainty, an expected arrival could be pleasurable. Distinguish local expectations from general familiarity. Average chord ratings offer no recipe. [Cheung et al.](https://doi.org/10.1016/j.cub.2019.09.067)

**Repetition.** Internal repetition, repeated listening and similarity across works are different questions. In a four-week study of 40 examples, liking grew with familiarity even for simpler music. [Madison and Schiölde](https://pmc.ncbi.nlm.nih.gov/articles/PMC5374342/)

**Motion.** Original timing and tight quantization both rated highly in an experiment using two swing and funk performances. Exaggerated deviations hurt ratings. Timing choices in other settings remain open. [Senn et al.](https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2016.01487/full)

**References.** An example can broaden exploration or anchor it to incidental details. Identify the problem the artist solved. This [fixation study](https://doi.org/10.3758/BF03202751) and [counterexample](https://doi.org/10.1002/jocb.178) concern design.

**Unspoken ideas.** Composers describe exploring through direct interaction with material. Words can follow discoveries made in sound. [Schiavio et al.](https://doi.org/10.1177/1029864920943931)

## Signal checks

15 December 2026, 44.1 kHz. These measure technical behavior only.

- **Synthesis.** With a unit-amplitude 7 kHz sine through `tanh(3*x)`, the 35 kHz fifth harmonic folded to 9.1 kHz at −21.9 dB relative to the fundamental. Generating and processing at 8× and returning with `resample_poly` gave −98.3 dB. One-second Hann-windowed FFT. Results depend on signal and nonlinearity.
- **Effects.** A unit impulse through Pedalboard Delay at 150 ms, mix 1, feedback 0.4 produced identical samples in one pass and ten stateful 100 ms blocks. Resetting every block yielded silence.
- **EQ.** At the 7 kHz cutoff, a second-order Butterworth gave −3.01 dB on a 7 kHz sine in one pass and −6.02 dB forward and backward, excluding 5,000 samples at each edge.
