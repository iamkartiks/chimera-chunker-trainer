# Formats, compression and deduplication

## Maya ASCII

A `.ma` scene is a text representation containing scene commands, nodes,
attributes, connections, references and potentially plug-in or script content.
Autodesk distinguishes Maya ASCII files from ordinary MEL scripts even though
both are text; treating a scene as arbitrary MEL is not a safe parser strategy
([Autodesk](https://help.autodesk.com/cloudhelp/2016/ENU/Maya/files/GUID-FA813AD0-A947-45C4-9034-357E26C13D1C.htm)).
Keyframe edits may affect animation-curve attributes; saving may also change
metadata, formatting or ordering. The extent of those changes is an empirical
question for each Maya version and workflow. References and external caches
can be separate files, so a scene file alone may not capture a whole project.

Maya has an ASCII file compression setting
([Autodesk preferences](https://help.autodesk.com/cloudhelp/2017/ENU/Maya/files/GUID-8E332DD5-879C-4AFD-8C6C-7C403FEF310F.htm));
do not assume every file named `.ma` is directly usable as UTF-8 text. Encoding
can also vary ([Autodesk](https://help.autodesk.com/cloudhelp/2022/ENU/Maya-GettingStarted/files/GUID-88109151-076A-4AB1-836A-85370B32A256.htm)).
Detect actual input, retain the original bytes and test compressed and
non-UTF-8 cases. This research did not inspect the compression implementation
of Maya or reverse-engineer Maya binaries.

## Blender

Blender is open source, so its code provides stronger evidence than guessing
from binary output. A `.blend` contains structured blocks, schema information
(DNA), and references used to reconstruct the data graph. Header and block
formats vary by file version and ABI; Blender's
[header implementation](https://github.com/blender/blender/blob/main/source/blender/blenloader_core/BLO_core_blend_header.hh)
and [low-level reader](https://github.com/blender/blender/blob/main/tools/modules/blendfile.py)
are useful starting points. Blender documents that the data model is stored
in the file and that compatibility involves versioning code
([Blender](https://developer.blender.org/docs/handbook/guidelines/compatibility_handling_for_blend_files/)).
Files can be compressed; the repository supports gzip and Zstandard decoding.
Compression and pointer-like values can change many bytes even for a small
scene change. Their real impact must be measured on saved versions.

Decompressing two files may reveal common content, but simply recompressing
the result does not guarantee the exact original compressed bytes. A lossless
store must retain a reversible representation of the original stream. Pointer
rewriting requires a complete, version-correct mapping of all references;
otherwise relationships can break. It is experimental here and not a starting
point for a correctness-first store.

## Techniques and tradeoffs

* **Compression** exploits repetition within data; compressing each version
  separately is an essential baseline. Zstandard is a general lossless codec.
* **Content-defined chunking** identifies reusable byte-identical regions even
  after insertions. Smaller chunks may recover more reuse, but need more hashes,
  index entries, metadata and I/O. FastCDC is a published Gear-based method
  ([USENIX paper](https://www.usenix.org/conference/atc16/technical-sessions/presentation/xia)).
* **Format-aware boundaries** can keep an edit local while storing original
  bytes. Boundaries must be stable, preserve every byte and remain bounded in
  number. Maya statements may span lines and contain quoted content, so a
  line regex is an experiment, not a full parser.
* **Delta compression** encodes a new file relative to a base. Zstandard's
  [`--patch-from`](https://github.com/facebook/zstd/wiki/Zstandard-as-a-patching-engine)
  is a useful external baseline; a base must remain available for restore and
  long chains increase restore and retention complexity. Compare independent
  snapshots, bounded chains and changed-chunk deltas.

Use an adaptive design only if measurements justify it: preserve raw bytes,
identify stable ranges, deduplicate exact chunks, consider a bounded delta for
unmatched similar chunks, and compress stored payloads. Store a full chunk when
the delta plus its metadata is larger. Persist algorithm/version and base
identifiers, verify hashes, and periodically materialize independent bases.

## Filesystem implications

One file per tiny chunk can inflate allocation and slow metadata operations.
Packed chunk containers plus an index may help, but require crash-safe writes,
garbage collection, integrity checks and concurrency design. Copy-on-write
reflinks, snapshots, filesystem compression and block-level dedup vary by
filesystem and deployment; measure actual allocated bytes and state whether
such features are enabled. Never count a rebuilt full copy as free storage.
Logical file sizes, stored payload, manifests/indexes, temporary data and
physical allocated bytes answer different questions.

## Reverse-engineering tool

The supplied link is a [GitHub topic](https://github.com/topics/reverse-engineer-anything),
not itself a single repository. [REA](https://github.com/morluto/rea) is an
MCP/CLI toolkit for inspecting applications and can use external native
analysis tools. It was reviewed, not installed or run: no Maya executable was
available, and public Blender source plus controlled file comparisons are a
more direct starting point. Native investigation may be useful later for a
specific unresolved, authorized question; it is not evidence of a discovered
Maya compression algorithm here.
