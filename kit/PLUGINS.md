# Sound plugins

Optional. Use only tools already connected to you. Search your tools once for these names. Never browse plugin stores or ask the listener to install one.

| Plugin | Tool names | Take from it | Limits |
|---|---|---|---|
| ChatGPT Sound | `audiogen`, `generate_audio` | hits, loops, textures, speech | Up to 180 s. No singing, no named artists. For a loop write "ends exactly where it began, no fade" |
| Splice | `describe_a_sound`, `download_asset` | recorded loops and hits | Search is free, a new download costs a credit. Never share the sounds alone or feed them to an AI model |
| ElevenLabs | `elevenlabs`, `sfx` | hits, textures, speech, loops with `loop` on | 0.5–30 s, costs credits. No cloned voices |
| Suno | `suno` | loops and hits from Sounds, stems and MIDI of the listener's songs | Costs credits |

Any other sound tool follows the same rules:

1. You write the song. A plugin gives one sound for one part. Look in `box.find` and `box.packs` first, they are free.
2. A whole track only when the listener asks for a generated one. Say that its notes cannot be edited.
3. Ask once before generating or spending: what for, and the price if known. Note the answer: `s.allow("Splice", said="yes, up to five sounds")` or `s.allow("Suno", False, said="no")`. A plugin the listener named is already allowed.
4. Send only a description of the sound, never the listener's files or lyrics without a yes.
5. If it is missing or fails, say so in one sentence and use local sounds. Do not send the same job twice.

```python
path = box.add("keys.wav", service="ElevenLabs", prompt="dry Rhodes loop, 92 BPM, D minor")
s.add("keys", loop(path, bars=2))    # a hit: s.add("stab", path, align=True)
```

A loop lasts `bars * 240 / bpm` seconds in 4/4: ask for exactly that, with tempo, key and one instrument. Generators miss both, so trust what `loop` prints and correct with `bpm=`, `start=`, `semitones=`.
