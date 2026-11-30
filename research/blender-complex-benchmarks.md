# Larger controlled Blender workloads

Run on 2026-11-06 with Blender 5.0.1, Python 3.11 and zstd CLI 1.5.7.
The [local dataset](../data/blender_complex_v1/) contains three independently
generated synthetic scenes, nine base/target pairs, snapshots confirming the
edit after reopening the target in Blender, and `benchmark_best.json`. The
dataset directory is Git-ignored and is not part of a repository clone.

* **Terrain** has a 256×256 grid, a shape key and 40 animated props.
* **Rig** has a 230×230 grid, an armature with 24 animated bones and 60 animated
  props. The armature is not skinned to the grid; this tests serialized pose
  animation, not character deformation or final renders.
* **Crowd** has a 200×200 grid and 200 individually animated objects sharing a
  material. It is not a motion-capture or production crowd asset.

Compressed targets are approximately 1.5–2.4 MB. The edited cases include
moving mesh vertices, adding or removing objects, one bone key change, dense
bone keys, moving animated objects, changing material and adding a large mesh.
One terrain case is an unchanged-save control. All are synthetic and lack
production caches, linked files, textures and many plug-ins. Snapshots validate
selected properties, not every scene component or render.

## Results

Percentages are **incremental original-target payload savings**, assuming the
original compressed base is already stored. They exclude manifests, indexes,
filesystem allocation and temporary working space. For each pair, all reported
methods reconstructed and verified the original target SHA-256. They are
measurement prototypes, not persistent archives. The Blender reopen checks
were performed on saved targets; no renderer or cross-version test was run.

| Scene and edit | Whole-file patch | Decoded frames + corrections | Adaptive frames | Best tested candidate |
| --- | ---: | ---: | ---: | ---: |
| Terrain: unchanged | 99.90% | 100.00% | 100.00% | 100.00% |
| Terrain: edit vertices | 89.59% | 86.49% | 89.68% | 89.68% |
| Terrain: add objects | 83.87% | 72.60% | 83.95% | 83.95% |
| Rig: one bone key | 98.75% | 61.46% | 98.80% | 98.80% |
| Rig: dense bone keys | 95.51% | 61.19% | 95.55% | 95.55% |
| Rig: remove objects | 61.28% | 60.32% | 69.29% | 69.29% |
| Crowd: move objects | 95.47% | 55.44% | 95.92% | 95.92% |
| Crowd: material change | 93.18% | 56.85% | 93.09% | 93.18% |
| Crowd: add mesh | 55.84% | 30.93% | 55.77% | 55.84% |

"Adaptive frames" chooses between raw frame, same-index compressed-frame patch
and decoded-frame patch plus correction, after reusing identical frames. "Best
tested candidate" also compares the whole-file patch and full original target;
the base is held as the exact original file in all cases. The output records
which candidate won, and base plus added payload as well as incremental payload.
The final choice is based on payload bytes and reconstruction checks, **not**
actual packed archive size. Several margins over whole-file patch are less than
0.5 percentage point and may vanish after metadata and processing costs.

In particular, one bone-key edit achieved 98.80% incremental payload savings
with adaptive frames, but decoded-frame patches alone reached only 61.46%.
Whole-file patch was marginally better in two crowd cases. Retain a verified
whole-file fallback and a full-file fallback; do not commit to decoded patches
for every frame. Adding a new mesh or removing many objects saves less than a
small keyframe edit in this limited corpus.

`benchmark_wall_seconds` in the JSON measures full subprocess batches,
including candidate generation, temporary I/O, and verification. Frame and
generic measurements perform different operations; they are not clean ingest
or restore throughput comparisons. No compression-ratio result here proves
that this approach is efficient in production or better than all baselines.

## Reproduction

Blender must be installed; `blender` below can be replaced by its executable
path. Use a **new** destination directory; generation refuses an existing one.

```sh
blender --background --factory-startup --disable-autoexec --python-exit-code 1 \
  --python research/create_complex_blender_pairs.py -- /path/to/new-dataset
python3 research/benchmark_blender_pairs.py /path/to/new-dataset \
  --output /path/to/new-dataset/benchmark.json
```

The benchmark also requires the repository's BLAKE3 dependency and `zstd` on
PATH. It tests temporary patches and reports results; it does not store an
archive. For zstd recompression-based corrections, restoration depends on the
exact intermediate output. A real archive must record the implementation and
version, make that dependency available or choose another method, and fail
safely if verification fails. The correction patch does not remove the need
for matching intermediate bytes when applying that patch.

Next work should evaluate independent real artist scenes, larger files,
compressed and uncompressed inputs, changes in Blender and zstd versions,
longer histories, and measured ingest/restore speed. A persistent prototype
needs an explicit format and actual archive-size measurement, including all
metadata, along with corruption and recovery tests.
