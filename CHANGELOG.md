# Changelog

## 1.2.0 · 2026-12-24

Songs now stay editable from one session to the next, and there is a sequencer where you can change them yourself.

> **Codex:** since December 23, 2026 it refuses to write new music. The cause is on OpenAI's side ([issue](https://github.com/openai/codex/issues/70477)). We tested this version with Claude Haiku, Sonnet and Opus.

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
