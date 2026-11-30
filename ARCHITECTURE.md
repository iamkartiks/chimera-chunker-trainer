# Chimera Chunker Architecture

This document describes the current Maya ASCII and Blender chunking paths. The
project is experimental and should be validated against representative assets
before production use.

**Current storage update:** CLI/store DCC-aware chunking now uses original-byte
boundaries from `dcc_boundaries.py` (Maya lines, seekable Blender frames or raw
Blender blocks), falling back to raw CDC. `chunk_dcc_file()` and the
canonicalization diagrams below describe the separate legacy analysis path;
they must not be used as a recipe for exact-original storage. See
[storage contract](research/restoration-and-refactor-plan.md) for remaining work.

## 1. Goal

Versioned DCC files often contain a mixture of:

- meaningful scene changes;
- save-time metadata;
- process-specific values;
- shifted byte offsets.

Fixed-size block deduplication only reuses blocks that remain byte-identical and
aligned. Chimera attempts to create more stable content by canonicalizing known
volatility and cutting at format-aware boundaries.

## 2. Runtime pipeline

```text
┌───────────────────────────┐
│ Input: .ma or .blend file │
└─────────────┬─────────────┘
              │
              ▼
┌───────────────────────────┐
│ Registry                  │
│ Select canonicalizer      │
└─────────────┬─────────────┘
              │
              ▼
┌───────────────────────────┐
│ Canonicalization          │
│ Maya: text normalization  │
│ Blender: decompression    │
└─────────────┬─────────────┘
              │
              ▼
┌───────────────────────────┐
│ Semantic anchors          │
│ Maya lines / Blender      │
│ BHead block boundaries    │
└─────────────┬─────────────┘
              │
              ▼
┌───────────────────────────┐
│ FastCDC                   │
│ forced cuts + gear hash   │
└─────────────┬─────────────┘
              │
              ▼
┌───────────────────────────┐
│ Chunk metadata            │
│ offset, size, BLAKE3 hash │
└───────────────────────────┘
```

The entry point is `chunk_dcc_file()` in `dcc_chunker/chunking.py`.

## 3. Core chunking

`iter_chunks()` reads at most `max` bytes into memory for each chunking window.
`_find_cut()` selects the next boundary in this order:

1. use the earliest semantic forced cut in the window;
2. do not use a gear-hash cut before `min`;
3. apply a stricter mask in the early search range;
4. apply the normal mask in the later search range;
5. fall back to the end of the current buffer.

Each emitted byte range is hashed with BLAKE3:

```text
H(i) = (H(i - 1) << 1) + GearTable[byte(i)]

cut when:
H(i) AND mask = 0
```

Default chunk sizes are:

- minimum: 256 KiB;
- average target: 1 MiB;
- maximum: 4 MiB.

Semantic cuts intentionally override the minimum size.

## 4. Maya ASCII path

`dcc_chunker/maya/canonicalize.py` decodes the input as text and applies a
line-oriented state machine.

Current transformations include:

- newline and BOM normalization;
- normalization of selected volatile `fileInfo` values;
- normalization of generated UUIDs;
- filtering selected workspace metadata;
- normalization of selected script-node and plug-in payloads;
- optional numeric quantization.

The same module extracts deterministic byte offsets around known heavy or
structurally useful Maya statements. `chunk_dcc_file()` can also load validated
regex patterns from `ruleset.json` and add matching line offsets as forced cuts.

```text
┌──────────────┐
│ Raw .ma text │
└──────┬───────┘
       ▼
┌──────────────────────┐
│ Normalize line data  │
└──────┬───────────────┘
       ▼
┌──────────────────────┐
│ Built-in anchors     │
│ + ruleset regex cuts │
└──────┬───────────────┘
       ▼
┌──────────────────────┐
│ FastCDC + BLAKE3     │
└──────────────────────┘
```

Maya binary (`.mb`) is not supported.

## 5. Blender path

`dcc_chunker/blender/canonicalize.py` first unwraps supported GZip or
multi-frame Zstandard data. It then identifies the file ABI and walks:

- legacy BHead records; or
- file-format 17 LargeBHead records.

Block boundaries are grouped into semantic chunk anchors. The `TEST` preview
block receives start and end anchors so preview changes remain isolated.

`dcc_chunker/blender/sdna.py` parses the embedded SDNA schema for the
experimental pointer-renumbering path. Pointer renumbering is disabled by
default and requires broader Blender compatibility validation.

## 6. Storage and reconstruction

`dcc_chunker/builder.py` provides three main operations:

1. `write_chunks()` stores payloads by content hash;
2. `create_manifest()` records ordered chunk metadata and the whole-file hash;
3. `reintegrate_manifest()` fetches chunks, verifies hashes, and writes the
   reconstructed file atomically.

```text
                    ┌────────────────────┐
                    │ BLAKE3 chunk store │
                    └─────────┬──────────┘
                              │
┌────────────────┐            │
│ Version        │     ┌──────▼───────┐
│ manifest       │────▶│ Reintegrator │
└────────────────┘     └──────┬───────┘
                              ▼
                    ┌──────────────────┐
                    │ Rebuilt DCC file │
                    └──────────────────┘
```

A shared chunk is a shared dependency. Production deployments therefore need
replication, integrity scrubbing, backups, and tested recovery procedures.

## 7. Offline Maya rule compiler

The optional ML pipeline analyzes Maya version pairs and proposes additional
regex boundaries. It is not part of runtime chunking:

```text
pairs.json
    │
    ▼
mine anomalies → derive labels → sanitize data → train locally
                                                    │
                                                    ▼
                                  propose rules → sandbox validation
                                                    │
                                                    ▼
                                             ruleset.json
```

Only deterministic rules that pass validation are merged into the runtime
ruleset. The model is not deployed with the chunker.

## 8. Benchmark snapshot

These results are asset-specific and should not be treated as general
performance guarantees. The input assets, scripts and raw measurements are
not present in this checkout, so the figures are historical and unverified.
They do not establish byte-identical restoration or physical storage savings;
see [the research baseline](research/experiments.md).

| Asset type | File size | Raw block dedup | Raw FastCDC | Canonicalized | Canonicalized + anchors |
|---|---:|---:|---:|---:|---:|
| Maya rig (`.ma`) | 240 MB | 1.8% | 12.4% | 68.2% | 88.6% |
| Blender asset (`.blend`) | 35 MB | 0.0% | 0.4% | 84.1% | 84.3% |

For meaningful evaluation, benchmark multiple sequential versions from your own
pipeline and record ingest time, rebuild time, chunk count, reused bytes, and
successful DCC round trips.

## 9. Known limitations

- Results vary significantly between assets.
- DCC-aware canonicalization changes bytes intentionally.
- Round-trip validity must be checked in Maya or Blender.
- Blender pointer rewriting remains experimental.
- The local store is a reference implementation, not a replicated production
  storage service.
