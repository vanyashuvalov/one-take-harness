# Synthesis from gesture to timbre

Choose a mechanism for the intended gesture. When emulating a player, compare with a [recording](source.md). Define what changes on contact, sustain, repetition, register shifts and release. Compare [dry attacks](../EAR.md) when effort should affect color. A steady sine can anchor the low end. An acoustic imitation usually needs more than a gain envelope.

## What gives an instrument its identity?

- **Excitation.** Impulse, friction, breath and continuous oscillation inject energy differently. Short, hard contact tends to excite a broader spectrum. Tie noise to effort and contact so it belongs to the gesture. A constant noise bed may sound detached.
- **Body.** Which frequencies track the note and which belong to the object? String harmonics move with pitch while soundboard resonances can stay put. Plate modes may be inharmonic. Let partials decay at different rates. A common gain envelope preserves their ratios.
- **Memory.** Is the previous note still vibrating? A pitch change on one breath differs from a new breath. Decide what resets, what carries over and how energy dissipates on release. Check fast notes for enough time to reveal their character.
- **Coupling.** Let a performance control have several related consequences. Force can change contact duration and upper-mode energy. Strike position can redistribute that energy. Random detuning alone cannot reproduce these relationships.

## Choosing a mechanism

| Intent | Control | Check |
|---|---|---|
| Stable pitch with evolving color | Additive partials with separate envelopes and shaped noise, or a rich oscillator with moving cutoff and resonance | Synchronous envelopes freeze the spectrum. A fixed cutoff darkens higher notes in relative terms |
| Bright opening that resolves into a clear tone | Phase modulation `sin(phase_c + I(t)*sin(phase_m))`. Frequency ratio sets sideband placement and index sets energy distribution | A high index can push sidebands beyond Nyquist or shift perceived pitch |
| One object under different touches | Feed an impulse to decaying resonators. A single hit can use `sum(a_k * exp(-t/tau_k) * sin(2π f_k t + p_k))`. Change amplitudes with position while keeping characteristic frequencies | Long bright modes accumulate in chords. Linear models miss strong nonlinear interactions |
| Plucked string with controllable decay | Excite a lossy delay loop. The period is close to the loop length. Dampen high frequencies faster | Filter phase affects tuning. Check fractional delay, feedback stability and release |

## Implement and test

Separate contact, tone buildup and continuation. Mute the noise transient while retaining the harmonic rise. Then keep contact and change how components enter and decay. This helps locate the defining gesture. For a sustained sound the critical detail may be a transition. For a short one it may be how the next hit is exposed.

Bypass shared echo if each note has the same halo. If articulation returns, adjust the send. If effort still makes little difference, compare short and long excitation of the same body. Exact mechanical repetition can be valuable.

Integrate varying frequency over time with `phase = 2π*cumsum(hz)/sr`. Using `hz(t)*t` for a slide changes the instantaneous frequency. Avoid unintended jumps at joins and releases. For saws and pulses use band-limited tables, a sum of available harmonics or discontinuity correction. Oversample before nonlinear processing and low-pass before returning to the original rate. A later filter cannot separate already folded components from wanted audio.

Compare fixed and responsive spectra at similar level. Test register extremes, rapid repeats, tails in gaps and the part in the arrangement. For `Song.note`, pass any `synth(hz, seconds, sr)` and capture gesture parameters in the callback. For shared state across notes, render a continuous part into `Song.sample`.

[DDSP harmonics and noise](https://magenta.withgoogle.com/ddsp) · [Contact and resonance models](https://www.persianney.com/kvdoelcsubc/publications/modalpaper.pdf) · [Waveguides](https://aaltodoc.aalto.fi/server/api/core/bitstreams/26192418-6b82-4009-a04e-ec035f173856/content) · [Discontinuity correction](https://mac.kaist.ac.kr/pubs/ValimakiPeknenNam-jasa2012.pdf). Setting parameters by hand does not reproduce a trained DDSP model.
