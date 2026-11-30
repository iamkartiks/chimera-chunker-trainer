# Why Bike Ride's no-op deduplication was low

Investigation performed 2026-11-11 on the two Blender 5.0.1 no-change saves
described in [public animation benchmarks](blender-public-animation-benchmarks.md).
These are two compressed saves of the same converted source, with no intentional
scene edit. Findings concern this pair and this machine; they do not establish
what happens for every scene or every Blender save.

## The loss happens around serialization and compression

| Measurement | Result |
| --- | ---: |
| Original compressed target | 5,982,615 bytes |
| Best previous adaptive frame payload | 10.41% incremental saving |
| Compressed target frames / exact base frame matches | 23 / 4 |
| Decoded bytes, each version | 42,664,747 |
| Decoded bytes equal at the same offset | 42,222,109 / 42,664,747 = 98.96% |
| Decoded bytes different at the same offset | 442,638 |
| Parsed Blender blocks in each stream | 116,295 |
| Same-ordinal blocks with equal code and payload length | 116,295 |
| Of those, blocks with equal old-pointer header field | 21,977 |
| Of those, blocks with identical payload | 81,493 |
| Of those, fully identical blocks including header | 16,279 |

All parsed blocks in this pair have identical offsets and sizes, making an
aligned comparison meaningful for this case. Of 442,638 changed decoded bytes,
189,602 are in the block-header old-pointer field and 253,036 are in payloads;
zero were in other block-header bytes. These fields are identifiers used in
Blender's data graph. Their changed values are consistent with identifier churn,
but this experiment does **not** prove why Blender assigned different values or
that every payload difference is a pointer or semantically irrelevant.

Ignoring block headers for this diagnostic, target payloads totaling 36,282,538
of 38,943,290 bytes (93.17%) have a SHA-256 match among base block payloads.
This is a whole-payload hash lookup and is not byte-verified individually, a
storage format, or an exact recovery calculation. It can count the same base
payload multiple times. It says structural similarity is present; it does not
measure how many original compressed bytes can safely be omitted.

Zstandard frames encode larger runs of decoded bytes. It is a reasonable
inference that scattered changes across blocks contribute to different
compressed frames, limiting exact frame reuse and patches of compressed bytes.
The observed data supports this explanation, but we have not isolated the
independent effects of pointer fields, payload values, ordering or compression.

## Is Save As the sole cause?

`blender_noop_path_control.py` copied the exact same initial compressed file to
one working path, opened it in Blender and saved it at that path. It then
restored the initial bytes to the working path, opened again, and saved to a
different path. Both tests were performed sequentially in one Blender process,
with auto-executed scene scripts disabled. Comparing each output with the
initial file:

| Save | Target bytes | Adaptive frame payload saving | Exact target reconstruction |
| --- | ---: | ---: | --- |
| Same path | 5,968,647 | 1.41% | SHA-256 verified |
| Save As | 5,968,591 | 1.41% | SHA-256 verified |

Only one of 23 target frames matched exactly in each control. Same-path saving
did not prevent churn here. The control changes more than the path, including
reopening the file and process state; it is one run, not a statistical test or
proof that file paths never matter. Results differ from the earlier 10.41%
because these are newly produced saves, not the same target bytes.

## Whole-decoded-stream candidate

The previous frame experiment patches each changed decoded frame against its
same-index base frame. A new experiment tests a single delta over the entire
decoded base and target, then reconstructs the original target compressed
frames using per-frame recompression and correction patches. It retains the
target's exact seek table and reuses already identical compressed frames.

For the original Bike no-change pair:

* Whole decoded delta: **943,816 bytes**; it restores the decoded stream exactly.
* Decoded delta plus exact original compressed-frame corrections and seek table:
  **6,273,988 bytes**; it restores the original target exactly.
* Original compressed target: **5,982,615 bytes**.

The exact candidate is **4.87% larger** than keeping the target outright, before
index, manifest or filesystem costs. The 943,816-byte delta alone does not
reconstruct the original compressed file. The correction mechanism depends on
reproducing the same intermediate compressed stream. This experiment confirms
that decoded similarity alone does not establish exact-file savings. A real
system should fall back to a smaller verified representation.

## Implications and next steps

The earlier **69.29%** result came from removing objects in a generated rig
scene; the original car pair reached **45.82%** using decoded frames plus
corrections. The Bike pair is an older, artist-created scene that was converted
and saved by Blender 5.0.1. Different source assets, serialization behavior,
changes, compression and frame alignment produce different results. These are
all incremental target payload savings, not total archive savings. Comparing
one easy pair to a different hard pair does not establish a regression in code.

Next, profile decoded pointer/reference churn across same-version artist saves,
study whether **reversible** structural transforms can retain exact original
compressed bytes at lower correction cost, and compare alternatives including
whole-file patches and full-file fallback. Avoid zeroing or discarding identifiers:
they may encode real graph relationships. Test actual archive storage, metadata,
restore time, codec reproducibility and more independent files.

## Reproduce

From the repository root, with Python/BLAKE3 and zstd CLI installed:

```sh
python3 research/inspect_blend_block_overlap.py \
  data/blender_public_bike_v1/resave_base.blend \
  data/blender_public_bike_v1/resave_target.blend
python3 research/blender_whole_decoded_experiment.py \
  data/blender_public_bike_v1/resave_base.blend \
  data/blender_public_bike_v1/resave_target.blend
```

Both research scripts decode into temporary files, read decoded streams into
memory and print measurements. The saved file hashes and all original samples
remain in the Git-ignored local data directory. Run the Blender path-control
script with a new output directory and `--disable-autoexec`; see its source.
