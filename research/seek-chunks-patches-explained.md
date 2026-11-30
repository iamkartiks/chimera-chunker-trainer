# Seek tables, boundaries, hashes and reversible patches

This guide describes the research prototype, not a production storage format.
For the visual explanation, open [the motion walkthrough](dedup-workflow-demo.html)
or [the rendered video](chimera_video/output/chimera-explained.mp4), if present.

## 1. Seek tables

Some compressed `.blend` files consist of Zstandard frames followed by a
seek table. Each independently compressed frame expands into a segment of the
serialized Blender file. The seek table records compressed and uncompressed
sizes in order, allowing readers to derive offsets and locate a frame without
decompressing every preceding frame. This is a compressed-file index, not a
list of animation timeline frames or objects. The
[Zstandard seekable-format specification](https://github.com/meta/zstd/blob/dev/contrib/seekable_format/zstd_seekable_compression_format.md)
describes its layout. Not every `.blend` is compressed or has a seek table.

Our original car pair had four frames each and a 49-byte table. Two target
frames were identical to base frames. The tables differed, so the exact target
table also had to be retained. The experiment parses sizes and validates basic
bounds and magic; it is not a general secure parser.

## 2. Boundaries and hashes

Two experimental paths must be distinguished:

* The Blender frame experiment obtains boundaries from the original seek table.
  Blender chose those boundaries when writing. We hash each entire compressed
  frame with SHA-256 for matching; hashing does not create the boundaries.
* The existing generic CDC implementation chooses boundaries based on a Gear
  hash of bytes, then computes BLAKE3 over each completed chunk as its content
  identifier. Its default min/nominal average/max are 256 KiB / 1 MiB / 4 MiB.
  This is a simplified FastCDC-like implementation, not a claim of a complete
  implementation of the [FastCDC paper](https://www.usenix.org/conference/atc16/technical-sessions/presentation/xia).
  The separate standalone Maya utility uses fixed-size blocks and SHA-256.

In the CDC path a deterministic Gear table drives a 64-bit state:
`h = (h << 1) + table[next_byte]` modulo 2^64. After the minimum, a mask tests
whether a boundary condition is met; a stricter mask is used in the first
search region, and the maximum stops growth. Semantic forced cuts take priority
and can override the minimum. The implementation searches forced cuts in the
entire current window before testing Gear cuts, so a forced cut can also skip an
earlier Gear boundary. BLAKE3 and SHA-256 are established cryptographic hashes;
Gear's boundary hash and a cryptographic content digest have different jobs.

## 3. Lossless representations

The current Blender experiment considers exact compressed-frame reuse, storing
an original compressed frame, patching it against a same-index base frame, and
patching decompressed data plus a correction. It also tests a whole-file patch
and the original full target. Zstandard `--patch-from` uses the reference as a
dictionary; it does not require that our illustrative COPY/INSERT instruction
format match Zstandard internals. See [Zstandard's patching explanation](https://github.com/meta/zstd/wiki/Zstandard-as-a-patching-engine).

Adaptive frame selection compares candidate payload sizes per target frame; a
separate benchmark compares that total with whole-file patch and full target.
This is temporary measurement code, not a persistent archive; results exclude
manifest, index, filesystem and processing overhead. Same-index matching for
changed frames can miss a better base if frame ordering changes. Gzip, raw
Blender and Maya need other paths; the seek-table experiment is not universal.

## 4. Patching and restoration

In abstract terms, a delta is information which, combined with an exact base,
recreates the target. A conceptual delta may say “copy an old range, then add
these new bytes.” The actual experiment delegates encoding and decoding to
Zstandard, using `zstd --patch-from=BASE TARGET` and, for restoration,
`zstd -d --patch-from=BASE PATCH`. The exact same reference bytes are needed.

The prototype applies patches to temporary files, checks restored frame bytes,
assembles the original target frames and target table, and checks SHA-256 of
the whole file. It does not create a durable manifest or storage system.

## 5. Correction patches

Given original compressed base frame A and target frame B:

1. Decompress A and B to a and b.
2. Create `D = patch(a, b)`; at restore, applying D to a reconstructs b.
3. Recompress b with the experiment's chosen zstd settings, yielding R.
4. R may decode to b while differing byte-for-byte from B. Create correction
   `C = patch(R, B)` and store both D and C (or the original B if smaller).
5. Restore using A → a → apply D → b → same recompression → R → apply C → B.

Different valid compressed streams may encode identical uncompressed bytes.
The correction recovers the particular original stream, including the bytes
needed for exact whole-file recovery. It is a patch, not a path on disk. The
correction requires exactly the same intermediate R; the prototype depends on
its zstd version and settings. A durable design must persist or eliminate that
dependency, verify hashes, and fall back safely when restoration is impossible.

In the car pair, the two changed frames used decoded patches of 27,603 and
8,102 bytes plus corrections of 57,313 and 16,155 bytes, plus the 49-byte target
table, totaling 109,222 bytes. The 201,573-byte target was restored exactly:
45.82% incremental payload saving, excluding metadata and the existing base.
The larger synthetic tests show this method can also lose to whole-file patches;
see [results](blender-complex-benchmarks.md).
