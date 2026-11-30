# Storage and compression references

## Start here

* [FastCDC paper and presentation resources — USENIX](https://www.usenix.org/conference/atc16/technical-sessions/presentation/xia):
  content-defined boundaries, Gear hashing and the size/throughput tradeoff.
  The page includes paper and presentation media; our code is FastCDC-like,
  not a verified reproduction of the paper.
* [Zstandard as a patching engine — Zstandard project](https://github.com/meta/zstd/wiki/Zstandard-as-a-patching-engine):
  `--patch-from`, using a previous file as a reference, and reconstruction.
* [Zstandard seekable format specification](https://github.com/meta/zstd/blob/dev/contrib/seekable_format/zstd_seekable_compression_format.md):
  frame entries, sizes and seek table layout. Applicable only to supported
  seekable streams; not every compressed Blender file has this table.
* [BLAKE3 reference implementation](https://github.com/BLAKE3-team/BLAKE3):
  the cryptographic digest used for original-byte CAS chunks.

## Storage systems and prior work

* [Redundancy Elimination within Large Collections of Files — USENIX 2004](https://www.usenix.org/legacy/event/usenix04/tech/general/full_papers/kulkarni/kulkarni_html/):
  content-defined chunking, exact duplicates and delta compression together.
* [Sparse Indexing — USENIX FAST 2009](https://www.usenix.org/legacy/event/fast09/tech/full_papers/lillibridge/lillibridge_html/index.html):
  locality, sampling and indexing at scale.
* [Delta Compressed and Deduplicated Storage — USENIX HotStorage 2012](https://www.usenix.org/conference/hotstorage12/workshop-program/presentation/shilane):
  combining exact deduplication and similarity-based deltas.
* [Zstandard compression-format specification](https://github.com/meta/zstd/blob/dev/doc/zstd_compression_format.md):
  use when investigating frame structure and independent decoding.

For Chimera's implementation, read [raw chunking](../dcc_chunker/chunk_core.py),
[original-byte DCC boundaries](../dcc_chunker/dcc_boundaries.py), and
[manifest/reassembly](../dcc_chunker/builder.py) alongside the documents.
