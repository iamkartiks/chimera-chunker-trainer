# Current repository findings

**Update:** The byte-domain bug described below was observed in the initial
audit. CLI and store DCC-aware paths now use original-byte boundaries; the
legacy `chunk_dcc_file()` remains a transformed-byte analysis API. New CAS and
restore checks are documented in [the implementation update](cas-ml-research.md).
Other limitations listed here may still apply.

## What exists

The checked-out tree has 38 tracked files, no checked-in scene corpus and is
about 560 KiB including Git metadata in this environment. `dcc_chunker/` is the
runtime: Maya and Blender preprocessing, chunking, storage and rebuilding.
`ml/` is a separate, optional Maya rule-generation experiment; it is not on
the ordinary runtime path. The tests are small fixtures. There is no evidence
here that deleting Blender or ML would improve Maya's algorithm. Defer removal
until deciding whether those capabilities are wanted; no files were deleted.

The design reads a file, sometimes transforms it, finds boundaries, hashes
chunks with BLAKE3, and stores chunks under their hashes. The default raw CDC
configuration targets a nominal 1 MiB with a 256 KiB minimum and 4 MiB
maximum. The implementation describes itself as FastCDC-like; it is not a
claim of a faithful or equally fast implementation of the paper. Its forced
cuts take precedence over a content cut anywhere in the current window, even
below the minimum. Many anchors can therefore generate many tiny files and
the loop repeatedly scans the anchor set.

## Correctness findings

* **DCC-aware ingest mixes two byte streams.** `chunk_dcc_file` returns hashes
  and offsets for canonical bytes, while `DeduplicatedStore.ingest_file` and
  the CLI's `chunk --dcc` pass the original bytes to `write_chunks` and make
  the whole-file manifest from the original. When preprocessing changes the
  bytes, chunk verification can fail. The synthetic experiment reproduces
  `ChunkCorruptedError`. Failed ingest can leave chunks and a manifest behind.
* **Canonicalization is not lossless.** Maya preprocessing changes UUIDs,
  `requires maya`, `fileInfo`, newlines, certain scripts and, by default,
  certain plug-in payloads. Those bytes cannot be recovered from the canonical
  output alone. In particular, assuming UUIDs or plug-in content are harmless
  save noise is unsafe. Optional float quantization also changes values. The
  code defaults `CHIMERA_MA_PLUGIN_PAYLOAD_NORMALIZE` to `1`, despite the README
  describing it as optional. Whether a modified scene still opens or preserves
  behavior has not been established.
* **DCC comparison mixes units.** `compare_files` calculates shared bytes on
  the canonical stream but divides by the original file size. For compressed
  Blender input, the numerator can exceed the denominator, so the result can
  exceed 100%. It is an overlap estimate, not physical storage saved.
* **Storage accounting needs work.** Per-entity directories can physically
  contain identical chunks, but global `get_stats` counts each hash only once.
  It also excludes manifests, directory metadata and the reconstructed full
  files written by ingest. Pre-checking each chunk before any are written can
  count repeated new chunks more than once. Actual allocation depends on the
  filesystem and storage layout.

The architecture document's 88.6% Maya and 84.3% Blender figures have no
corresponding corpus, scripts, versions or raw results in this checkout. Treat
them as historical, unverified snapshots, not evidence of lossless savings.

`python3.11 -m pytest -q` produced **50 passed, 3 skipped** here. The optional
`zstandard` Python package and Maya/Blender executables were unavailable, so
this does not establish compressed Blender or DCC application round trips.

## Priority for the next implementation phase

1. Define byte-identical reconstruction of the original as the default contract,
   and separate any semantic analysis from bytes used for storage.
2. Correct byte-domain handling and accounting, with regression cases for
   changed metadata, repeated chunks, compressed inputs and failed ingest.
3. Compare raw chunking, raw semantic boundaries and lossless deltas on real
   artist versions, including overhead and verified restore.
4. Only then choose and tune a hybrid approach. Consider a reversible sidecar
   for any normalization, including exact original encoding and compression;
   estimate sidecar size before assuming it helps.
