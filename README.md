# Chimera Chunker

Chimera Chunker is an experimental content-defined chunking library for versioned
VFX assets. It currently focuses on:

- Maya ASCII (`.ma`)
- Blender (`.blend`)

It attempts to increase chunk reuse between file versions by removing known
save-time noise, adding boundaries at meaningful file structures, and hashing
the resulting chunks with BLAKE3.

The project is early-stage. Test reconstructed files in the target DCC before
using it with production assets.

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
│ DCC-specific canonicalizer   │
│ Remove known save-time noise │
└──────────┬───────────────────┘
           │
           ▼
┌──────────────────────────────┐
│ Semantic boundary extraction │
│ Maya lines / Blender blocks  │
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

The Maya canonicalizer normalizes selected volatile metadata and extracts
boundaries around known scene structures. Optional regex rules can add more
boundaries for studio-specific nodes or plug-ins.

Maya binary (`.mb`) is not supported.

### Blender

The Blender canonicalizer decompresses supported GZip/Zstandard containers and
parses legacy BHead and newer LargeBHead records. It can align chunks to Blender
block boundaries and isolate volatile preview data.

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
from dcc_chunker import ChunkingConfig, chunk_dcc_file

config = ChunkingConfig(
    min=256 * 1024,
    avg=1024 * 1024,
    max=4 * 1024 * 1024,
)

chunks = chunk_dcc_file("/path/to/asset_v002.ma", cfg=config)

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

## Configuration

Maya options:

- `CHIMERA_MA_FLOAT_QUANTIZE=1`: enable float quantization.
- `CHIMERA_MA_FLOAT_DECIMALS=5`: configure quantization precision.
- `CHIMERA_MA_PLUGIN_PAYLOAD_NORMALIZE=1`: normalize selected volatile plug-in
  payloads.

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
- DCC-aware rebuilt files may differ byte-for-byte from the artist's original
  because canonicalization intentionally changes volatile content.

## Project layout

```text
dcc_chunker/
  chunking.py              FastCDC and DCC-aware orchestration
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
