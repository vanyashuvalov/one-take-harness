# Changelog

## 1.3.0 · 2026-12-30

- **MCP server that works from the first start.** Open the folder in Claude Code, Codex, Cursor or Gemini CLI and the agent gets instructions and tools for setup, references, study, sounds and a writing guide. It starts before anything is installed and can install One Take itself.
- **References without extra steps.** The agent names a style. One Take picks, downloads and studies the music itself, mostly from YouTube. An interrupted study goes on where it stopped.
- **Installation survives a bad connection.** A dropped download goes on where it stopped and is tried again.
- **Songs take far less disk space.** An export no longer leaves a gigabyte of separate parts behind.
- **The whole study in one answer.** Tempo, key, form of every part, notes and drum strokes as text, timbre, balance, pictures and audio arrive together. Files are named by reference: `melody-1.wav`, `bass-1.wav`, `notes-2.mid`.
- **Better references.** The search uses your words as they are. Recordings by the artist you name come first. Mixes longer than 20 minutes and tutorials no longer appear among the recordings, lessons start after the greeting and a study needs at least one recording.
- **Synths and basses next to the drums.** The sound search also finds playable instruments and returns a starter script with everything loaded. An 808 plays notes.
- **Unified `kit/prep.py` shell.** One linear workflow in the right musical order: `env` → `scan` → `study` → `palette` (sound selection now happens after reading the analysis). Prints sample `dur`/`tail` ms and ready-to-paste `s.shorten(...)` hints for long 808/kick tails.
- **Compacted `AGENTS.md`.** Reduced from 147 lines (17 KB) to 38 lines (3 KB) centered around `kit/prep.py`, removing duplicate legacy reference instructions.
- **Enforced study gate & status check.** Removed the `ONETAKE_SKIP_REF_GATE=1` bypass from `kit/session.py`. `Project.status()` now requires a valid `.study/reference_ready.json` (`recordings_analyzed + lessons_analyzed > 0` and existing report) before returning `complete`.
- **Longer analysis windows without errors.** Raised `MAX_WINDOW_SECONDS` from `60` to `240` seconds in `kit/reference/study.py` and `kit/reference/review.py`, clamping larger requests instead of failing. Tutorial contact sheets are capped at 12 evenly spaced frames.
- **Blind selection & resilience.** Added `refs.py pool`/`choose` (`--skip` fallback, default limit fixed from 24 to 20 clamped to catalog max), starter snippet output, silent `reference_checkpoint()` once ready, soft `s.scope()` note when no pack sounds are used, neutral prepare/study wording, retry resilience, and Homebrew `PATH` fallback (`/opt/homebrew/bin`, `/usr/local/bin`) for `ffmpeg`/`ffprobe`.
- **Temporary license policy removal.** Removed `kit/license_policy.py` and updated reference tests to reflect current checks.
- **Git hygiene.** `.gitignore` now ignores `.surge` symlinks as well as directories.

## Unreleased (earlier 1.3.0 work)

- **Reference Box.** Search recordings and lessons for the current brief. Open the analysis, charts and timed video frames together in one review.
- **Workflow C.** A researcher prepares the material and the producer studies it before writing. The project log tracks catalog results, analyzed passages and confirmed reviews separately.
- **Shorter guides.** The reference guide is less than half as long and says first what the agent does with the result.
- **References come with their notes.** A study now prints the notes of the passage as text: start, pitches and length, in seconds or in beats with `--bpm`. Bass, vocals and the other instruments come as separate lists, and the drums as kick, snare and hat strokes with their strength. Before, only a small picture and a MIDI file held them. Repeated notes no longer merge into one long note.
- **Sound plugins.** The agent checks whether ChatGPT Sound, Splice, ElevenLabs or Suno are connected and knows from `kit/PLUGINS.md` what to take from each. They supply hits and loops, the agent still writes the song. A whole generated track is made only when you ask for one.
- **Your answer is remembered.** The agent asks once before it spends credits, and `s.allow("Splice", said="...")` keeps the answer with the song. `box.add(file, service=..., prompt=...)` remembers where a sound came from.

## 1.2.1 · 2026-12-25

- **Shorter guides.** The Sound Box guide is a quarter of its former length, Session and Rack are shorter too, with one way to do each thing. Storage details, card reading and blind comparison moved to `kit/SOUND_STORE.md`.
- **Short path for small tasks:** no sketchbook, one reference recording instead of three and no lessons.
- **Shorter hits.** `s.shorten("kick", 300)` ends a hit sooner with a soft fade.
- **Loops.** `loop(path, bars=2)` plays a recorded loop or break in the song tempo. Rows choose the place in the recording, so repeating and chopping are ordinary notes.
- **Scope speaks up.** It says when a bass will vanish on small speakers and when a filter move cannot be heard.
- **One call to finish.** `s.export` runs the whole-song Scope itself if it is out of date and returns the table.
- **Fewer false drafts.** A sound whose card was printed when it was added no longer needs to be opened again before export.
- A search without a match points to publisher packs of recordings and loops. `p.pick` takes the end of a file path.
- A preset that plays a whole chord from one key says so when it is added.
- An audition skips a sound that cannot play the part and says why, instead of stopping.
- Sound search matches the words of names, categories and measured tags, with no synonyms. `box.words()` lists the words that exist, and a search names the ones it did not find.
- **Soft clipper on the master.** New songs end with the clipper from One Take Composer. Loud peaks bend instead of breaking up, quiet sound is untouched. `s.master.set(clip=False)` removes it. Songs you already have keep their sound.
- **Ready effects.** `eq`, `compress`, `limit`, `tape`, `chorus`, `phaser`, `crush` and `width` join `reverb`, `delay`, `saturate` and the filters. All of them are saved with the song.
- **Cleaner saturation.** `saturate` holds the level and no longer folds high harmonics back into the sound.
- **Loudness in every report.** Export and Scope show LUFS, and Scope shows how each part spreads over the frequency bands.
- **True pitch of low samples.** Cards measured bass notes 20 Hz coarsely. Now they give the exact frequency and the note of a steady 808.
- Export and Scope say how much the clipper takes and where. An effect that cannot be saved is reported when it is added.

## 1.2.0 · 2026-12-24

Songs now stay editable from one session to the next, and there is a sequencer where you can change them yourself.

### Micro sequencer
- Ask your agent to open the sequencer, or run `.venv/bin/python kit/ui.py`. It prints a link that opens the song in your browser.
- See every hit and note on the bar grid. Add, move and remove them with the mouse.
- Change level, pan, mute, solo and tempo. Try another sound in place before you keep it. Undo any step.

### Songs you can continue
- The whole song lives in `song.json` with its earlier revisions. The agent can pick it up in a new chat.
- Tell the agent what you like and it stays fixed until you say otherwise.
- Try variants side by side as branches, then choose one.
- An export is marked as a draft while checks are missing, and lists what is left. Exporting under the same name keeps the earlier file.

### More control over the arrangement
- Change a sound in selected bars only. The other bars stay identical.
- Copy, insert and cut bars. Transpose, add swing and change the tempo.
- Automate level, pan and filters. Duck one part under another.

### Easier for agents
- One guide with one call per task, for any agent that can run commands.
- A wrong call answers with the likely right one.
- Knowledge search accepts whole questions. Searches for 808s and percussion lead to matching kits.

### Full installs everything
- Stem separation now comes with Full (a 169 MB model), so reference studies can split a track into parts.
- YouTube references work without Node.js.

### Fixes
- Accents above full level now play at full velocity on Surge parts instead of failing.
- An effect that runs away is named with its part.
- Large temporary files are cleaned up.

### License
- The harness is now under [PolyForm Noncommercial 1.0.0](https://github.com/vanyashuvalov/one-take-harness/blob/main/LICENSE): free for noncommercial use. The Surge host stays under GPL-3.0.
- [Anyone, including companies, can sell the music they make with it](https://github.com/vanyashuvalov/one-take-harness/blob/main/MUSIC-PERMISSION.md).

### Update
In your project folder, run `git pull`, then `sh install.sh`. New install: [installation guide](https://github.com/vanyashuvalov/one-take-harness/blob/main/INSTALL.md).

Earlier versions: [GitHub releases](https://github.com/vanyashuvalov/one-take-harness/releases)
