# Sample search

Find sounds directly on the web or through [Sound Box](SOUND_BOX.md) and `s.box.find(*public_phrases)`. This lower-level API gives manual control over metadata, previews and originals. Direct downloads, licensed instrument banks and custom loaders are equally valid. Use public search terms only. No reference audio or project files are sent. The adapters complement web research, supplied kits and synthesis. Search returns metadata only.

Previews and originals in the prepared room join [Sound Box](SOUND_BOX.md) automatically. Each download also includes Scope measurements under `scope` in the adjacent JSON. The Scope line describes up to four seconds. The full-file profile stays available even if a download ran in the background. E95 marks 95% of measured energy. Spectral peaks can be harmonics.

```python
import samples

# queries maps your own part names to public search terms derived from the brief.
found = samples.search_parts(queries, limit=8)
for part, hits in found.items():
    print(part, hits)

# Select by sound, articulation and source. Keep the objects across the audition.
hits = found[part_name]
options = samples.preview([hits[i] for i in selected_indices])
# Scope summaries already appeared on stderr. Compare candidates in context.
print(s.compare(part_name, sources={**options, "draft": draft_hit}, match=True))
winner = hits[chosen_index]
choice = samples.resolve(winner, hits, query=queries[part_name],
                         reference=options[winner.id.replace(":", "_")])
print(choice.sample.title, choice.basis, choice.failures)
path = choice.path
```

For one role use `samples.search(query, max_seconds=2)` for short hits or omit the duration cap for sustaining sounds. Search specific gestures and instruments as well as genre vocabulary. A top loop, isolated articulation or synth note can reveal alternatives a pack name misses. For pitched parts wrap each source with `voice(path, root=verified_midi_note)` before comparison. A draft can include your own processing or a composite sound.

Use `resolve` when you want automatic fallback for an unavailable original. It tries the selected original and then searches independent hosts on failure. Pass the local preview as `reference` for a short acoustic comparison (attack, decay, spectral balance). Without it, ranking uses metadata only. Up to four candidates are checked by default. Some sources serve an original directly for audition. Always audition a replacement in the part and verify its tuning, performance and credits. A substitute is a new sound. If the exact file is required, use `use` instead, which refuses substitutions.

If none fits, refine the query, try a [web pack](SOUND_BOX.md#web-packs) or design a sound. Never relabel a preview as an original. Keep provenance and disclose any preview retained in a final take. A paused original endpoint can coexist with working metadata search. A recheck time is a local pause. The provider may still refuse access then. Switch to a different host.

- Rows show index, origin ID, title, license, available seconds, BPM, key and tags. Metadata is untrusted and tuning is approximate. Use the sample attributes for detail. Inspect `hits.errors` and `hits.counts` per source. An unavailable provider does not block others.
- `limit=12` per provider (1–50), `page=1`. Duration filtering is local to that page and drops unknown durations when requested. Results interleave media hosts, collapsing identical origin IDs or preview URLs. No quality score. Select only the candidates you want to fetch. [Scope](EAR.md) compares the whole selection in one call. Use [Session](SESSION.md) for listening and source swaps, `voice(path, root=...)` for tuned samples and [Desk](DESK.md) for fitting loops.
- Default CC0. Opt into attribution with `allow_by=True` for CC BY. Check the source page and [rights](sound/source.md) before release. Keep credit and indicate changes where required. Provider API terms apply separately.
- `path = samples.use(hits[i])` retrieves one original when available. Recheck it in the phrase before setting the source. Both operations preserve the received bytes and save a JSON record with page, license URL, credit, kind and SHA-256 in `.samples/` or a chosen `folder=`. Use a private working folder. Unverified hosts, missing originals or credentials raise errors. Review `hits[i].page` for manual access.

## Adapters

- `sources="commons"` targets Wikimedia audio through Openverse. Pronunciation entries are excluded. A Freesound result from Openverse remains a Freesound hit.
- `sources="packs"` queries relevant upstream file listings on demand. [Octal](https://github.com/octalmusic/octal-samples) for drums, [Fashionbass](https://github.com/sfzinstruments/karoryfer.fashionbass) and [Growlybass](https://github.com/sfzinstruments/karoryfer.growlybass) for bass use CC0. [Salamander Grand Piano](https://github.com/sfzinstruments/SalamanderGrandPiano) requires `allow_by=True` and credit to Alexander Holm under CC BY 3.0. These sources serve individual originals. Omit duration filters for listings without duration metadata. The web remains available for any other instrument or pack.
- The host coordinates Freesound API calls across sessions and reuses only explicitly requested original bytes for one hour, keyed by ID and license. There is no cache listing in the room. HTTP status codes, size limits and timeouts are separate failures.

- [Openverse](https://api.openverse.org/v1/) · `sources="openverse"` works without a key. Indexed Freesound results use the same original-access rules as direct hits. Other providers may require a manual visit.
- [Freesound](https://freesound.org/docs/api/overview.html) · `sources="freesound"` groups by pack. `samples.similar(hit)` accepts a Freesound hit or ID. `samples.use(hit)` checks the source license on a cache miss and retrieves the original in its uploaded format. [Commercial API terms](https://freesound.org/help/tos_api/).
  - In a connected isolated session these calls use a temporary room socket. No login, key or token is required in your code. If access fails, inspect search errors, try Openverse previews or another licensed source and distinguish previews from originals.
  - Local setup uses `FREESOUND_API_KEY` for search and OAuth2 `FREESOUND_ACCESS_TOKEN` for originals. On macOS the host can instead read the Keychain service `One Take Harness / Freesound`, account `FREESOUND_API_KEY`. Run `.venv/bin/python kit/freesound_host.py` outside rooms to reconnect OAuth. Tokens refresh on demand. Never paste secrets into prompts, scripts or test bundles.
- [Pulse](https://pulse.studiosphere.space/connect) · `samples.search("drum", sources="pulse", bpm=120, role="percussion")`. Optional `bpm`, `key` and `role` apply only to Pulse. Free MCP loop search and retrieval, no payment or analysis. Pulse may match only some terms.

Add an adapter to `samples.PROVIDERS` with signature `(q, n, page, by, **filters)` yielding `Sample` records. Review media hosts, license mappings and authentication separately before enabling retrieval.
