# DCC and interchange format references

## Blender

* [Blender DNA documentation](https://developer.blender.org/docs/features/core/dna/):
  how the saved schema describes structures in `.blend` files.
* [Blender file header source](https://github.com/blender/blender/blob/main/source/blender/blenloader_core/BLO_core_blend_header.hh)
  and [block-header source](https://github.com/blender/blender/blob/main/source/blender/blenloader_core/BLO_core_bhead.hh):
  versions, endianness and block layouts. `main` changes over time: pin a commit
  for a particular investigation.
* [Blender file writer source](https://github.com/blender/blender/blob/main/source/blender/blenloader/intern/writefile.cc):
  trace how the currently inspected version emits compressed frames and the
  seek table. Older versions can behave differently.
* [Blender file compatibility guidance](https://developer.blender.org/docs/handbook/guidelines/compatibility_handling_for_blend_files/)
  and [Blender 5.0 core release notes](https://developer.blender.org/docs/release_notes/5.0/core/):
  versioning, schema evolution and larger block formats.
* [Our Blender format notes](../research/blender-format-reference.md) and
  [compression-source investigation](../research/blender-compression-source.md).

## Maya

* [Maya file command — Autodesk](https://help.autodesk.com/cloudhelp/2016/ENU/Maya-Tech-Docs/Commands/file.html):
  save, compression and referencing flags. Check the corresponding manual for the
  Maya version in use.
* [Maya scene referencing and ASCII files — Autodesk](https://help.autodesk.com/cloudhelp/2026/ENU/Maya-ManagingScenes/files/GUID-7BF2FD1A-3521-4292-89C2-2D388B686F7F.htm):
  why `.ma` can be inspected as text and why referenced assets matter.
* [Maya encoding considerations — Autodesk](https://help.autodesk.com/cloudhelp/2022/ENU/Maya-GettingStarted/files/GUID-88109151-076A-4AB1-836A-85370B32A256.htm):
  avoid assuming all ASCII files use the same text encoding.

## Other formats

* [Our DCC format survey](../research/dcc-formats-survey.md) — Houdini, 3ds Max,
  FBX, Alembic, OpenUSD and Nuke, including links to vendor documentation.
* [OpenUSD USDZ specification](https://openusd.org/release/spec_usdz.html):
  package structure and constraints.
* [Alembic documentation](https://docs.alembic.io/): baked geometry caches
  versus editable procedural scene graphs.
