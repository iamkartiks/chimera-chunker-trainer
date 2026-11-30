# Chimera Chunker

Chimera Chunker is an experimental content-defined chunking library for versioned
VFX assets. It currently focuses on:

- Maya ASCII (`.ma`)
- Blender (`.blend`)

It experiments with format-aware boundaries and content-defined chunking while
storing original bytes as BLAKE3-addressed chunks. Canonicalization remains a
separate, potentially lossy analysis path.

The project is early-stage. Test reconstructed files in the target DCC before
using it with production assets.

**Storage contract:** CLI and store DCC-aware paths use boundaries on original
bytes, falling back to raw CDC for unsupported layouts. The legacy Python API
`chunk_dcc_file()` canonicalizes and returns metadata for transformed bytes;
it must not be used to slice original files. See the [research findings](research/README.md).

## Why it exists

An artist may save a large scene many times while changing only one control,
mesh, or animation curve. Traditional fixed-block deduplication can miss the
unchanged content because metadata changes and shifted byte offsets alter many
blocks.

Chimera processes a file before chunking:

```text
┌──────────────────────┐
│ Maya or Blender file │
└──────────┬───────────┘
           │
           ▼
┌──────────────────────────────┐
│ Original bytes               │
│ No content transformation    │
└──────────┬───────────────────┘
           │
           ▼
┌──────────────────────────────┐
│ Semantic boundary extraction │
│ Maya lines / Blender frames  │
└──────────┬───────────────────┘
           │
           ▼
┌──────────────────────────────┐
│ FastCDC boundary selection   │
│ Forced cuts + rolling hash   │
└──────────┬───────────────────┘
           │
           ▼
┌──────────────────────────────┐
│ BLAKE3-addressed chunks      │
└──────────────────────────────┘
```

## What is supported

### Maya ASCII

For UTF-8 Maya ASCII, the storage path finds boundaries in the original bytes
around selected scene structures. Unsupported encodings fall back to raw CDC.
The separate legacy analysis canonicalizer changes or discards data.

Maya binary (`.mb`) is not supported.

### Blender

The storage path recognizes seekable Zstandard frame boundaries and some raw
Blender block boundaries without altering the original bytes. Other layouts
fall back to raw CDC. The separate analysis canonicalizer is experimental.

Pointer rewriting is experimental and disabled by default.

## Installation

Requires Python 3.9 or newer.

```bash
git clone https://github.com/iamkartiks/chimera-chunker-trainer.git
cd chimera-chunker-trainer
python -m pip install -e .
```

For development:

```bash
python -m pip install -e ".[test]"
pytest tests/
```

## Quick start

Compare two Maya or Blender versions using DCC-aware chunking:

```bash
python -m dcc_chunker compare \
  /path/to/asset_v001.ma \
  /path/to/asset_v002.ma \
  --dcc
```

Chunk a file and print its chunk metadata:

```bash
python -m dcc_chunker chunk /path/to/asset_v002.ma --dcc
```

Use the Python API:

```python
from dcc_chunker import ChunkingConfig, chunk_dcc_original_file

config = ChunkingConfig(
    min=256 * 1024,
    avg=1024 * 1024,
    max=4 * 1024 * 1024,
)

chunks = chunk_dcc_original_file("/path/to/asset_v002.ma", cfg=config)

for chunk in chunks:
    print(chunk.offset, chunk.size, chunk.content_hash)
```

## Understanding the metrics

- **Reused chunks**: how many chunks in the newer file have hashes already
  present in the older file.
- **Dedup percentage**: the percentage of the newer file's chunk bytes that can
  be reused instead of stored again.

Higher values are better, but results vary with file structure, save behavior,
chunk configuration, and the actual edit.

## Chunk storage and rebuild

The builder module can store chunk payloads, write a manifest, and reconstruct a
file:

```text
┌──────────────┐     ┌─────────────────┐
│ Source file  │────▶│ Ordered chunks  │
└──────────────┘     └────────┬────────┘
                              │
                    ┌─────────┴─────────┐
                    ▼                   ▼
             ┌─────────────┐     ┌─────────────┐
             │ Chunk store │     │  Manifest   │
             │ hash → data │     │ order/size  │
             └──────┬──────┘     └──────┬──────┘
                    └─────────┬───────────┘
                              ▼
                     ┌─────────────────┐
                     │ Rebuilt file    │
                     │ hash-verified   │
                     └─────────────────┘
```

Raw-file round trip:

```bash
python -m dcc_chunker chunk /path/to/scene.ma \
  --out-dir ./chunks \
  --manifest ./scene.manifest.json

python -m dcc_chunker build \
  --manifest ./scene.manifest.json \
  --chunks-dir ./chunks \
  --output ./rebuilt_scene.ma
```

Always verify the rebuilt file's hash and open it in Maya or Blender before
depending on it. DCC-aware storage and rebuild remain experimental.

## Optional ML rule compiler

The `ml/` directory contains an offline Maya-focused workflow that learns
candidate regex boundaries from pairs of Maya ASCII versions:

```text
┌────────────┐   ┌───────────────┐   ┌──────────────┐
│ pairs.json │──▶│ Mine anomalies│──▶│ Train locally│
└────────────┘   └───────────────┘   └──────┬───────┘
                                            ▼
                                  ┌──────────────────┐
                                  │ Validate rules   │
                                  └────────┬─────────┘
                                           ▼
                                  ┌──────────────────┐
                                  │ ruleset.json     │
                                  └──────────────────┘
```

The model is not used in the production chunking path. Only validated,
deterministic regex rules are loaded at runtime.

See [`ml/README.md`](ml/README.md) for setup and usage.

## Canonicalization research configuration

These options affect the legacy canonicalization analysis path; they do not
alter bytes in `chunk_dcc_original_file()` or CLI/store DCC-aware ingestion.

Maya options:

- `CHIMERA_MA_FLOAT_QUANTIZE=1`: enable float quantization.
- `CHIMERA_MA_FLOAT_DECIMALS=5`: configure quantization precision.
- `CHIMERA_MA_PLUGIN_PAYLOAD_NORMALIZE=1`: normalize selected plug-in payloads;
  currently enabled by default. Set to `0` to disable it.

Blender options:

- `CHIMERA_BLEND_PTR_RENUMBER=1`: enable experimental DNA-guided pointer
  renumbering.
- `CHIMERA_BLEND_ZERO_OLD_PTR=1`: zero header pointers for measurement only;
  this can make a file non-loadable and should not be used for production
  reconstruction.

## Current limitations

- Early-stage and tested on a limited set of assets.
- Maya binary (`.mb`) is unsupported.
- Blender pointer renumbering requires broader compatibility testing.
- Deduplication ratios vary; benchmark results from one asset should not be
  generalized to an entire studio.
- A missing or corrupted shared chunk can prevent reconstruction of every
  manifest that references it. Production use requires replication, scrubbing,
  backups, and recovery procedures.
- DCC-aware storage uses original bytes; canonicalization analysis is separate
  and can lose or change scene data.
- The local store is experimental: ingest is not a crash-safe transaction and
  stats exclude manifests, filesystem allocation and reconstructed copies.

## Project layout

```text
dcc_chunker/
  chunking.py              Compatibility exports
  chunk_core.py            Raw FastCDC-like chunking and hashing
  dcc_boundaries.py        Original-byte DCC boundary detection
  dcc_analysis.py          Legacy canonicalized analysis
  registry.py              File-type routing
  builder.py               Manifests, chunk storage, reconstruction
  store.py                 Multi-version deduplicated store
  maya/canonicalize.py     Maya ASCII normalization and anchors
  blender/canonicalize.py  Blender parsing and anchors
  blender/sdna.py          Blender SDNA parser
ml/
  README.md                Offline rule-compiler workflow
tests/                     Unit and round-trip tests
```

For implementation details, see [`ARCHITECTURE.md`](ARCHITECTURE.md).

## Contributing

Issues, reproducible test cases, benchmarks, and pull requests are welcome.
Please avoid uploading proprietary production assets; use minimal synthetic
fixtures or sanitized examples.

## License

MIT. See [`LICENSE`](LICENSE).
