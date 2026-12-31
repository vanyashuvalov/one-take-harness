# One Take MCP server

Opens the references and sounds of One Take to an agent as six tools. The agent writes the music itself in Python with `Session`.

| Tool | Answer |
|---|---|
| `setup` | What is installed |
| `install` | Installs the rest, once |
| `allow_downloads` | Keeps your answer to the question about downloads |
| `study_references` | Finds, downloads and studies references by itself. The whole study at once: tempo, key, form of every part, notes and drum strokes as text, timbre, balance, pictures and audio, with the stems and MIDI as `reference-1.wav`, `melody-1.wav`, `bass-1.wav`, `drums-1.wav`, `notes-1.mid`. A second recording gets the number 2 |
| `find_sounds` | Drum packs, synths and instruments, then a starter script with the chosen ones |
| `guide` | How to write with `Session` |

## Connect

**In this folder** there is nothing to do. Claude Code, Codex, Cursor and Gemini CLI read the settings that come with the repository and ask once whether you trust them. For `codex exec` add `--trust` once.

**In any other folder** add the server by its full path:

```sh
claude mcp add --scope user one-take -- sh "$PWD/mcp/start.sh"
```

```sh
codex mcp add one-take -- sh "$PWD/mcp/start.sh"
```

Other clients take the command `sh` with one argument, the full path of `mcp/start.sh`.

The server needs only Python 3 to start. If One Take is not installed yet, `install` does it.

## Good to know

- A study takes one to three minutes. After 45 seconds the tool answers "Still working", and the same call again returns the result. `ONE_TAKE_WAIT` changes the 45 seconds.
- Work goes on if the client closes the server.
- Audio is attached for clients that support it. `ONE_TAKE_AUDIO=0` turns it off. The files stay available either way.
- Chosen recordings and lessons are downloaded from their public pages and analyzed on your computer. Everything stays in the song folder.

## Your permission to download

One Take finds, downloads and analyzes references itself. The agent asks you once in the chat whether it may, and your answer is kept in your own words in `.consent.json` in this folder. Tell the agent to withdraw it, or delete the file.
