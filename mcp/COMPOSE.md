# Write the song

You write the music as ordinary Python with `Session`. Start from the script that `find_sounds` returned.

**Before the notes.** Decide in one sentence what a listener will remember: a riff, a rhythm, a sound, a turn. Use the tempo, groove and form of the study as a frame. Never copy its melody.

## Calls

Bars and beats count from 0. Positions and lengths are beats, four in a bar.

| Task | Call |
|---|---|
| Notes | `s.bar(0).phrase("lead", [(0, "A4", 1), (1.5, "C5", .5, .7)])`, a row is (beat, pitch, length, gain). Rows may run past the bar |
| Pitches | `"A3"`, MIDI `57`, a degree `"5"` of the key, a list, or `chord("Am7")` |
| Drum hits | `s.bar(0).hits("kick", [0, 2.5, (3.5, .6)])`, a row is a beat or (beat, gain) |
| Pattern | `p = Pattern("x..x..x.")` in sixteenths, `s.bar(4).place("hat", p, repeats=8)` |
| Repeat bars | `s.copy(0, bars=4, to=4, repeats=3)`, then change something in the copies |
| Take out | `s.bar(7).remove("kick", bars=1)` |
| Level, place | `s["lead"].set(gain_db=-6, pan=.2)` |
| Effects | `s["lead"].fx("space", reverb(size=.4, mix=.2))`. Also `eq(low_cut=120)`, `delay(beats=.5, bpm=s.bpm, mix=.2)`, `saturate(2)`, `compress()`, `lowpass(hz)`, `width(.5)` from `effects` |
| Movement | `s.bar(8).automate("pad", "lowpass", [(0, 400), (16, 6000)])` |
| Room for the kick | `s.duck("808", "kick", depth_db=6)` |
| Another sound | `print(s.box.find("warm pluck", keys=["C4"]))`, then `s.swap("lead", s.box.pick("pick-..."))` |
| Finish | `print(s.export("take.mp3", tail_beats=4))`, `s.save()` |

## Arrangement

- A full track has the length of the studied references, usually two to three minutes. That is 60 to 100 bars, not 16. Stop earlier only for a requested loop or sketch.
- Write a section as a function or a pattern and place it several times, each time with a change.
- Give each part its own register and rhythm. The bass follows the harmony with several pitches, not one note.
- Build sections that differ: an intro without drums, a full part, a break, a return with something new. Change an element every 4 or 8 bars.
- Vary gains and lengths. Leave rests.
- A sampled string or wind may end after a few seconds. If the export warns about a gate, choose another sound or shorter notes.

## Mix

The table from `s.export` shows level, loudness and energy by band. Compare the balance with the study.

- Start from the levels in the starter script. Samples and presets all come at full level.
- The clipper on the master adds crunch above -6 dB. For a clean mix lower everything with `s.master.set(gain_db=-4)`.
- Cut lows from everything except the kick and bass with `eq(low_cut=120)`.
- If nearly all energy sits below 120 Hz, the lead and hats are too quiet or too dark.
- Spread pads and doubles, keep the bass in the middle.

The result has `draft` with `missing` until its checks are done. Run the calls it names and export again under the same name.

## Later

Run a new script with `s = Session.open()` and `print(s)`, change only what was asked and it saves itself. When the listener likes a part, call `s.keep("lead", "sound", said="their words")`.
