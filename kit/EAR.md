# Checking a render

Code describes the intent. Audio measurements show what changed in the signal. Listeners judge how convincing it sounds. Treat a model's response to audio as a hypothesis. Clip counts and confident language tell you little about taste.

## Questions you can test

- **Sound or phrase?** Hold notes and timing fixed, change the source and render the phrase with its neighbors. Then adapt the playing to the new instrument. If both versions feel weak, try simplifying or replacing the phrase.
- **Distinct articulations?** Compare dry attacks on the same pitch after gain compensation. A match means only level changed within that window. Check sample choice and velocity mapping. Exact repetition may be the point.
- **Did the change reach the mix?** Compare aligned passes with and without it. Hold randomness, delay and processing history constant. For identical signals, check routing, caches and edit scope. A difference alone establishes neither audibility nor improvement.
- **Form and ending.** Check the first and last statements, the densest transition and the tail. With audio access, follow the full piece in order. Otherwise check events and the [decoded file](sound/master.md) and state what remains uncertain.

## Tools

### Scope

`s.scope()` measures the mix and every part. Pass names for a selection, `bar=` and `bars=` for a passage. The stems of the latest report stay on disk, older reports and those of an export keep numbers and plots.

```python
report = s.scope(bar=i, bars=length)
print(report["summary"], report["plots"])
```

The mix comes first, then the requested post-insert stems in order. `plots` lists every page on shared axes. `plot` is the first page. One JSON report links each row to its part, WAV and page. The WAVs in `mix` and `stems` retain their original levels. Check external master processing on the actual file.

Compare any number of sources or aligned renders. Times are relative to each file.

```sh
.venv/bin/python kit/scope.py hit1.wav hit2.wav --fit --brief --bpm 144 --out hits
.venv/bin/python kit/scope.py full.wav minus.wav --start 12.3 --end 13.8 --out phrase
```

`--brief` prints one row per sound. Full measurements remain in JSON. At a supplied tempo, energy95_beats marks the time by which 95% of the selected signal energy has accumulated. It includes leading silence. This is a clue about overlap, not a recommended note length. Desk's alignment uses the first sample crossing a relative threshold. Scope uses 1 ms RMS blocks, so their onset estimates can differ.

Each JSON row names its PNG page in `plot`, relative to the report folder. In Python use `scope.inspect_audio(paths, out, start=0, end=None, fit=False)`. Requires NumPy, SciPy, SoundFile and Pillow. Each run replaces its own reports. Use distinct output prefixes.

Read the full waveform and spectrogram on the shared timeline. The right zoom fits 80 ms from the first 1 ms RMS block within 30 dB of the strongest block. On a mix this may simply be the window start. Silence has no onset. `--fit` scales plots per file peak for shape comparison. Measurements and source files retain original levels.

Energy times are relative to the selected window. The middle 90% of energy can miss quiet tails. Inspect the heat map for sustained lines after the attack. The spectrogram pools peak power over time. The mean spectrum uses overlapping Hann windows of 2048 samples. Spectral peaks are approximate bins, not notes. A power centroid can reflect a loud fundamental while a short click still stands out. Zoom in time to test this. Low L/R correlation alone cannot establish stereo quality. Check mono playback separately.

`performance.attacks(clips, ms=50)` compares adjacent dry attacks aligned by the author. `performance.contrast(a,b)` accepts equal-length files or 44.1 kHz arrays. `same_up_to_gain` checks for a near-identical waveform after one positive gain adjustment. Delay, noise and phase also change the residual. Test silence separately.

`studio.audition(*mixes, span=(start,end))` makes copies from full renders. Use seconds and at least 0.4 s for loudness matching. For silence or original dynamics use `match=False`. `studio.compare(a,b)` returns two copies and a summary. Match internal comparisons only. Preserve dynamics across sections.

Check stereo balance before describing width. JSON `stereo` compares the full window, the first 80 ms from onset and the remainder. Positive R-L means a louder right channel. Compare signed zero-lag correlation with the strongest absolute match within +/-0.5 ms. Use a 10 ms to 10 s selection for lag fitting. Positive fit samples place the right signal later. A strong match after alignment can indicate similar waveforms with different levels or phases. Periodic signals have ambiguous offsets. Avoid inferring physical delay, panning technique or perceptual width. Confirm impressions by listening.

## Audio input

Use native audio input when available for recordings, drafts and the decoded delivery. Pass the original path straight to the helper, including MP3 and M4A. It handles decoding and chunking. Keep original channels and rate for the main audition. Use mono or a reduced rate for a specific comparison or a documented host limit. If a long clip fails, try a shorter interval of the original first. Never use the user's speakers as model input. A missing or omitted audio block is unheard.

### Any agent

```sh
.venv/bin/python kit/hear.py track.wav --start 12 --seconds 8
.venv/bin/python kit/hear.py ID_A ID_B
```

It takes files, Sound Box IDs and pick IDs. The cards come first. Then open every listed plot with your image tool, and attach the recordings if your host accepts audio. If it rejects float WAV, prepare a compatible listening copy and retain the source. Without audio input the cards and plots are your evidence. State that limitation. Preparing a file does not mean you saw or heard it.

### Codex

Load the packaged helper once from the project root. It returns the measured cards, Scope pages through `image()`, and the actual WAVs through `audio()` in one tool response.

```js
store("hear", (await tools.exec_command({cmd:"cat kit/hear.js"})).output)
```

Call `await eval(load("hear"))(source)` with a path, a Sound Box ID or a list of either. Pass the returned file from a comparison or `s.listen()` directly. The helper opens every page in order, plays the source recordings, then plays the phrase. For a plain file it opens its own card and plays the file once. `await eval(load("hear"))("track.wav",12,8)` selects eight seconds from 12 s. The optional fourth argument selects the listening mode. The plots describe the original channels.

The default covers the first eight seconds of direct files and dry recordings, and the complete comparison or Session excerpt. Use short musical passages. Select another window for long sounds or if the onset falls later. Check that the tool actually returned the image and audio blocks. If an image is missing open its PNG directly. If the host cannot accept images, use the full numerical cards and disclose the gap. Do not claim that generating a file means you saw or heard it.

Check width on the original channels. Let people judge the music.
