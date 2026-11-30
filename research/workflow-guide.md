# How the scene deduplication experiments work

Open the [interactive motion walkthrough](dedup-workflow-demo.html) in a web
browser. It is a self-contained local HTML file: use Play or the step buttons
to follow an illustrative Blender example. The blocks and sizes in the visual
are simplified; the measured results live in the benchmark documents below.

## The workflow

1. **Collect versions.** A base and target are two original scene files. For
   controlled tests, save an unchanged version and versions with documented
   animation, object, geometry or material changes.
2. **Inspect the format.** Blender files may be raw, gzip or Zstandard. The
   current frame experiment handles seekable Zstandard input and separates
   compressed frames from the seek table. Maya ASCII is handled by a separate
   standalone comparison script, including gzip inspection.
3. **Find reuse and candidate patches.** Compare exact compressed frames. For
   changed frames, try raw storage, a compressed-frame patch, and a patch of
   decoded frame data with a correction to restore original compressed bytes.
   Also compare a patch of the entire original compressed file.
4. **Choose and measure.** The research benchmark chooses the smallest verified
   frame candidate and compares it with whole-file patch and original-file
   storage. Include the base, manifests, index, actual disk usage and resource
   costs when assessing a real storage design; our current figures are payload
   estimates and exclude these overheads.
5. **Restore and verify.** Apply the selected patches to the correct base,
   restore the original target seek table, and compare the reconstructed
   target's SHA-256 with the original. Decoded-frame corrections require the
   exact same intermediate recompression output. Verify application behavior
   separately by opening restored scenes in the appropriate DCC.

The code currently performs temporary benchmark experiments; it does **not**
yet implement a durable, production-ready archive. Some historical DCC-aware
paths change original bytes and have known correctness problems described in
[findings](findings.md).

## What each technique contributes

* **Compression** reduces repetition in data. The Blender files in our
  benchmark were already compressed before our comparison.
* **Deduplication** reuses identical bytes, such as identical compressed frames.
* **Content-defined chunking** identifies variable-sized chunks using their
  content. Unlike the frame-based prototype, it does not require Blender frame
  boundaries. A match still requires identical bytes.
* **Delta compression** represents a new byte stream relative to a base.
  Bases must remain available for restoration.
* **Decoded patches and corrections** use similarities in decompressed data but
  retain extra information to recover the original compressed stream. This can
  be more expensive than directly patching compressed data; recompression
  compatibility is a real dependency.

## Measurements and references

* [Larger Blender benchmark and interpretation](blender-complex-benchmarks.md)
* [Blender file-format and compression reference](blender-format-reference.md)
* [Maya utility instructions](maya-utility-guide.md)
* [Research index](README.md)
