# Effects · dynamics, space and motion

Decide what should drive a change. A gesture, signal level, another part and a section boundary suggest different controls. One note may only need an envelope or automation. For frequency conflicts see [EQ](eq.md).

## Weight and attack

A compressor measures signal through a detector and adjusts gain over time. Threshold and ratio set the static response above threshold. Knee softens the transition. Attack and release govern how fast gain changes. Attack time cannot guarantee a fixed interval of untouched audio. Peak and average-energy detection respond differently to clicks. Identify what triggers reduction and what disappears with it.

- Separate peak, body and the gap to the next hit. Fast action can soften impact. Slower action can expose the peak. Short recovery may distort bass and long recovery may affect the next accent. Pumping can be intentional.
- If bass pulls the backing down, inspect the bus detector. A sidechain filter changes sensitivity. An audio-path filter changes the bass itself. Adjust the level directly for a single accent.
- Saturation adds spectral components. One note may gain definition on small speakers. Chords can introduce intermodulation. Compare processing voices individually and together, matching output levels. Check [aliasing](synthesis.md) if the top sounds harsh.
- EQ before distortion changes harmonic generation. Afterward it shapes the resulting spectrum. Test parallel paths with an impulse for latency and comb filtering.

## Space and motion

A close dry voice may carry the emotion. A sample may already include distance. Check a pause and the following accent without extra ambience. Add reverb when it creates connection, distance, contrast or a musical event. It might belong on one ending, the whole piece or nowhere.

Muting a return changes level and can affect a nonlinear bus. Render both through the same bus, match copies afterward and inspect the pre-bus result if needed. When a tail completes one phrase but smears the next, stop new sends while allowing the existing tail to decay. Alternatively, leave a gap when the tail deserves attention.

If echo supplies notes or feedback shapes the instrument, compare two performances of the effect. A dry version may remove part of the composition. Check where the response competes and whether it should take the foreground.

Direct sound conveys proximity and attack. Early reflections suggest placement and size. Late decay links events. Longer predelay can expose an attack but detach the space from its source. Keep separate returns fully wet to avoid duplicating dry audio. Automate a send for a particular ending when useful.

Delay time places the answer, feedback sets repetition and a loop filter changes each repeat. Check how a free-running rhythm meets the melody. Modulating delay shifts pitch and can create moving cancellations when mixed with the original. If width costs the theme in mono, preserve a direct center or change the widening method.

## Python

[Ready effects](../RACK.md#ready-effects) cover EQ, compression, limiting, saturation, tape, space and modulation, and are saved with the song. Below them: With [Pedalboard](https://github.com/spotify/pedalboard), `board(x.T.copy(), SR).T` passes a channels-first buffer. Pad the input with silence for tails. Preserve state across blocks with `reset=False` and start independent comparisons from equal states. Check seams and the ending. External AU/VST3 plugins execute code. Verify provenance, compatibility and terms separately.

[Compressor design, Giannoulis et al.](https://eecs.qmul.ac.uk/~josh/documents/2012/GiannoulisMassbergReiss-dynamicrangecompression-JAES2012.pdf) · [Ableton effects and routing](https://www.ableton.com/en/manual/live-audio-effect-reference/)
