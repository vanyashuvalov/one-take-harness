# Production pipeline

For new music follow these stages in order. Revisit decisions freely. Keep short evidence in the sketch. Disclose unavailable material or checks. Never invent a listening result.

## 1. Find a distinctive idea

Stay with the brief long enough to get curious about what lies beyond your first instinct. What in the user's words could lead somewhere unexpected? Let different possibilities unfold until you can imagine what a listener would actually hear. Which idea could make this piece unmistakable even without its title? Sketch that musical moment in a sentence. Leave room for discovery.

## 2. Research the brief before composing

**Search from the idea.** Build queries around what the user cares about and the musical moment you imagine. If the brief gives only a genre, take your cue from the sketch. Explore different angles as you seek recordings, techniques, instruments and packs. How might a musician describe creating that feeling? Where else might it happen? If results keep repeating, change the question or where you look.

- **Lineage.** Trace the relevant scene, era and producers. Compare a neighboring style. Identify what distinguishes the rhythm, bass, phrasing or sound in recordings.
- **Audio.** Start with every supplied reference. Reach at least three distinct recordings using permitted sources. Hear representative clips through [native audio](EAR.md#audio-input) when available. Keep a link or ID, timestamp and interaction between parts for each. Compare a repeat or transition. For reconstructions use [pitch comparison](reference/tools.md) before scoring and on the aligned draft. Check octaves, source tuning and competing voices.
- **Technique.** Seek practical demonstrations on YouTube, TikTok or producer channels. Use the [video tool](reference/tools.md#practical-evidence) on supplied tutorials first. Check relevant passages with audio and frames where accessible. Distinguish watching, listening and reading.
- **Make it yours.** In a revealing [passage](reference/README.md), trace what the musicians do and what it makes you expect next. What else could create that effect in your piece? Follow a less obvious possibility until you can describe how it would sound and develop. Let the discovery change the original idea if it leads somewhere better.
- **Sources.** Describe the playing gesture and tone. When the sound depends on a scene or instrument, search the web directly for relevant kits or recordings before committing. Open a promising publisher page and inspect the material. Use `s.box.packs` and `s.box.pack` to browse, `s.box.find` and `s.box.pick` for individual hits and instruments. One kit across many results or a blocked download calls for another source. Respect fixed user sources. Use public terms and verify rights and credits. Reference access alone grants no sampling rights.

## 3. Play and compare

What else could these same sounds play? While the first phrase is fresh, feel free to try a genuinely different musical idea on the same instruments. `alt = s.branch()` copies the score. For an existing phrase, `alt.bar(i).remove(parts, bars=n)` clears just those parts in the copy. Play into `alt.bar(i)` as usual. Pass `[x.preview(bar=i, bars=n)["file"] for x in (s, alt)]` to `hear`. Follow whichever idea draws you in.

Use [Session](SESSION.md). For pitched parts including bass, favor sampled one-shots or multisamples. Use synthesis or a hybrid when it suits the sound. Design percussion freely. A hit or melody can use one source or several independent layers. Choose direct playing, reusable phrases or both. Before writing a helper, check the tool guide for the operation.

Imagine how the instrument should behave in this phrase. Compare character, articulation and movement against the surrounding parts. Consider how repetition, pitch changes, layering or processing might change what you like about a sound.

Compare the defining part against the same backing. Include a different bank or independent recording when available. For exposed or repeating percussion, compare an independent recording in the actual groove, even when designing your own hits. Hear fast repeats. If blocked, say what you tried. For fixed sources compare performances. Use [Sound Box](SOUND_BOX.md) and the hear helper for candidate audio, full cards and Scope images of every one-shot kept, including custom hits. Use `s.listen` for the rest of the rack. Note the audible difference or the blocker. Verify originals and flag previews.

## 4. Compose and explore

Give the parts time to take shape together. Explore while the music is open. Keep a first take that works. You can try another direction with `s.branch()` and `desk.previews` whenever you have an idea worth playing.

Use `s.arrangement()` to see how parts meet across a transition or return. Listen where it helps you play. No artistic review loop or revision quota is required.

## 5. Verify and deliver

**Required Scope check.** Run `s.scope(*s.strips, bar=i, bars=n)` for the mix and all instruments together. Pass selected names to focus on a subset. Inspect external processing with `scope.inspect_audio`. Check timing, unintended overlaps and tuning. If you fix a technical issue, verify that fix.

Export and decode the deliverable. Check duration, channels, peaks and ending. When available, use native audio for references and the decoded delivery, including transitions and the tail. Retry shorter excerpts if needed. Report relevant limitations and credits. Measurements describe the signal. Musical judgment belongs to listeners.
