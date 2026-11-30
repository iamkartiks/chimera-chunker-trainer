# Baseline and experiment plan

## Reproduce the initial experiment

From the repository root, with the project's `blake3` dependency installed:

```sh
python3.11 research/synthetic_baseline.py
```

The optional patch comparison also needs the `zstd` command. The script makes
temporary deterministic Maya-like text and inserts one comment. It does not
invoke Maya, and the content is not validated as an actual scene. It measures
uncompressed chunk overlap and patch payload only; no chunk store metadata,
compression of independent versions, actual disk allocation or speed is
included. Results from this favorable pair are not production predictions.

On this checkout with Python 3.11 and the installed zstd CLI:

| Method | Result |
| --- | --- |
| Inputs | 774,967 and 774,975 bytes |
| Raw default CDC | 0.00% target bytes reused; 1 chunk each |
| Raw CDC, min 4 KiB / target 16 KiB / max 64 KiB | 87.34%; 29 chunks each |
| Raw Maya-like anchors with default CDC | 99.99%; 8,001 chunks each |
| Current DCC-aware comparison | 100.00%, computed across different byte domains |
| DCC-aware store ingest | Fails chunk hash verification |
| zstd delta | 105-byte patch; restored target equals original target bytes |

The anchor result demonstrates the storage overhead tradeoff: 8,001 chunk
objects and manifest entries for less than 1 MiB is unlikely to be a useful
layout without packing or grouping. The default result demonstrates a size
mismatch, not that default CDC always fails. The delta result excludes the
base and metadata, and the inserted comment is exceptionally easy to encode.

## Define success before comparing

For a second version, incremental savings against an uncompressed standalone
copy = `1 - (new stored payload + added metadata) / target original size`.
Also report the incremental cost against a separately compressed target,
and the total of all storage for all versions divided by the total original
sizes. Include base, index, manifests, optional compressed-original sidecars,
and any retained rebuilt copies. Physical allocated bytes must be measured on
the actual storage system and reported separately. Reused chunk bytes are a
diagnostic, not the same thing as real savings.

The 80–90% aspiration should specify which denominator, whether the first
version is already stored, and whether overhead and compression are included.
For two equal-size files, even a zero-byte second version yields roughly 50%
total savings against two uncompressed originals, not 90% total savings.

## Proposed real-asset protocol

1. Acquire small, redistributable scenes or locally supplied production samples
   with provenance, licenses and application/plugin versions. Do not commit
   private scenes. Record hashes and sizes, not scene contents, in results.
2. In Maya save an unchanged scene twice; then separately change one keyframe,
   add a keyframe, modify one transform, alter a long animation array, add a
   node and change a plug-in payload. Save each version using the same settings;
   test ASCII compression and relevant encodings separately. Record references.
3. In Blender repeat unchanged-save and small animation edits with compressed
   and uncompressed files. Record version, platform, plug-ins, and compression
   settings. Keep exact originals.
4. Compare raw full copies, independent compression, fixed-size chunks, raw
   CDC across several sizes, raw semantic cuts, and zstd patches. Include the
   existing canonicalized comparison only as a non-lossless diagnostic. For a
   hybrid, include exact inverse data and all index and base costs.
5. For every stored version, restore and verify a cryptographic whole-file hash
   against the original; measure payload, manifests/index, allocated bytes,
   chunk count, ingest/restore time and peak memory. Also open restored copies
   in the original DCC with the appropriate plugins and check scene, references,
   animation values and representative renders where practical.
6. Test multiple unrelated assets and longer version sequences; report per-pair
   distributions, worst cases, file size ranges and failures, not just an average.
   Record operating system, filesystem, codec/version and command settings.

Inputs needed for the next stage: a few representative sequential Maya ASCII
versions with known edits and permission to analyze them, plus Maya version and
compression settings. Publicly shareable or sanitized examples are sufficient
to start. Blender version pairs can follow; avoid assuming synthetic output
behaves like real saves.
