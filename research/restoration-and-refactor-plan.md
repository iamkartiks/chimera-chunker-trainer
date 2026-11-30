# Current storage, restoration and proposed work

**Implementation update:** This document records the prior architecture and
plan. CLI/store DCC-aware paths now use original bytes, manifest order is
validated, and existing chunk contents are checked. See [CAS and ML research](cas-ml-research.md)
for the current state and remaining limitations.

## Raw chunk storage today

The existing [builder](../dcc_chunker/builder.py) and
[store](../dcc_chunker/store.py) support a raw-byte prototype:

```text
Original file
    -> raw CDC chunk offsets + BLAKE3 hashes
    -> write each chunk under its hash
    -> manifest: ordered hashes, offsets, sizes, original size + BLAKE3
    -> on ingest, reconstruct an additional full file
```

For restoration, the manifest's chunk list is traversed in list order. Each
chunk is read from the chunk store and verified against its BLAKE3 hash, written
to a temporary file in the destination directory, then the total byte count and
whole-file hash are checked. The temporary file replaces the destination after
the checks pass. Manifest offsets are recorded but the reintegrator appends in
list order; it does not use offsets to position bytes or validate coverage.
Without the referenced chunks a manifest cannot restore its file. An explicit
sequence of hashes without a manifest only gets whole-file validation if a
caller supplies the expected whole hash and size.

This is useful scaffolding, not yet a production store. Ingest writes chunks and
the manifest before reconstruction succeeds, so failures can leave artifacts.
Existing chunk files are not checked when skipped during write. Ingest also
materializes a full rebuilt file, which must count in disk usage if retained.
Atomic replace of the output is not the same as a durable transaction or a
replicated, crash-safe multi-file store.

## DCC-aware storage today

`chunk_dcc_file()` first transforms the input and returns offsets and hashes
for the transformed stream. The CLI and `DeduplicatedStore.ingest_file()` then
use those offsets and hashes to read the **original** file. When the transform
changes the bytes, chunk verification or whole-file checks can fail. Maya
normalization can also discard content and is not inherently reversible.
These paths do not provide a reliable exact-original DCC archive today. See
[findings](findings.md); use the raw path for the existing raw round trip.

## Blender research restoration today

The Blender frame experiments are independent scripts, not the store above.
They read the base and target, generate candidate data into temporary files,
apply patches immediately, concatenate the resulting original compressed
frames and exact seek table, and compare the result to the original target
using SHA-256. They report candidate sizes and delete temporary data. They do
not write a persistent archive, manifest, or a general restore command.

For the new reversible-header test:

```text
base -> decode -------------------------┐
target -> decode -> replace selected    │
    header IDs with aligned base IDs    │
    + save exact target IDs in sidecar  │
                                        ▼
             decoded delta + sidecar -> exact decoded target
                                        │
          re-encode each changed frame  │
          + per-frame correction -------┘
                     -> exact compressed frames + original table
                     -> compare complete original target bytes
```

This experiment is deliberately conservative: it normalizes only aligned
header fields, not pointers inside payloads, and never treats its intermediate
stream as a valid scene. Sidecar entries contain exact byte offsets and original
values. It verifies decoded bytes and the entire original compressed target.
It is not a proposed on-disk compatibility guarantee. Restoration depends on
the exact recompression intermediate used to create each correction, so a
future persistent design must record the codec, verify it, and have a fallback.

## Reversible test results

`research/blender_reversible_headers.py` tested two Bike pairs. These figures
count the decoded delta, compressed sidecar, original target seek table and
compressed-frame correction or raw fallback. They exclude base, manifests,
indexes, disk allocation and processing cost.

| Bike pair | Replaced header fields | Decoded patch | Compressed sidecar | Corrections/raw frames | Total added | Target size | Exact original restored |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| No-op save | 94,318 | 744,626 B | 339,738 B | 5,329,971 B | 6,414,536 B | 5,982,615 B | Yes |
| Small animation edit | 98,820 | 787,907 B | 351,904 B | 5,333,471 B | 6,473,483 B | 5,982,439 B | Yes |

The 201-byte target seek table accounts for the remaining bytes in each total.
The full candidate is 7.22% and 8.21% larger than storing the respective
original target. For no-op, normalizing reduced the decoded patch relative to
the previously measured 943,816 B, but the normalized patch plus sidecar is
1,084,364 B before any compressed-byte correction. This is a **negative
result**, not a recommended algorithm. Per-frame original-compression
corrections dominate. Choose a raw/full-file fallback instead of expanding data.

Reproduce with Python 3.11, BLAKE3, zstd CLI and the local Git-ignored samples:

```sh
python3 research/blender_reversible_headers.py \
  data/blender_public_bike_v1/resave_base.blend \
  data/blender_public_bike_v1/resave_target.blend
```

## Proposed module boundaries

The repository currently has raw CDC, DCC canonicalization, forced cuts,
storage, frame experiments and ML rule tooling with overlapping terminology.
Keep these responsibilities separate while preserving existing APIs until a
migration is tested:

```text
formats/       format detection; read-only Maya/Blender/USD inspection
chunking/      fixed blocks; Gear/CDC; optional boundary policies
codecs/        exact-frame reuse, zstd deltas, reversible transforms
storage/       object store, manifests, dependency graph, transactional ingest
restore/       resolve and verify dependencies; decode; atomic output
benchmarks/    corpus, baselines, accounting, timing and reproducibility
experiments/   prototypes and ML rule research, not production dependencies
```

The format modules should describe actual source bytes and capabilities; a
transform must declare whether and how it is reversed. A manifest should be
versioned, identify original whole-file hash and size, ordered components,
component hash algorithms and sizes, recipe and base IDs, codec versions,
seek-table bytes, required sidecars and dependency graph. Define a migration
for current manifests rather than silently changing their interpretation.

## Staged plan

1. Establish and test a byte-identical restore contract for raw files, with
   negative tests for missing/corrupt chunks, partial writes, existing output,
   repeated chunks and invalid manifests. Document exact atomicity limits.
2. Segregate modules behind compatible APIs; inventory callers, keep behavior
   unchanged, then move experiments away from the production path. Only remove
   code or data after confirming its role and preserving reproduction inputs.
3. Design and implement a versioned experimental archive with explicit base
   references, codec requirements and whole-file verification. Make writes
   transactional and select verified full-file fallback when a candidate fails
   or costs more, including metadata. Design recovery and base retention.
4. Extend corpus with real sequential artist saves, no-op saves and more DCC
   formats, multiple Blender/codec versions and platforms. Compare robust
   general-purpose baselines under the same accounting and constraints.
5. Investigate reversible format transforms, shifted-frame matching and codec
   reproducibility as ablations. Measure storage including first version,
   metadata, index and actual allocation; measure ingest/restore time, memory,
   failures and long histories. A 69% value from one scene is not a uniform
   target or evidence that the algorithm should yield the same value elsewhere.
6. Evaluate the most defensible research question against prior work and write
   results—including negative results—only after reproducibility and dataset
   permissions are established.
