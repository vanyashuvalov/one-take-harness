# Production pipeline

For new music follow these stages in order. Revisit decisions freely. Keep short evidence in the sketch. Disclose unavailable material or checks. Never invent a listening result.

## 1. Open the brief

Read [Musical taste](TASTE.md). What about the request makes you curious? Keep the user's choices intact. Leave room to discover the piece as you play.

## 2. Research the brief before composing

- **Lineage.** Trace the relevant scene, era and producers. Compare a neighboring style. Identify what distinguishes the rhythm, bass, phrasing or sound in recordings.
- **Audio.** Start with every supplied reference. Reach at least three distinct recordings using permitted sources. Hear representative clips through [native audio](EAR.md#audio-input) when available. Keep a link or ID, timestamp and interaction between parts for each. Compare a repeat or transition. For reconstructions use [pitch comparison](reference/tools.md) before scoring and on the aligned draft. Check octaves, source tuning and competing voices.
- **Technique.** Seek practical demonstrations on YouTube, TikTok or producer channels. Use the [video tool](reference/tools.md#practical-evidence) on supplied tutorials first. Check relevant passages with audio and frames where accessible. Distinguish watching, listening and reading.
- **Sources.** Explore sounds for the gesture you imagine. A recording can suggest a new gesture too. When the sound depends on a scene or instrument, search the web directly for relevant kits or recordings before committing. Open a promising publisher page and inspect the material. Use `box.packs` and `box.pack` to browse, `box.find` and `box.pick` for individual hits and instruments. One kit across many results or a blocked download calls for another source. Respect fixed user sources. Use public terms and verify rights and credits. Reference access alone grants no sampling rights.

## 3. Play and compare

Give yourself room to improvise in [Session](SESSION.md). Try genuinely different musical ideas in sound before settling on a direction. What does the recording make you want to play? Let its attack, movement or decay reshape a phrase if the result excites you. Keep the take you want to build on. Leave the sketches playable so you can come back to them.

For pitched parts including bass, favor sampled one-shots or multisamples. Use synthesis or a hybrid when it suits the sound. Design percussion freely. A hit or melody can use one source or several independent layers. Choose direct playing, reusable phrases or both. Before writing a helper, check the tool guide for the operation.

Imagine how the instrument should behave in this phrase. Compare character, articulation and movement against the surrounding parts. Consider how repetition, pitch changes, layering or processing might change what you like about a sound.

Compare the defining part against the same backing. Include a different bank or independent recording when available. For exposed or repeating percussion, compare an independent recording in the actual groove, even when designing your own hits. Hear fast repeats. If blocked, say what you tried. For fixed sources compare performances. Use [Sound Box](SOUND_BOX.md) and the hear helper for candidate audio, full cards and Scope images of every one-shot kept, including custom hits. Use `s.listen` for the rest of the rack. Note the audible difference or the blocker. Verify originals and flag previews.

## 4. Compose and explore

Treat the first arrangement as a draft. Before polishing the mix, revisit the music. What makes the parts compelling together? Where could the idea go further? Explore promising alternatives and keep the original wherever it works best.

Inspect `s.arrangement()` across a transition or return. Hear the draft. Use `s.branch()` and `desk.previews` if comparing arrangements helps. Check changes in context.

## 5. Verify and deliver

**Required Scope check.** Run `s.scope(*s.strips, bar=i, bars=n)` for the mix and all instruments together. Pass selected names to focus on a subset. Inspect external processing with `scope.inspect_audio`. Check timing, unintended overlaps and tuning. Recheck affected parts after edits.

Export and decode the deliverable. Check duration, channels, peaks and ending. Use native audio when available for references, drafts and decoded delivery including transitions and tail. Retry shorter excerpts if needed. Report relevant limitations and credits. Measurements describe the signal. Musical judgment belongs to listeners.
