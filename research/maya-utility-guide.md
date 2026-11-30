# Maya comparison utility

## Convert versioned Maya Binary publishes on Linux

Copy [maya_mb_versions_to_ma.py](maya_mb_versions_to_ma.py) to the workstation,
for example to your home directory. In the studio's Maya shell, open a terminal
in the directory containing `v001` through `v021` and run:

```sh
python3 ~/maya_mb_versions_to_ma.py . --dry-run
mayapy ~/maya_mb_versions_to_ma.py .
```

Use the Python 3 `mayapy` executable supplied with the Maya installation used
for the shot. If it is outside your PATH, invoke it by its full path. To use a
specific Maya project, append `--project "/path/to/project"` (the directory
containing `workspace.mel`). Use the same plug-ins and asset mounts as the
artist. The default output is
`/home/kartikey.sinha/Desktop/local-git-repos/ma-versions`. For example,
`v003/scenes/shot.mb` becomes `ma-versions/v003/scenes/shot.ma`.
Use `--dest` to choose a separate output root for another shot.

The script discovers every `.mb` recursively within the numbered folders.
For each file Maya opens the binary, saves an uncompressed ASCII scene in the
destination directory, and reopens it with scene script-node execution disabled.
It publishes the checked file under the final name using a hard link on the
destination filesystem. Existing outputs are skipped without revalidation.
Version folders containing no binary scenes and failed conversions are
reported, with a nonzero exit status. After fixing a missing dependency, rerun
the command to process outstanding files. Review Maya's warnings and check one
representative conversion in the studio environment, including referenced rigs
and a known animated frame. The original binaries remain the source records.

For dedup benchmarks label these files **ASCII conversions of binary publishes**.
Maya generates fresh headers on save, which can include the temporary scene
name and save time. Storage results describe these specific ASCII files.
Compare restored bytes to the converted `.ma` used at ingest. [Autodesk file command](https://help.autodesk.com/cloudhelp/2026/ENU/Maya-Tech-Docs/CommandsPython/file.html)

## Which workflow to run on Linux

With only Python 3.8+ on the scene machine, use the standalone command below
to get a fixed-block baseline. With the current repository and its dependencies
on that machine, use the following command from the checkout to measure the
actual Maya-aware chunker and content-addressed store (CAS).

```sh
python3 research/benchmark_version_store.py --mode dcc \
  /path/to/scene_v001.ma /path/to/scene_v002.ma > maya-store.json
```

On a plain UTF-8 `.ma`, the store uses original byte offsets at lines such as
`createNode animCurve` and `setAttr` key arrays. On seekable compressed Blender
files, it uses compression-frame boundaries. Both paths store original chunks
by BLAKE3 and restore them in manifest order. A gzipped `.ma.gz` takes the raw
byte chunking fallback in the store. The standalone utility can still inspect
its decompressed text and compares the original gzip bytes.

For the store benchmark, look at `archive_growth_bytes` for the second and
later versions and `restore_exact` for every version. The benchmark uses a
temporary store. To keep a rebuilt scene for Maya, follow the persistent
ingest/build commands and edit-save-reopen check in the
[scene history workflow](scene-history-workflow.md#prove-an-artist-can-continue-working).

## Purpose

`maya_compare_standalone.py` is a self-contained Python 3.8+ script: copy that
single file to the Linux machine with your scenes. It requires neither Maya,
this repository, pip packages nor internet access. Optionally install the
`zstd` command on that machine to add lossless patch measurements.

It reads original file bytes and compares each adjacent pair in the order you
provide. It also inspects simple Maya-looking lines, decompressing whole-file
gzip when its signature is present. Autodesk's
[`file -compress` documentation](https://help.autodesk.com/cloudhelp/2016/ENU/Maya-Tech-Docs/Commands/file.html)
identifies gzip as an option; this does not establish how every plug-in or
Maya version writes compressed data. Unsupported containers are not decoded.
This is a byte comparison and line-count heuristic, not a Maya parser, scene
viewer, or semantic comparison; it never opens or executes scenes in Maya.

## Steps

1. Choose two or more **versions of the same scene**, ordered from oldest to
   newest. Start with copies of a few small files. An unchanged re-save and an
   artist-edited save are useful; unrelated scenes answer a different question.
2. Copy `maya_compare_standalone.py` onto the Linux machine, for example into
   `~/maya-dedup-test/`. Check `python3 --version` (3.8 or newer).
3. Run the following with your actual paths. Write the report to a new filename
   outside your input files. Shell `>` replaces an existing output file.

   ```sh
   python3 ~/maya-dedup-test/maya_compare_standalone.py \
     '/path/to/scene_v001.ma' '/path/to/scene_v002.ma' \
     > ~/maya-dedup-test/report.json
   ```

   For a sequence, append further filenames in chronological order; the report
   contains pairs 1→2, 2→3, and so on. Paths with spaces need quotes. Filenames
   ending in `.ma.gz` are accepted too. Do not use a wildcard unless its order
   is definitely chronological and all files belong to the same scene.
4. Optional: if `zstd --version` works, add `--zstd` before the filenames. It
   measures independent compressed copies and a patch from the original base,
   and checks the reconstructed target hash. This creates temporary compressed
   copies, a patch and a restored target, potentially requiring several times
   the inputs' disk space under the system temporary directory. It can take time.
5. Review the JSON before sharing. It contains file sizes, SHA-256 fingerprints,
   Python version, counts and timings. It does not intentionally include filenames,
   paths, node names, reference paths or scene content. Fingerprints and size
   patterns may still be sensitive identifiers. The scene files remain local.
6. Tell us the Maya version, approximate nature of the edits, whether the files
   are animation scenes or rigs, whether they use references, and whether they
   were compressed. If you cannot disclose details, approximate descriptions
   are fine. Share the report if your permissions allow it.

## Reading the report

`files_in_argument_order` describes each input; pair indices start at 1. The
line counts are approximate: Maya commands and attributes can span lines, and
binary or nonstandard content may be misclassified. `decoded_bytes` reflects
gzip decompression for inspection; the comparison always uses **original
on-disk bytes**, including compressed bytes when the input is gzip.

`fixed_blocks` compares raw 16 KiB, 64 KiB and 1 MiB blocks. For a given size,
`target_reused_from_base_bytes` counts target bytes whose complete block is
present in the base. `target_new_unique_payload_bytes` counts unique target
blocks absent from the base, including within-target reuse. For a nonempty
target, an approximate incremental raw-payload saving is
`1 - target_new_unique_payload_bytes / target_file_bytes`. The base must be
stored too. Metadata, block packing, actual filesystem usage and compression
are excluded. Fixed blocks can lose reuse after inserted bytes shift offsets;
these measurements are baselines, not the proposed final algorithm.

`target_reconstruction_sha256_matches` verifies a simulated reconstruction of
original target bytes for each comparison. It does not create a persistent
archive or test whether Maya opens the file. With `--zstd`, the patch check
really decompresses the temporary patch using the exact base. Each zstd result
is a separate pairwise baseline, not a multi-version store.

The script rereads files multiple times and keeps block hashes in memory. Use
stable copies that are not being saved during the run; the script checks hashes
again before reporting. A failed optional zstd operation is reported as failed,
and is not a saving. With very large files or huge single text lines, runtime
and memory use may be substantial. No Maya software is required.
