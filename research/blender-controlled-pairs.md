# Eight controlled Blender scene comparisons

## Dataset

Eight pairs were generated on 2026-11-06 using Blender 5.0.1 (build hash
`a3db93c5b259`), starting from the supplied `01_car_drive.blend` scene. Each
pair begins by reopening that source, saving a compressed base, applying its
specified edit, and saving a compressed target. Blender then reopened the
target, and the generator checked the relevant object count, location,
material or evaluated frame values. For unchanged-save, the snapshots matched.

The 16 generated files, scene manifest and full benchmark JSON are in
`data/blender_controlled/`. This is an ignored local data directory: it will
not appear in Git commits. The pairs all share **one underlying car scene**;
they are eight edit scenarios, not eight independent assets or a sample of
artist production workflows. They use small compressed files (~188–196 KB),
and Blender 5.0.1 may serialize differently from other versions or platforms.

## Results

The values are **incremental payload savings on the second original compressed
file**, assuming the base file is already stored. `100%` means no new frame
payload was needed; each method still needs metadata. Base storage, manifests,
indexes, filesystem overhead, CPU, memory and temporary storage are excluded.
All comparisons reconstructed the exact original target bytes and checked the
whole-file SHA-256. The selected-frame results also checked the actual mixture
of reconstructed frames. No performance timings are claimed.

| Scenario | Target bytes | Whole-file zstd patch | Decoded frame patches + corrections | Adaptive frame selection |
| --- | ---: | ---: | ---: | ---: |
| No deliberate change; re-save | 191,715 | 99.98% | 100.00% | 100.00% |
| Add animated traffic light and barrier | 188,575 | 27.29% | 17.71% | 31.52% |
| Move and rotate an existing tree | 191,647 | 74.04% | 65.77% | 74.07% |
| Remove ten trees | 187,485 | 41.43% | 52.10% | 52.10% |
| Change one existing car key by 0.05 | 191,641 | 79.23% | 60.82% | 79.25% |
| Add dense car keys across frames 1–240 | 196,091 | 54.45% | 29.37% | 54.51% |
| Change car paint | 191,690 | 74.58% | 59.13% | 74.63% |
| Combined object, animation and material changes | 190,901 | 26.90% | 21.36% | 32.20% |

The unchanged re-save happened to be byte-identical to its base in this run.
Whole-file patch and adaptive frame selection use different representations;
the results exclude their respective metadata and restore costs. The small
margin for adaptive frames in some cases can disappear after overhead.

## Methods and interpretation

The whole-file baseline uses zstd 1.5.7 `--patch-from` on the original
compressed files and restores the target using the exact base. The decoded
candidate reuses unchanged compressed frames; for each changed same-index
frame it builds a patch between decoded bytes, recompresses the restored bytes
with zstd level 3 and no checksum, and includes a correction patch to recover
the original compressed target frame. When those two patches exceed the raw
compressed frame size it stores that frame instead. Target seek-table bytes are
retained or reused exactly.

The adaptive experiment compares **per-frame** costs for the existing
compressed-frame patch candidate, decoded-frame patch plus correction, and raw
compressed frame, then selects the smallest. It does not automatically select
the whole-file patch; in a real system that would be an additional candidate.
This is a measurement prototype, not a persistent storage implementation.
It relies on the base frames and, for decoded patches, identical intermediate
recompression behavior. Candidate generation cost and zstd version dependence
are not measured. Exact restoration was tested in this environment, not across
versions or machines.

Decoded patches alone were best in one edited case, removal, but lost to the
whole-file patch in the other six edited cases. Per-frame adaptive selection
beats this particular whole-file baseline on all seven edited cases at payload
level, though for four the difference is less than 0.1 percentage point. The
stronger conclusion is to **retain decoded patches as a candidate**, not adopt
them unconditionally. These results do not establish 80–90% savings across
typical animation workflows. The single small keyframe case reached 79.25%
under this specific setup; repeat on other real scenes before generalizing.

## Reproduce

Requires Blender, Python with the repository's BLAKE3 dependency, and the
`zstd` executable. Start with an output directory that does not exist:

```sh
blender --background --factory-startup --disable-autoexec --python-exit-code 1 \
  --python research/create_blender_pairs.py -- /path/to/01_car_drive.blend /path/to/new-output-directory
python3 research/benchmark_blender_pairs.py /path/to/new-output-directory \
  --output /path/to/new-output-directory/benchmark.json
```

The generator refuses an existing output directory. It requires the specific
object and material names from the supplied scene, and explicitly saves in
compressed mode. The benchmark report contains input hashes, per-frame sizes,
chosen strategies and exact-reconstruction results. It reads the pair files,
uses temporary files for patches and writes a new JSON report; it does not
write a persistent compressed archive. A report path must not already exist.

Next, use several independent scenes and controlled no-op/small/large edits,
test longer sequences, include actual archive and filesystem overhead, time
ingest and restore, and validate recovery with recorded codec versions. Compare
against multiple well-tuned whole-file baselines. These tests will determine
whether the additional frame processing is worth its complexity.
