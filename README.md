# DCC Chunker & ML Rule Compiler

`dcc-chunker` is a high-performance, DCC-aware content-defined chunking library designed for large production assets in VFX, animation, and virtual production. It combines **Content-Defined Chunking (FastCDC)** with **DCC-specific canonicalizers** (Blender, Maya ASCII, OpenUSD) to maximize data deduplication ratios across scene iterations.

Additionally, the repository includes a standalone **Machine Learning Rule Compiler** pipeline. This pipeline uses local fine-tuned LLMs to automatically learn new semantic chunking boundaries from asset version histories, compiling them into lightweight, signed regex rulesets for the production storage runtime.

---

## 📖 Table of Contents
1. [Core Architecture: How It Works](#core-architecture-how-it-works)
2. [Installation & Setup](#installation--setup)
3. [DCC Usage Guide & Configuration](#dcc-usage-guide--configuration)
   - [Blender (.blend)](#blender-blend)
   - [Maya ASCII (.ma)](#maya-ascii-ma)
   - [OpenUSD (.usd, .usda, .usdc, .usdz)](#openusd-usd-usda-usdc-usdz)
4. [ML Rule Compiler: Training & Iteration](#ml-rule-compiler-training--iteration)
   - [Prerequisites: Input Data Format](#prerequisites-input-data-format)
   - [Training Pipeline Steps](#training-pipeline-steps)
   - [Improving the Model and Algorithms](#improving-the-model-and-algorithms)

---

## 🧠 Core Architecture: How It Works

`dcc-chunker` solves a fundamental problem: **standard content-defined chunking fails on digital content creation (DCC) files due to save-time volatility.** 

When an artist saves a scene, the DCC introduces minor changes that have nothing to do with the geometry: volatile OS heap addresses (ASLR pointers), timestamps, user identities, and version numbers. A single-byte shift in a text file or pointer change in a binary structure breaks chunk boundary alignment, triggering a cascade of hash changes that ruins deduplication.

To solve this, `dcc-chunker` splits the system into two pathways:

```mermaid
graph TD
    subgraph hot_path ["Hot Path (Production Runtime - Zero GPU)"]
        A[Original DCC File] --> B{DCC Registry}
        B -->|Blender| C[Zero Heap Pointers & Decompress]
        B -->|Maya ASCII| D[Strip UUIDs, Quantize Floats, Normalize fileInfo]
        B -->|USDZ Archive| E[Deterministic ZIP Repack & Align]
        C & D & E --> F[Extracted Semantic Anchors]
        F --> G[FastCDC Gear-Hashing Chunker]
        G --> H[Deduplicable Chunks]
    end
    
    subgraph cold_path ["Cold Path (ML Compilation - GPU Needed)"]
        I[Asset Version History] --> J[User-provided pairs.json]
        J --> K[Mine CDC Hash Anomalies]
        K --> L[Derive Ground Truth regex rules]
        L --> M[QLoRA SFT Fine-Tuning Qwen-3B]
        M --> N[Outlines Constrained JSON Server]
        N --> O[Run 4-Stage Sandbox Gauntlet]
        O -->|Passes Checks| P[ruleset.json rules update]
    end
```

### The Hot Path (Production Storage)
1. **DCC Registry Identification:** Incoming files are routed based on extension or explicit DCC hints.
2. **Canonicalization:** The file is preprocessed to remove volatile metadata while keeping the scene graph structurally valid.
3. **Semantic Anchor Extraction:** Predefined and learned regex rules scan the file to flag semantic boundaries (e.g. `createNode` boundaries in Maya).
4. **FastCDC Chunking:** The file is sliced using a gear-rolling hash. Crucially, when the chunker crosses a semantic anchor offset, it forces a chunk cut. This guarantees that chunks align perfectly with the logical nodes of the scene graph, preventing data drift.

### The Cold Path (ML Rules Compilation)
1. **Anomaly Mining:** Analyzes version pairs to locate regions where the text is identical but the chunk hash changed (indicating a boundary drift).
2. **Instruction Training:** Fine-tunes a local LLM to generate regex boundary rules from raw scene text blocks.
3. **Sandbox Validation:** Verifies proposed regexes against a multi-stage gauntlet checking syntax, block sizes, regression safety, and hash stability on held-out pairs.
4. **Distribution:** Approved rules compile into a lightweight `ruleset.json` distributed to Hot Path storage nodes.

---

## ⚙️ Installation & Setup

Ensure you have Python 3.9+ installed.

### Core Package Install (For Production/Hot Path)
```bash
git clone https://github.com/zeno-workspace/chimera-chunker.git
cd chimera-chunker
pip install -e .
```

### Development & Test Setup
```bash
pip install -e ".[test]"
pytest tests/
```

### ML Pipeline Setup (For GPU Training Nodes)
```bash
pip install -r ml/requirements.txt
```

---

## 🎨 DCC Usage Guide & Configuration

The main API entry point is `chunk_dcc_file(path, cfg)`, which automatically detects the DCC type, canonicalizes the input, extracts semantic anchors, and returns the chunk list.

```python
from pathlib import Path
from dcc_chunker.chunking import chunk_dcc_file, ChunkingConfig

# Configure target chunk sizes
config = ChunkingConfig(
    min_size=1024 * 16,     # 16 KB min
    avg_size=1024 * 64,     # 64 KB average
    max_size=1024 * 512,    # 512 KB max
)

file_path = Path("scenes/character_rig_v001.ma")
chunks = chunk_dcc_file(file_path, cfg=config)

for chunk in chunks:
    print(f"Offset: {chunk.offset:08d} | Size: {chunk.size:06d} | Hash: {chunk.content_hash}")
```

### Blender (.blend)
Blender files wrap raw data blocks in compressed streams. Each block header contains an `old_ptr` field storing the runtime RAM pointer of the struct at save time. 

- **Canonicalization:** Strips external GZip/Zstandard compression envelopes, parses the `BHEAD` layout, and zeroes out the volatile RAM pointers.
- **API Import:**
  ```python
  from dcc_chunker.blender.canonicalize import canonicalize
  raw_bytes = Path("scene.blend").read_bytes()
  clean_bytes = canonicalize(raw_bytes)  # Uncompressed, pointer-zeroed bytes
  ```
- **Environment Variables:**
  - `CHIMERA_BLEND_ZERO_OLD_PTR=1` (Default: `0`): Must be set to `1`/`True` to enable structural RAM pointer-zeroing. Keeping it disabled performs decompression-only preprocessing.

### Maya ASCII (.ma)
Maya ASCII files are large text files representing scene graphs. They are highly susceptible to whitespace variations, CRLF line termination changes, volatile metadata, and floating-point rounding errors.

- **Canonicalization:** Normalizes line breaks, removes BOM prefixes, replaces volatile `fileInfo` fields (user, host, OS, creation dates), zeroes out generated node UUIDs, and quantizes high-precision floats to block numerical drift.
- **API Import:**
  ```python
  from dcc_chunker.maya.canonicalize import canonicalize, extract_semantic_anchors
  
  ma_bytes = Path("scene.ma").read_bytes()
  canonical_ma = canonicalize(ma_bytes)
  anchors = extract_semantic_anchors(canonical_ma)  # List of semantic line offsets
  ```
- **Environment Variables:**
  - `CHIMERA_MA_FLOAT_QUANTIZE=1` (Default: `0`): Enable decimal quantization for float/vector arrays (e.g. vertices, keyframes) to stabilize hashes against float conversion variations.
  - `CHIMERA_MA_FLOAT_DECIMALS=5` (Default: `5`): Set decimal precision target for float quantization.
  - `CHIMERA_MA_PLUGIN_PAYLOAD_NORMALIZE=1` (Default: `1`): Replaces heavy, volatile binary-encoded plugin payloads (like `ngst2SkinLayerDataStorage`) with deterministic placeholders to keep chunk hashes clean.

### OpenUSD (.usd, .usda, .usdc, .usdz)
Universal Scene Description assets can exist as plain text ASCII (`.usda`), binary crates (`.usdc`), or packaged ZIP archives (`.usdz`).

- **Canonicalization:** Detects layout signatures. If the file is a USDZ archive, it decompresses the package, canonicalizes the embedded USD layers, and repacks the zip file with deterministic sorting, alignment, and zeroed file attributes.
- **API Import:**
  ```python
  from dcc_chunker.usd.canonicalize import canonicalize, detect_usd_format
  
  usd_bytes = Path("model.usdz").read_bytes()
  fmt = detect_usd_format(usd_bytes)  # Returns "usdz"
  clean_usdz = canonicalize(usd_bytes)
  ```
- **Environment Variables:**
  - `CHIMERA_USDZ_REPACK=1` (Default: `0`): Enable rebuilding of USDZ ZIP archives with deterministic timestamp and file order layouts.

---

## 🧩 Chunk Reintegration & File Building

`dcc-chunker` includes built-in logic for exporting chunk payloads, generating manifests, and reassembling files from ordered chunks with cryptographic integrity verification (BLAKE3).

### Python API

```python
from pathlib import Path
from dcc_chunker import (
    chunk_file,
    create_manifest,
    write_chunks,
    reintegrate_manifest,
    reintegrate_chunks,
)

# 1. Chunk a file and extract chunk descriptors
input_file = Path("scenes/character_rig_v001.ma")
chunks = chunk_file(input_file)

# 2. Write chunk payloads into a local chunk store (directory or dict)
store_dir = Path("chunk_store")
write_chunks(input_file, chunks, store_dir)

# 3. Create and serialize a reassembly manifest
manifest = create_manifest(input_file, chunks)
Path("manifest.json").write_text(manifest.to_json())

# 4. Reintegrate chunks to rebuild the complete file
output_file = Path("cache/character_rig_v001.ma")
reintegrate_manifest("manifest.json", store_dir, output_file)
```

### CLI Commands

You can also chunk files and reassemble them from the command line:

```bash
# Chunk a file, write chunks to store, and save manifest.json
python -m dcc_chunker chunk scenes/character.ma --out-dir ./chunks --manifest manifest.json --dcc

# Reassemble file from manifest and chunk store
python -m dcc_chunker build --manifest manifest.json --chunks-dir ./chunks --output rebuilt_character.ma
```

---

## 📊 Multi-File Delta Comparison & Deduplicated Entity Store

`dcc-chunker` provides multi-file delta analysis to evaluate deduplication efficiency between asset iterations, as well as a structured `DeduplicatedStore` for managing stored versions and saving only missing/unused chunks.

### Directory Layout

```
destination_folder/
├── chunks/
│   └── <entity_name>/           # Deduplicated raw chunk payloads
├── manifests/
│   └── <entity_name>/           # Version manifest JSONs
└── integrated_files/
    └── <entity_name>/           # Complete reassembled asset files
```

### Python API

```python
from pathlib import Path
from dcc_chunker import compare_files, DeduplicatedStore

# 1. Compare two asset versions to measure chunk reuse & deduplication ratio
report = compare_files("character_v001.ma", "character_v002.ma", dcc_aware=True)
print(f"Shared Chunks: {report.shared_chunks}")
print(f"Deduplication Saving: {report.dedup_percentage:.2f}%")

# 2. Manage an entity store that only writes missing/unused chunks
store = DeduplicatedStore("./store_root")

# Ingest v001 (writes initial chunks)
res1 = store.ingest_file("character_v001.ma", entity="hero_rig", version_name="v001", dcc_aware=True)

# Ingest v002 (writes ONLY new/unused chunks to chunks/hero_rig/)
res2 = store.ingest_file("character_v002.ma", entity="hero_rig", version_name="v002", dcc_aware=True)
print(f"Reused Chunks: {res2.reused_chunks} | New Chunks Written: {res2.new_chunks}")
print(f"Deduplication Efficiency: {res2.dedup_percentage:.2f}%")

# Rebuild any version from store
store.rebuild_file(entity="hero_rig", version_name="v001", output_path="./cache/v001.ma")
```

### CLI Commands

```bash
# Compare two file versions
python -m dcc_chunker compare scenes/character_v001.ma scenes/character_v002.ma --dcc

# Ingest file version into deduplicated store (saves only unused chunks)
python -m dcc_chunker store ingest scenes/character_v002.ma --store-dir ./my_store --entity hero_rig --version v002 --dcc

# View deduplication stats across stored entity versions
python -m dcc_chunker store stats --store-dir ./my_store --entity hero_rig

# Reassemble entity version from store
python -m dcc_chunker store build --store-dir ./my_store --entity hero_rig --version v002 --output ./rebuilt.ma
```

---



## 🤖 ML Rule Compiler: Training & Iteration

The ML pipeline operates on the "Cold Path". It is run on a build node or local machine equipped with a GPU to analyze version changes, fine-tune the rule extraction model, and output verified regex patterns to improve the production chunker.

### Prerequisites: Input Data Format
To execute the training pipeline, compile your asset histories into a pair directory structure:
```
data/
└── pairs/
    ├── hero_character_rig/
    │   ├── hero_character_v001.ma
    │   ├── hero_character_v002.ma
    │   └── hero_character_v003.ma
    └── environment_layout/
        ├── env_layout_v001.ma
        └── env_layout_v005.ma
```
Each subdirectory represents a distinct asset family. The pipeline automatically pairs adjacent files (sorting them by their name-extracted version numbers) to evaluate changes.

---

### Training Pipeline Steps

Run the steps in order from the repository root:

#### Step 1: Provide a `pairs.json`
How you discover version pairs is up to you (Ayon, ShotGrid, folder walk, etc.).
Write a JSON object mapping pair ids to absolute `.ma` paths:

```json
{
  "asset_or_shot_id": ["/abs/path/to/file_v001.ma", "/abs/path/to/file_v012.ma"]
}
```

See [`ml/pairs.example.json`](ml/pairs.example.json) for a full example. Copy it to `data/pairs.json` and replace paths.
```bash
cp ml/pairs.example.json data/pairs.json
```

#### Step 2: Mine CDC Hash Anomalies
Discovers regions where code remained textually unchanged but the rolling hash chunked them differently:
```bash
python ml/mine_anomalies.py --pairs-json data/pairs.json --out data/anomalies.parquet
```

#### Step 3: Derive Ground-Truth Targets
Finds the target node declaration strings causing the drift, pairs them with regex candidates, and generates conversation-formatted training logs:
```bash
python ml/derive_ground_truth.py --anomalies data/anomalies.parquet --out data/ground_truth.jsonl
```

#### Step 4: Fine-Tune the Rule-Generator Model
Fine-tunes the local base model (`Qwen2.5-*-Instruct`) via Unsloth (QLoRA) using your custom ground-truth records:
```bash
# Split ground_truth.jsonl into train.jsonl and val.jsonl inside data/ first
python ml/train.py --train data/train.jsonl --val data/val.jsonl --out-dir models/my_fine_tuned_model
```

#### Step 5: Start Model Server
Hosts the fine-tuned adapter weight model via Uvicorn & FastAPI:
```bash
python ml/serve.py --model-dir models/my_fine_tuned_model --port 8000
```
*Note: Prefer the Unsloth LoRA backend. Mock mode is off unless you pass `--allow-mock`.*

#### Step 6: Validate in the Sandbox Gauntlet
Queries the server to get candidate regex patterns for mined anomalies, then runs them through the 4-stage validation checks (syntax compile, chunk block-size safety, historical regression limits, and stability evaluations):
```bash
python ml/sandbox.py --anomalies data/anomalies.parquet --refresh \
  --proposals ruleset/proposals/ --out ruleset/sandbox_reports
```

Approved rules that pass all sandbox stages can be merged into the production `ruleset.json` via `ml/merge_ruleset.py`.

---

### Improving the Model and Algorithms

To improve the chunking performance and rule compiler over time:

1. **Expand the Predefined Anchor Rules:**
   Update DCC-specific extractors (like `extract_semantic_anchors` in `dcc_chunker/maya/canonicalize.py`) to cover common structural types. The more static structural anchors you extract deterministically, the less the machine learning compiler has to search for.
   
2. **Optimize LLM Hyperparameters:**
   Adjust the LoRA target rank (`r=16` or `r=32`) and target modules inside `ml/train.py`. Since boundary detection is a structural pattern matching task, targeting projection layers yields high training speed and accuracy.
   
3. **Refine Constrained JSON Schemes:**
   The output schema in `ml/rules_schema.json` dictates the format of generated proposals. Expanding this schema allows the model to output additional details (like positive/negative lookaheads or multiple regex patterns per node family) without breaking parser stability.
