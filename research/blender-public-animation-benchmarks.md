# Public Blender animation benchmarks

Measured 2026-11-11 using Blender 5.0.1, Python 3.11 and Zstandard CLI 1.5.7.
The test asks how the existing research algorithms handle controlled Blender
saves derived from artist-created public projects. It does not measure genuine
artist revision histories, actual archive overhead or long-term recoverability.

## Sources and provenance

Both assets were downloaded from Blender's file server; source pages and
license descriptions are in [Blender's demo collection](https://www.blender.org/download/demo-files/).
Copies and generated variants are stored in Git-ignored local `data/` folders,
not distributed with this repository. Check the original license and attribution
requirements before sharing these files or derivatives.

* **Bike Ride**, by Dedouze, listed CC-BY-SA, [official file](https://download.blender.org/demo/greasepencil-bike.blend).
  The downloaded file is gzip-compressed, approximately 12.7 MiB; SHA-256
  `c509c8b45949b391a2926f0dbf1efd1a6cdefa75a3162b91848ce21f61cb22e6`.
  Blender 5.0.1 inspection reported 13 Grease Pencil objects, 70 meshes,
  17 actions and no linked libraries. It is an older scene converted when
  opened and saved in Blender 5.0.1; version conversion is not an ordinary
  same-version production workflow.
* **Storyboarding**, by Blender Studio, listed CC-BY, [official file](https://download.blender.org/demo/vse/cowboi_storytools.blend).
  The downloaded file is Zstandard-compressed, approximately 59.2 MiB; SHA-256
  `e414cd8505b8cbc8942cfd38c36cd50932d064c31756128414d3791c46e59e6d`.
  Inspection reported 2,868 meshes, 57 Grease Pencil objects, 85 armatures,
  54 actions and three packed libraries. These include loaded linked data;
  counts are not necessarily unique artist-visible assets.

Embedded automatic scripts were disabled. The storyboard file requested
`cloudrig.py`, which was not run. The benchmark validates selected saved
properties and exact byte reconstruction, not full animation behavior, renders,
external dependencies, or production usability with all scripts enabled.

## Procedure

`create_public_blender_pairs.py` reopens the downloaded source for each case,
saves a compressed Blender 5.0.1 base, applies an edit, saves a compressed
target, then reopens the target and checks selected properties. Consequently,
the comparisons are **base vs target both saved in Blender 5.0.1**, not the
original downloaded gzip file versus a new Zstandard file. For each scene:

1. Re-save without intentional edits.
2. Add and animate a new sphere.
3. Remove one local mesh object.
4. Change a used local material's diffuse color and its Principled base color
   when that node exists. Visible shading changes were not checked.
5. Insert or update one location key on an already animated object.
6. Insert location keys every ten frames on that object across the scene range.

Selected objects and their before/after values are in each dataset's
`scene_manifest.json`. Bike's chosen animated object was `Camera`; Storyboarding
used `RIG-2DCam.037`. The procedure does not replace an image texture or
simulate an artist's full workflow. Re-saving an older scene can rewrite data
unrelated to an intentional edit. Only the stated checks have been performed.

## Results

Each cell is **incremental target payload saving**, assuming the exact original
base is stored. It is `100 × (1 − added payload / original target bytes)`.
Base, indexes, manifests, filesystem overhead and processing costs are excluded.
Each candidate rebuilt and verified the full original target bytes by SHA-256.
The no-change case is a separate base/target re-save, not a guarantee that
Blender generally writes deterministic output.

### Bike Ride: ~5.7 MiB target after Blender 5.0.1 re-save

| Change | Raw CDC 16 KiB | Whole-file patch | Decoded-frame patches | Best tested |
| --- | ---: | ---: | ---: | ---: |
| No deliberate change | 6.38% | 9.43% | 3.22% | 10.41% |
| Add asset | 0.64% | 1.71% | 1.51% | 1.75% |
| Remove asset | 1.12% | 5.03% | 2.79% | 6.07% |
| Material color | 13.33% | 32.66% | 4.67% | 33.77% |
| Small animation change | 4.39% | 8.24% | 1.83% | 8.70% |
| Animation across timeline | 3.93% | 9.40% | 1.98% | 10.51% |

The no-change target contained 23 seekable compressed frames; only four exactly
matched a base frame. This is an observation, not a diagnosis. Differences may
arise from serialization, file paths, conversion, or compression; this
experiment does not isolate the cause. As a **diagnostic only**, patching the
entire decoded no-change target against the decoded base took 943,816 bytes and
restored the decoded stream exactly. It did not retain a correction capable of
restoring the original compressed target, so it is not an exact-file storage
result and must not be compared directly with the table.

### Storyboarding: ~58.9 MiB target

| Change | Raw CDC 16 KiB | Whole-file patch | Decoded-frame patches | Best tested |
| --- | ---: | ---: | ---: | ---: |
| No deliberate change | 100.00% | 99.89% | 100.00% | 100.00% |
| Add asset | 69.97% | 71.91% | 72.50% | 74.62% |
| Remove asset | 54.61% | 56.71% | 60.12% | 61.48% |
| Material color | 97.70% | 99.10% | 94.19% | 99.24% |
| Small animation change | 91.38% | 93.14% | 90.91% | 93.34% |
| Animation across timeline | 91.68% | 92.93% | 91.45% | 93.14% |

The no-change Storyboarding pair was byte-identical in this run; 100% means no
additional payload under this comparison, not zero metadata. Each target had
320 seekable frames. Exact frame counts and layout are file/version-specific.

Raw CDC is this repository's 4 KiB minimum / 16 KiB nominal / 64 KiB maximum
FastCDC-like implementation. Whole-file patch is zstd `--patch-from`. Decoded
frames includes correction patches or raw frame fallback. Best tested selects
the least payload among the original target, whole-file patch and adaptive
frames (reuse, compressed patches, decoded patches plus corrections or raw
frames). This is a benchmark selection, not a deployable storage system.

## Interpretation and next work

These two real authored starting points expose a wide range: the converted
Bike scene's unchanged save already rewrote most compressed data, while the
Storyboarding no-change pair was identical. They are evidence that scene and
save behavior matter, not population-wide estimates. Test sequential artist
saves, use multiple Blender versions and platforms, quantify which bytes and
decoded blocks change on a no-op save, and compare more than two assets.

Specifically investigate whether matching decoded ranges across changed or
shifted frame boundaries and reducing correction cost improves Bike while still
reconstructing original compressed bytes. Compare against strong whole-file
baselines and include all archive metadata, codec dependencies, ingest/restore
time, memory and filesystem allocation. Test corruption and DCC round trips.

## Reproduction

Download the linked files into a local directory, verify hashes, and run with
Blender 5.0.1, `zstd` and the repository's BLAKE3 dependency installed. The
generator refuses an existing output directory:

```sh
blender --background --factory-startup --disable-autoexec --python-exit-code 1 \
  --python research/create_public_blender_pairs.py -- /path/to/input.blend /path/to/new-output
python3 research/benchmark_blender_pairs.py /path/to/new-output \
  --output /path/to/new-output/benchmark.json
```

The generator and report may require hundreds of MiB of free disk space and
substantial memory for large files. It does not upload scenes. Results may
change across Blender, codec and operating-system versions.
