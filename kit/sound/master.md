# Mastering and file checks

Read the destination, format and platform requirements from the brief. Keep an uncompressed source. A finished mix may need only export.

**Scope.** Fix isolated peaks in the part or with automation. Try broad correction for a persistent imbalance. Compare with the original after gain compensation.

**Dynamics.** Check the deepest and longest gain reduction, attack preservation, sustained bass and space. Keep compression, clipping or limiting only where it helps the intended result. A new song already has a [soft clipper](../RACK.md#playback-and-master). Set how hard it works with `s.master.set(gain_db=...)` or remove it with `clip=False`.

| Question | Measurement |
|---|---|
| Overall level | Gated integrated LUFS. A single value misses section contrast |
| Changes in density | Short-term over 3 s and momentary over 400 ms. Compare with the form |
| Intersample overload | True peak in dBTP estimates reconstructed peaks. Sample peaks can be lower. Measure again after resampling and decoding |
| Final file | `ffmpeg -hide_banner -nostats -i master.wav -af ebur128=peak=true:framelog=verbose -f null -` reports a summary. Remove `:framelog=verbose` for time history |

Use separate internal comparison copies. For target T and ceiling C, take the minimum of T and every `LUFS_i + C - TP_i`. Apply the difference between that shared target and each track's LUFS as gain in dB. Remeasure. This cannot match silence. `studio.compare` and `studio.audition` use sample peaks. Check true peak separately for delivery. Playback normalization sets no artistic target. Deliver an original author MP3 byte-for-byte when requested.

**Final check.** Keep intermediates in float. Account for existing dither when reducing integer PCM bit depth. Decode the deliverable. Check duration, channels, peaks, opening, fade and unintended silence. With [audio input](../EAR.md), check seams and compression artifacts.

[ITU-R BS.1770-5](https://www.itu.int/rec/R-REC-BS.1770-5-202311-I/en) · [EBU Tech 3341](https://tech.ebu.ch/publications/tech3341) · [FFmpeg ebur128](https://ffmpeg.org/ffmpeg-filters.html#ebur128-1) · [Spotify](https://support.spotify.com/us/artists/article/loudness-normalization/) · [Apple Digital Masters](https://www.apple.com/apple-music/apple-digital-masters/docs/apple-digital-masters.pdf)
