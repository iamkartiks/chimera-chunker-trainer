# Public animation data and Linux experiments

## Maya: Autodesk animation test scene

Autodesk's Maya USD repository contains
[`anim_001.ma`](https://github.com/Autodesk/maya-usd/blob/dev/test/testSamples/rhino_rig/anim_001.ma)
and a [related rig](https://github.com/Autodesk/maya-usd/blob/dev/test/testSamples/rhino_rig/rhino_rig_001.ma).
The animation file contains `animCurve` nodes and key values, and refers to an
external rig using an absolute path. Its header identifies Maya 2022 and some
plug-ins. We inspected the bytes; we did not load or evaluate the scene in Maya.
The repository publishes an [Apache 2.0 license](https://github.com/Autodesk/maya-usd/blob/dev/doc/LICENSE.md);
check its terms and any asset-specific notices before redistributing scenes.
This repository does not bundle the asset or claim the file is a complete,
self-contained production project.

The retrieved file was 411,755 bytes, SHA-256
`b3ee1e38965e3ed30b90970582b9679650c820e95c5c2ff264ba03fd89625a45`
(Git blob `c1fad3ffaaa20231a611c5163c9470cd84b0e3ed`). The URL follows
the upstream branch, so check the hash if reproducing these results.

### Controlled experiment

We made a temporary copy and changed one character of a keyframe value:
`0.073889406051018708` to `0.073889406051018709` on a `.ktv` line.
This was a byte-level modification, not a Maya-generated save, and the two
decimal strings may round to the same floating-point value in Maya. The target
SHA-256 was `170db6d883b52343fc1c4f1bb75f929928c40b807c915bff22276325973070bb`.

| Method | Base payload | Additional target payload | Target restored exactly |
| --- | ---: | ---: | --- |
| Raw default CDC | 411,755 B | 411,755 B | Yes |
| Raw CDC, 4/16/64 KiB | 411,755 B | 50,109 B | Yes |
| Independent zstd files | 91,634 B | 91,638 B | Not measured here |
| zstd patch from original base | Requires original base | 85 B | Yes |

The 16 KiB CDC payload saving for the target is 87.83% relative to its raw
size; the patch payload saving is 99.98%. Neither includes indexes, manifests,
filesystem allocation, or the cost of retaining the base; these are not
end-to-end store savings. With only one modified byte, the patch is a highly
favorable case. There are no genuine sequential artist saves in this pair.
Measured with Python 3.11 and zstd CLI 1.5.7; timing is hardware-dependent.

## Blender candidates

The official [Blender demo collection](https://www.blender.org/download/demo-files/)
lists animation examples, including “Hi, my name is Amy” and animation rigs,
as well as smaller samples. Licenses differ by asset: consult the individual
entry and attribution terms. These are candidates, not downloaded or tested
in this experiment, and a single scene is not a version pair. Blender can
produce controlled unchanged-save and edited-save versions on Linux.

## Run pair comparisons on Linux

Use a checkout containing the current `research/compare_pair.py`, Python
3.11 or newer, and `zstd` on PATH. Install dependencies into a virtual
environment, using your distribution's package manager for Python's venv support
and zstd if necessary:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python research/compare_pair.py /path/to/version1.ma /path/to/version2.ma > pair-results.json
```

The script only reads the two inputs, writes temporary files, and prints JSON.
It uses memory proportional to input and chunk payload sizes, so start with
small scenes. It compares raw CDC payloads and, if installed, zstd independent
files and a patch; it does not call the broken DCC-aware ingest path. It checks
target reconstruction byte-for-byte. The JSON includes SHA-256 hashes, sizes,
counts and timing, but no scene contents or filenames. Hashes can still be
sensitive identifiers; review before sharing. It does not measure real disk
allocation or full store overhead. Test with copies and keep originals.

If your friends can provide versions, the most useful set is an unchanged
re-save followed by a version with one known keyframe edit. Record Maya version,
whether ASCII compression is enabled, file sizes, and whether the scene depends
on references or plug-ins. Sharing the JSON is sufficient for a first review;
the underlying files can remain private.

## Reproduce the public sample experiment

Run from a scratch directory on Linux, after setting up the virtual environment
above. The script below aborts if upstream changes the file or edit location.

```sh
curl -fL 'https://raw.githubusercontent.com/Autodesk/maya-usd/dev/test/testSamples/rhino_rig/anim_001.ma' -o rhino-v1.ma
printf '%s  %s\n' b3ee1e38965e3ed30b90970582b9679650c820e95c5c2ff264ba03fd89625a45 rhino-v1.ma | sha256sum -c -
python - <<'PY'
from pathlib import Path
data = Path('rhino-v1.ma').read_bytes()
old = b'13 0.073889406051018708'
new = b'13 0.073889406051018709'
assert data.count(old) == 1
Path('rhino-v2-controlled.ma').write_bytes(data.replace(old, new, 1))
PY
python /path/to/chimera-chunker-trainer/research/compare_pair.py rhino-v1.ma rhino-v2-controlled.ma
```
