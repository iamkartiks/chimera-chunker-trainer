# Blender file structure and decoding reference

## Layers

The filesystem stores a `.blend` as raw bytes. An optional compression layer
may wrap a serialized Blender file. Inside that stream are a header and a series
of typed blocks, including scene data, a DNA schema and an end marker. Blender
may also link external assets; a `.blend` alone does not necessarily contain
every dependency. The actual format and supported conversions depend on the
Blender release.

## Header and byte order

Blender's [header definition](https://github.com/blender/blender/blob/main/source/blender/blenloader_core/BLO_core_blend_header.hh)
specifies a legacy 12-byte header: `BLENDER`, a 32/64-bit pointer-size marker,
an endianness marker, and three ASCII version digits. For example,
`BLENDER-v302` identifies a legacy little-endian, 64-bit Blender 3.02 file.
The newer low-level format uses a 17-byte header and `LargeBHead8` blocks; the
format identifier is `01`, while `17` is the header length. The Blender version
and low-level format version are separate fields.

[Blender 5.0 release notes](https://developer.blender.org/docs/release_notes/5.0/core/)
describe the large-buffer format and state that Blender 4.5 LTS can load it.
The 5.0 release notes also say compression on save became enabled by default.
Never infer the precise layout from a filename or major version alone: inspect
the actual decoded header. Header documentation is a moving source; pin the
Blender revision in any experiment.

## Blocks, identity and DNA

Legacy blocks have a four-byte code, payload length, old address identifier,
schema index, element count and payload. Pointer size and byte order come from
the header. `DNA1` contains the saved schema used to interpret structures; an
`ENDB` record closes the block stream. The newer header changes block-header
layout and length representation. Read the actual
[block definitions](https://github.com/blender/blender/blob/main/source/blender/blenloader_core/BLO_core_bhead.hh)
before implementing a parser.

Old address identifiers and references connect the data graph. They must not be
blindly zeroed or treated as meaningless; the corresponding references must
remain consistent. Blender's [compatibility guide](https://developer.blender.org/docs/handbook/guidelines/compatibility_handling_for_blend_files/)
explains how file DNA and versioning support compatibility. Block boundaries
are storage structures, not guaranteed one-to-one mappings to artist objects.
Binary integers are decoded according to endianness and field type; block
payloads may contain strings, arrays, nested structures or opaque content.

## Compression and reversible storage

For the source version inspected, Blender's Zstandard writer emits independent
compressed frames and a seek table; see [compression source notes](blender-compression-source.md).
Older files can use gzip. Identify the wrapper by magic bytes, not extension.
When decoding, consume all frames and recognize any seek-table metadata.
Exact byte reconstruction requires preserving the original compressed frames
and other bytes or an equivalent reversible representation. Decompression and
recompression alone do not guarantee identical compressed output.

The current repository code has documentation claiming legacy gzip begins at
byte 12; Blender's own [reader example](https://github.com/blender/blender/blob/main/doc/blender_file_format/BlendFileReader.py)
instead detects a gzip-wrapped whole file. The current `_decompress` handles
gzip only after byte 12, so whole-file gzip is a compatibility gap to verify
and fix before relying on that path. Other parser assumptions and pointer
rewriting also require verification against real files; no claim of complete
Blender compatibility is made here.

## Actual public example inspected

[TeaHands' slime animation](https://opengameart.org/content/very-simple-slime-monster)
is listed as CC0 and described by its creator as containing a basic animation.
We downloaded the single file to temporary storage; it is not bundled here.
Its SHA-256 is `2fd99dad6dd9c0ec12a396d9f30d86139a2a4544442de8a97776d0f7c526af61`,
size 847,336 bytes. It begins `BLENDER-v302`, is uncompressed and uses legacy
64-bit little-endian headers. The existing project's experimental block walker
observed 2,040 blocks including one `DNA1` and an `ENDB`, with no bytes after
the end record. This confirms a basic structural parse only. We did not open it
in Blender, validate the animation, or produce a second version.

## Next controlled experiment

With Blender installed here, create or load licensed examples and save a base,
an unchanged re-save, and one version with a controlled keyframe change, for
both compressed and uncompressed output. Record Blender and OS versions,
save options and file hashes. Compare raw blocks, compressed-frame hashes,
decoded content, and original-byte restoration. Measure both incremental and
total storage including metadata. Then compare against general-purpose
compression and patches. Real artist-created version histories remain necessary
to judge whether the controlled behavior generalizes.
