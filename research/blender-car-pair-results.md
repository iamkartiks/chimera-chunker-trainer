# Blender car scene pair: initial measurements

Measured 2026-11-06 on macOS, using zstd CLI 1.5.7. These are two supplied
scenes, not confirmed sequential saves or a controlled single-keyframe edit.
The second filename suggests a bird impact; the actual edit and scene behavior
were not inspected in Blender. Blender is not installed in this environment.

## Inputs and structure

| | First | Second |
| --- | ---: | ---: |
| Original compressed bytes | 195,354 | 201,573 |
| Decoded bytes | 2,825,729 | 2,971,242 |
| Zstandard frames | 4 | 4 |
| Seek table bytes | 49 | 49 |
| Parsed Blender blocks | 11,116 | 11,577 |

The SHA-256 hashes of the compressed files are respectively
`4e8f95bfeb47026ba75ae65ec8b2e06c3e7869cde958db9035a6861466ba405b` and
`98a3a43d3f8ff9f3b32072fb0b397c740a3472221d177cd5ec05b00f21b56562`.
Both decode with the locally installed `zstd` CLI to a stream beginning
`BLENDER17-01v0500`: low-level format 1, 17-byte header, Blender file version
5.00. The repository's experimental walker reached `DNA1` and `ENDB`, with no
trailing bytes. This is a structural observation, not proof that all block
payloads, references or animation are correct. Its block counts include DATA
blocks; they should not be treated as object or animation counts.

## Incremental storage for the second original compressed file

All savings in this table use the 201,573-byte original compressed target as
denominator, assume the original base is retained, and exclude manifest,
index, filesystem and operational overhead. The reported target reconstruction
was checked against the original SHA-256; the delta experiments actually
decoded temporary patches and rebuilt the byte stream. They are experimental
measurements, not persistent archives or performance benchmarks.

| Method | Additional target payload | Approx. saving | Original target restored |
| --- | ---: | ---: | --- |
| Current raw CDC, default configuration | 201,573 B | 0.00% | Yes |
| Current raw CDC, 4/16/64 KiB configuration | 171,614 B | 14.86% | Yes |
| Reuse exact compressed frames, preserve target seek table | 141,243 B | 29.93% | Yes |
| Whole-file zstd patch from original compressed base | 124,608 B | 38.18% | Yes |
| Same-index compressed-frame patches, otherwise raw frame | 124,334 B | 38.32% | Yes |
| Decoded-frame patches plus compressed-byte corrections | 109,222 B | 45.82% | Yes |

For the last row, storing both originals would take 396,927 bytes of payload;
storing the first original plus the measured incremental payload would take
304,576 bytes, a **23.27% total payload reduction** before overhead. Do not
confuse this with the 45.82% incremental saving on the second file.

The existing `research/compare_pair.py` raw CDC implementation is an
experimental FastCDC-like implementation, not a production benchmark of all
CDC implementations. Whole-file patch uses the exact compressed base and zstd's
default patch settings. Same-index frame patches choose a full frame if the
patch is larger; the experimental decoded strategy compares its candidate
against a full frame, but does not automatically pick the best of every method.

## Why the decoded strategy helped

The first and last compressed frames were byte-identical; together they reused
60,330 bytes. The other two differed, as did the 49-byte seek table. For each
changed frame, we decompressed the base and target, created a zstd patch of the
decoded bytes, decoded that patch, and recompressed the result with `zstd -3
--no-check`. Because this recompressed result did **not** match the original
compressed frame, we also stored a correction patch from that recompressed
frame to the exact original frame. We applied each correction, concatenated
the restored frames and the original target seek table, and verified the hash.

The changed frames needed 27,603 + 57,313 bytes and 8,102 + 16,155 bytes for
their decoded patches and corrections respectively. The total is those values
plus the 49-byte target table. The corrections matter: simply storing the
decoded patch and recompressing did not reproduce the original compressed
bytes. Repeating decompression and recompression adds CPU and temporary I/O;
this experiment depends on the original base and the exact intermediate
recompression behavior. A production design would need to record and preserve
codec details, provide a fallback, measure restore performance and account for
all metadata and dependencies.

As a diagnostic, a zstd patch of the *entire decoded* target was only 40,165
bytes. That patch restores the decoded stream, **not the 201,573-byte original
compressed file**, so it is not comparable as an exact compressed-file store.

## Reproduction

With Python 3 and the zstd executable available, from this checkout:

```sh
python3 research/blender_frame_compare.py --zstd-patches --decoded-patches \
  '/Users/osho/Desktop/local-workspace/blender_car_scenes/01_car_drive.blend' \
  '/Users/osho/Desktop/local-workspace/blender_car_scenes/02_car_bird_impact.blend'
```

The script reads inputs, uses temporary files for patch experiments, and prints
JSON. Its seek-table parser checks boundaries and frame magic; it is not a
general-purpose secure Zstandard parser and loads both inputs in memory. The
original files were not modified. Other codec versions may produce different
sizes or recompression output; always check reconstruction.

## Next experiments

Run unchanged-save and genuinely small-edit pairs from the same Blender version,
as well as more materially different scenes. Measure ingestion and restoration
time, memory, full storage overhead and sensitivity to codec versions. Compare
with stronger whole-file baselines and choose the cheapest safe representation
per frame. Confirm restored files open and animate correctly in Blender. Results
from this one pair do not establish an 80–90% achievable target.
