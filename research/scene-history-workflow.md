# Improving Maya and Blender deduplication while preserving editable scenes

Start with a shot that somebody has actually revised. Keeping the original, its next artist save and an unchanged re-save lets us measure how much storage a small edit needs and how much the application rewrites on save. Keep the submitted bytes untouched throughout the experiment.

## Data to collect

| Priority | What to collect | Why |
| --- | --- | --- |
| First handoff | One Maya ASCII shot and one Blender shot, each with 3–5 consecutive saves in order, if available. Even a known base and its immediate successor are useful. Include a sentence about each edit. | Establishes the cost of the edits artists actually make. A folder of unrelated scenes cannot tell us the incremental cost of one revision. |
| Save controls | From a copy of one baseline per application, open and save without editing, then repeat from the same baseline with one changed key. Use the same DCC build, plug-ins, path layout and save settings. Snapshot the resulting file after each save. Record if Save As or a filename change was unavoidable. | Reveals writer churn, including changes unrelated to the artist's edit. Separate these controlled branches from chronological histories. |
| Wider coverage | As a second collection target, aim for 3 independent projects per DCC, with a character rig, a camera/animation-heavy shot and a scene with geometry, textures or references. Include small and large files. Where available, collect a 10+ save history. | Exposes manifest overhead, changed large arrays, external dependencies and how the store grows over time. This is a pilot collection target. |
| Edit coverage | One key or transform, a timing change over a frame range, a material/texture change, adding or deleting an asset, and a large edit. Include a case in which only an external asset changes. | For the last case the scene bytes can remain identical while the rendered shot changes. Measure the dependency separately. |
| Format coverage | Prioritize plain `.ma`. Label gzip Maya separately. For Blender collect native compressed and uncompressed saves where practical, each compared within its own settings. Label converted scenes and cross-version saves separately. | Lets us attribute costs to the writer, the compression wrapper or the boundary policy. |

For each save, record a project alias, shot alias, version ID, parent ID, natural or controlled edit, one-line edit description, application build, OS, compression setting, plug-ins, frame range and relevant frame/object to inspect. Record which references, linked libraries, textures, caches and fonts are external, their versions or checksums, and which paths are relative. Preserve the project root or document the original path mapping. Prefer a read-only project snapshot. A scene-only restore can reproduce the scene bytes while opening with a different rig or a missing texture.

Private projects can stay on the artist's machine. For the first review we need the version relationships, settings, edit notes, benchmark figures and native check results. The report below contains SHA-256 fingerprints, which the owner can omit before sharing. If only one contribution is possible, the most valuable one is a genuine Maya save history plus access to the matching Maya installation for a restore check.

## Run the storage comparison

1. Use a fresh store per method and one entity per shot. Ingest the base once, then ingest the rest in chronological order. For controlled branches, give each base/target pair a fresh store so one sibling cannot make the next look cheaper. Reserve entire projects for final evaluation before choosing parameters.
2. Run the current DCC-aware original-byte chunker, raw content-defined chunking (CDC) with the same settings, and a smaller raw CDC baseline. Separately measure storing each file independently with lossless compression. Compare experimental patch sizes only after accounting for the base, recipe, corrections and restore cost. Current persistent manifests reference original chunks.
3. Measure archive growth after each save and total archive size at the end. The helper below sums the logical lengths of the actual chunk and manifest files. It also reports the full copies Chimera keeps under `integrated_files`, separately. To estimate total logical store use, **add those copies**. For deployment, also measure allocated bytes on the intended filesystem (including directories, allocation units, compression or clones), peak memory and ingest/restore time. Keep baseline accounting consistent.
4. Rebuild **every version after the last ingest**, including the oldest. Require matching byte length and an independent SHA-256 taken from the input. Do native checks before treating a configuration as ready for artist use.

From a checkout with the project dependencies installed (tested with Python 3.11), run the following on stable copies. The helper builds and discards a temporary store per invocation, requires space for full checkout copies and reports JSON. Use the same commands with chronological `.blend` filenames for Blender.

```sh
python3 research/benchmark_version_store.py --mode dcc shot_v01.ma shot_v02.ma shot_v03.ma > dcc.json
python3 research/benchmark_version_store.py --mode raw shot_v01.ma shot_v02.ma shot_v03.ma > raw.json
python3 research/benchmark_version_store.py --mode raw --sizes 4096 16384 65536 shot_v01.ma shot_v02.ma shot_v03.ma > raw16.json
```

If the Linux machine has only Python and the scenes, copy the [single-file Maya utility](maya_compare_standalone.py) and run `python3 maya_compare_standalone.py shot_v01.ma shot_v02.ma > pair.json`. This gives fixed-block comparisons and a simulated recovery check. The checkout-based helper above exercises the actual CAS and manifest. [Standalone guide](maya-utility-guide.md)

For version two onward, incremental archive saving is `1 − archive_growth_bytes / original_bytes`. For a whole history it is `1 − final_archive_bytes / sum(original_bytes)`, where final archive bytes are final chunk plus manifest bytes. Report both, and include negative savings. An 80–90% target makes sense for the *incremental cost of a small revision with its base already archived*. Publish per-project, per-edit and worst-case results alongside any aggregate.

## Prove an artist can continue working

To retain a restored file for application testing, use a fresh store directory and a separate sandbox copy of the project that preserves its relative asset paths. For example, the following commands assume a Maya scene at `scenes/shot.ma` in the original project. Run from a directory containing the two snapshots and the scratch project. The same CLI handles Blender when given its paths and extension.

```sh
python3 -m dcc_chunker store ingest snapshots/v01/scenes/shot.ma --dcc --store-dir pilot-store --entity shot --version v01
python3 -m dcc_chunker store ingest snapshots/v02/scenes/shot.ma --dcc --store-dir pilot-store --entity shot --version v02
python3 -m dcc_chunker store build --store-dir pilot-store --entity shot --version v02 --output scratch-project/scenes/shot.ma
cmp snapshots/v02/scenes/shot.ma scratch-project/scenes/shot.ma
```

| Check | What counts as passing |
| --- | --- |
| Storage integrity | Ordered manifest entries cover the input. During restore, chunk hashes, total length and whole-file BLAKE3 verify before atomic replacement. The rebuilt file also matches the source by independent SHA-256 or direct byte comparison. A missing/corrupt chunk or inconsistent manifest must fail without replacing a good output. Exercise failure cases only in a disposable store. |
| Open and evaluate | Open the original and restored versions separately in the same DCC build, project and plug-in environment. Compare load warnings and resolved dependencies. In Maya check references, animation curves, key counts and the driven transform at selected frames. In Blender check linked libraries, actions, object transforms and material/texture resolution. Sample the edited frame and unchanged frames on either side. |
| Continue working | On the restored copy, change an existing key to a known value, save as a new scratch revision, close, reopen and scrub back to that frame. Verify the new value, neighboring animation and dependency resolution. Keep original and restored evidence intact. The edited revision should carry the new value and is expected to have a new hash. |

Record byte recovery and native editability separately. Mark a missing plug-in or unavailable DCC as **untested** for native use. If the original also fails to resolve a dependency, record that baseline condition. One passing scene establishes the tested operation on that scene.

## Measured pilot

We downloaded two Autodesk Maya USD fixtures, then changed one numeric digit in one translation key per scene, preserving file length. These are controlled byte edits to real scene files. Maya did not generate the revised saves. The exact source revision is `0be405f903d169c1f49eba1a5f1b026dfd0a9cc9`. Downloaded originals and derived copies are kept locally under `data/maya_usd_pilot_v1/`. The upstream repository includes an Apache 2.0 license. [Camera sample](https://github.com/Autodesk/maya-usd/blob/0be405f903d169c1f49eba1a5f1b026dfd0a9cc9/plugin/al/samples/simpleAnimatedCamera1.ma) · [Skeleton sample](https://github.com/Autodesk/maya-usd/blob/0be405f903d169c1f49eba1a5f1b026dfd0a9cc9/test/lib/usd/translators/UsdExportSkeletonTest/UsdExportSkeleton.ma) · [Repository license](https://github.com/Autodesk/maya-usd/blob/0be405f903d169c1f49eba1a5f1b026dfd0a9cc9/doc/LICENSE.md)

| Base → controlled target | Target bytes | New DCC chunk bytes | Target manifest bytes | Incremental archive saving | Two-version archive saving |
| --- | ---: | ---: | ---: | ---: | ---: |
| Maya camera, frame 11 X translation +1 | 54,507 | 75 | 1,484 | 97.14% | 47.21% |
| Maya skeleton, frame 2 X translation +1 | 198,495 | 94 | 64,106 | 67.66% | 18.04% |
| Blender Bike Ride, saved small-animation edit | 5,982,439 | 5,905,716 | 3,759 | 1.22% | 0.58% |

The default raw CDC incremental results on the same three pairs were −0.63%, −0.17% and −0.01%, respectively. On the Maya pairs the 4/16/64 KiB raw CDC configuration achieved 12.29% and 71.70%. On the skeleton, grouping bytes into larger chunks was cheaper overall even though raw CDC had to write 55,400 new payload bytes. Every base and target restored exactly for each reported configuration. The figures exclude allocated-block overhead and the full working copies. For example, the camera store also retained 109,014 bytes of working copies across its two distinct filenames. These tiny hand-edited fixtures do not predict savings on a Maya artist save.

For reproducibility, use the names `simpleAnimatedCamera1_edit.ma` and `UsdExportSkeleton_edit.ma` for the derived targets (the manifest includes the filename). In the source camera replace the unique byte sequence `11 -5.8896235139696635 100` with `11 -4.8896235139696635 100`. In the skeleton replace `2 -13.180064874791341 3` with `2 -12.180064874791341 3`. Preserve all other bytes. Run the three helper commands above on each original and target. For Blender use `data/blender_public_bike_v1/small_animation_{base,target}.blend` in that order. [Blender pair provenance and generation](blender-public-animation-benchmarks.md)

The Bike target and CAS rebuild both had SHA-256 `844bf044aac0d3b2d2f084b016d5da732af6210bbf403317bbd62866c7110ee0`. In Blender 5.0.1 with auto-execution disabled, we opened that rebuild, changed the camera's X key at frame 108 from −4.9417553 to −4.4417553, saved a new compressed copy, reopened it and scrubbed back from frame 107. The new key evaluated to −4.4417553. This checks one continuing animation edit. Maya native open/edit/save remains pending on a machine with Maya.

## Which change to test next

1. **Maya — measure the cost of each boundary.** Compare today's fine-grained anchors with grouping neighboring small curves/attributes into bounded chunks. Separately try compact encoding of the ordered manifest. Run each change alone and then together. On long geometry or key arrays, test bounded CDC within a large region. Keep all source text, whitespace and unknown commands byte-exact. The skeleton result gives us a concrete regression case. The camera case guards against grouping so aggressively that a tiny edit becomes expensive.
2. **Blender — identify where identical bytes survive.** For raw saves, measure reuse of original blocks. For seekable compressed saves, count identical compressed frames and compare the remaining byte cost with raw CDC and independent compression. For changed frames, benchmark an exact compressed-byte delta and a decoded-frame delta including every correction needed to recover the original compressed stream. A compression frame is a byte range, independent of animation timeline frames. Compare the complete recipe against storing the literal target and keep the cheaper verified representation. Patch/correction recipes still need a persistent versioned manifest, retained base identifiers and restore tests before runtime adoption. [Existing reversible experiments](restoration-and-refactor-plan.md)
3. **Decide on held-out histories.** Compare total archive growth, allocation, chunk count, ingest time, restore time and the worst regression. Advance a candidate only when every version rebuilds exactly, the representative native edit checks pass and storage improves on unseen projects after overhead. Include the Bike no-op and the skeleton edit even when another example scores better. Keep these measurements before considering a learned selector.
