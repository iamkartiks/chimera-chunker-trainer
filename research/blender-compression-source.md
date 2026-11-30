# Blender compression: source-code investigation

This is a source reading of Blender's moving `main` branch on 2026-11-02,
not an experiment on files saved by Blender. Details can differ in released
or older versions. Source: Blender's
[`writefile.cc`](https://github.com/blender/blender/blob/main/source/blender/blenloader/intern/writefile.cc).

## What the writer does

When the Zstandard writer is used, the scene serializer supplies buffered
uncompressed bytes to `ZstdWriteWrap`. Each write schedules a task that calls
the public `ZSTD_compress` function at compression level 3. Tasks may run in
parallel, but the resulting frames are written in their original order. This
is standard Zstandard compression; the Blender source shown calls the library
rather than implementing a new compression codec.

The code defines a 1 MiB chunk size and a 2 MiB buffer for this path. Its own
comments say frames average about 1 MiB, with smaller trailing pieces; do not
assume every frame is exactly 1 MiB or corresponds to one object or animation
curve. Exact boundaries depend on how the serializer feeds the writer.

At the end, the current writer appends a skippable Zstandard seek-table frame.
It records each frame's compressed and uncompressed sizes, frame count and
footer, following the upstream
[seekable format](https://github.com/facebook/zstd/blob/master/contrib/seekable_format/zstd_seekable_compression_format.md).
The writer currently sets the seek-table checksum flag to zero. Blender's code
comments say externally compressed files without a seek table may still open,
but seeking is not supported in that case. That statement is about this source
version, not a guarantee for every Blender release or malformed file.

The outer compression is distinct from the `.blend` scene structure inside it:
blocks and the DNA schema represent scene data and relationships. A file can
also be uncompressed. Blender's
[file reader interface](https://github.com/blender/blender/blob/main/source/blender/blenloader_core/BLO_core_file_reader.hh)
explicitly describes optional compression; older gzip files need separate
compatibility handling.

## What this suggests for deduplication

Independent frames offer a candidate lossless strategy: identify exact compressed
frame byte sequences across versions, store each unique frame and retain their
original order and all remaining bytes, including the original seek table. This
can restore the exact compressed file without guessing how to recompress it.
Whether it saves space depends on actual frame stability; a scene edit can alter
serialization, frame boundaries, pointer-like values or compressed bytes. The
seek table itself may change. None of these savings have been measured yet.

For frames that differ, compare a delta of the original compressed bytes against
a full compressed frame. Another research option is to use decompressed data to
find similarity, but exact reconstruction then needs the original compressed
representation or a provably reversible encoding of it. Recompressing decoded
data is not by itself proof that the original file bytes are recoverable.

The next experiment should generate unchanged-save and one-keyframe-edit pairs
with the same released Blender version, in both compressed and uncompressed
mode. Record file and frame hashes, frame sizes and shifts, matching compressed
and uncompressed ranges, total payload plus index costs, and exact reconstruction.
Open restored scenes and check animation. Repeat across versions and assets.
Do not extrapolate a result from one `main` branch implementation to all files.

## Maya status

Maya is proprietary; Blender is the open-source application. We have not
traced or reverse-engineered Maya's compression implementation. Autodesk
documents an ASCII compression option, but that alone does not identify the
algorithm. The Autodesk sample used in our previous experiment was uncompressed
text, and the Zstandard patch measured there was our external storage baseline,
not a finding about Maya's internal compression.
