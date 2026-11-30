# DCC and interchange formats: initial survey

This is a starting map, not a claim that Chimera supports these formats or that
their internal compression has been reverse-engineered. All formats need exact
byte restoration, tests across versions, and accounting for referenced assets.

| Format | What it represents | Relevance to a storage experiment |
| --- | --- | --- |
| Maya `.ma` | Text scene representation; can be gzip-compressed when saved | Text boundaries and deltas are testable, but encodings, plug-ins, references and exact original bytes matter. Maya's `.mb` is a separate binary representation. [Autodesk](https://help.autodesk.com/cloudhelp/2025/ENU/Maya-Interoperability/files/GUID-0FC71966-8701-409F-854D-582FFACEC5DE.htm) |
| Blender `.blend` | Native scene with blocks and embedded DNA; may be compressed | The tested seekable-Zstandard files expose frame boundaries. Other versions and gzip/uncompressed inputs require different paths. [Blender compatibility](https://developer.blender.org/docs/handbook/guidelines/compatibility_handling_for_blend_files/) |
| Houdini `.hip`, `.hiplc`, `.hipnc` | Native scene files with license-dependent variants | Measure real version pairs and external caches/assets; do not assume an undocumented container or treat license variants as interchangeable. [SideFX license FAQ](https://www.sidefx.com/faq/question/houdini-engine-for-game-studios-1/) |
| Houdini `.hda`, `.otl` | Digital asset library | SideFX describes a binary archive with sections, metadata and blobs. Its `hotl` utility exposes contents; extracted content alone will not necessarily recreate exact archive bytes. [SideFX hotl](https://www.sidefx.com/docs/houdini/ref/utils/hotl.html) |
| 3ds Max `.max` | Native scene containing geometry, materials, animation etc. | External XRefs and bitmaps are not embedded automatically. No internal-compression conclusion has been established here. [Autodesk](https://help.autodesk.com/cloudhelp/2022/ENU/3DSMax-Reference/files/GUID-88DE2443-6869-4820-973A-10E7695B6DE6.htm) |
| FBX `.fbx` | 3D interchange used by Maya, MotionBuilder and others | Binary and ASCII share the extension; inspect format and exporter version. Embedded media and exporter options affect storage. [Autodesk](https://help.autodesk.com/cloudhelp/2017/ENU/FBX-Developer-Help/files/GUID-274163DA-9E89-4DCC-8AF6-10B0C498582E.htm) |
| Alembic `.abc` | Baked geometry and animation caches | Different from an editable rig: test time samples, cache size and simulated edits. [Alembic](https://docs.alembic.io/) |
| OpenUSD `.usda`, `.usdc`, `.usd`, `.usdz` | Scene description and interchange, potentially layered/referenced | USDA is text and USDC binary; `.usd` needs actual format detection. USDZ is a zero-compression ZIP package under the current specification, with format/alignment constraints; contained images can still be compressed. [OpenUSD USDZ specification](https://openusd.org/release/spec_usdz.html), [OpenUSD FAQ](https://openusd.org/release/usdfaq.html) |
| Nuke `.nk` | Compositing script referencing media | Treat the script and external sequences as separate versioned assets; first obtain representative examples. [Foundry command-line documentation](https://learn.foundry.com/nuke/content/comp_environment/configuring_nuke/command_line_operations.html) |

USD and Alembic are interchange/cache formats rather than DCC applications.
Scene semantics do not guarantee a complete asset bundle: textures, simulation
caches and linked libraries may live separately. For each extension, collect
same-tool same-version no-op saves, small and large edits, app/version/plugin
metadata and complete dependency lists. Start with format-agnostic exact
storage and generic baselines; add an adapter only when observed results and a
reversible design justify it.
