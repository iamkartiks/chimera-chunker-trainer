# Chunker LLM Training Guide: From Maya Version Pairs to a Shipped Ruleset

**Audience:** Pipeline TDs and ML engineers who want to fine-tune a local Qwen 2.5 3B model so it can author boundary rules for the FastCDC chunker, then ship those rules as a deterministic `ruleset.json` artifact.

**Prerequisite read:** [llm-trained-chunker.md](llm-trained-chunker.md). This guide is the runnable companion — it operationalises the workflow that document describes.

**Core idea:** the model is a *build-time compiler*, not a runtime dependency. Training data is **mined from iterative scene saves** (v001/v002 pairs) — no human hand-authors examples. The shipped artifact is a versioned JSON file; the model never leaves HQ.

```mermaid
flowchart LR
  Pairs["v001/v002 .ma pairs"] --> Miner[Anomaly Miner]
  Miner --> GT["ground_truth.jsonl"]
  GT --> Sanitize[Payload Stripper]
  Sanitize --> Split["train.jsonl / val.jsonl"]
  Split --> Train["QLoRA on Qwen 2.5 3B"]
  Train --> Adapter["maya_chunker_lora/"]
  Adapter --> Serve["vLLM + constrained JSON"]
  Serve --> Candidates["candidate rules"]
  Candidates --> Sandbox[Sandbox Gauntlet]
  Sandbox --> Review[TD Review PR]
  Review --> Ruleset["ruleset.json (signed, versioned)"]
  Ruleset -.->|hot reload| Chunker[Production Chunker]
```

---

## Step 1 — Prerequisites

### Hardware
| Component | Minimum | Recommended |
| :--- | :--- | :--- |
| GPU | RTX 4000 (8 GB VRAM) | RTX 4090 (24 GB) |
| System RAM | 32 GB | 64 GB |
| Disk | 200 GB SSD | 1 TB NVMe |
| CUDA | 12.1+ | 12.4 |
| NVIDIA driver | 535+ | latest stable |

### Software environment
Create an isolated Python env. **Use Python 3.10 or 3.11** — `torchao` (pulled in by recent `transformers`) uses `X | None` type syntax that crashes on 3.9. Do **not** use the `unsloth[cu121-ampere-torch230]` extra; it force-downgrades torch to 2.3.1 + CUDA 12.1 and tries to compile `flash-attn` in an isolated env with no torch present.

```bash
python3.11 -m venv llm-venv && source llm-venv/bin/activate
pip install --upgrade pip setuptools wheel

# Install torch matching your driver's CUDA (cu128 shown; use cu124 if needed)
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128

# Unsloth WITHOUT the cu121 extra (avoids torch downgrade + forced flash-attn build)
pip install unsloth
pip install trl transformers peft accelerate datasets bitsandbytes

# blake3 is required by zeno_client/chunking.py (BLAKE3 content hashing)
pip install blake3 pyarrow pandas tqdm

# Inference stack (optional at first; heavy and version-picky). Skip for the smoke run.
pip install vllm outlines lm-format-enforcer
```

> Optional faster attention: `pip install ninja && pip install flash-attn --no-build-isolation` (only **after** torch is installed). If it fails to build, skip it — training still works, just slower.

### Repository layout
The chunking logic is **vendored** from the `zeno-plugin` repo so the training machine runs the exact same canonicalization + FastCDC code as production. Copy these directories from `zeno-plugin/` into the training project root:

```
llm-chunker/
  maya/                              # ← vendored from zeno-plugin/maya/
    __init__.py
    canonicalize.py                  #   canonicalize() + extract_semantic_anchors()
  zeno_client/                       # ← vendored from zeno-plugin/zeno_client/
    __init__.py
    chunking.py                      #   ChunkingConfig, Chunk, chunk_file, iter_chunks
  data/
    pairs/<asset>/<vNNN>.ma          # raw input
    anomalies.parquet                # Step 3 output
    ground_truth.jsonl               # Step 4 output
    train.jsonl / val.jsonl          # Step 5 output
  models/maya_chunker_lora/          # Step 6 output
  ruleset/
    ruleset.json                     # the shipped artifact
    rule_schema.json                 # JSON schema for constrained decoding (Step 7)
    proposals/                       # Step 8/9 PRs land here
  scripts/
    chunk_ma.py                      # shared helper: canonicalize -> anchors -> chunk_file
    mine_anomalies.py
    derive_ground_truth.py
    sanitize.py
    train.py
    serve.py
    sandbox.py
```

> Only `maya/` and `zeno_client/` are needed. Do **not** copy `dcc_registry.py`, `omni_ingest.py`, or `publisher.py` — they pull in server/client dependencies the trainer doesn't need.

**Done when:**
- [ ] `python -c "import unsloth, trl"` runs without error.
- [ ] `python -c "from maya.canonicalize import canonicalize, extract_semantic_anchors; from zeno_client.chunking import chunk_file; print('chunker ok')"` runs from the project root.
- [ ] `nvidia-smi` reports the expected GPU and free VRAM (close Maya first — it grabs ~3.5 GB).
- [ ] The repo skeleton above exists.

---

## Step 1.5 — The Shared Chunking Helper (`scripts/chunk_ma.py`)

Every data-pipeline script (miner, ground-truth deriver, sandbox) must chunk `.ma` files **the same way production does**: canonicalize the bytes, extract semantic anchors as forced cuts, then run FastCDC. This single helper wraps that pipeline so the rest of the scripts never touch the vendored modules directly.

`chunk_file()` in `zeno_client/chunking.py` only accepts a **path**, so canonical bytes are written to a temp file first (the same pattern used by `zeno-plugin/scripts/ma_dedup_benchmark.py`). The `Chunk` dataclass exposes `offset`, `size`, and `content_hash` (with `sha256` as a backward-compatible alias) — note these field names; they are **not** `start` / `end` / `sha`.

```python
# scripts/chunk_ma.py
from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

# Make the vendored maya/ and zeno_client/ packages importable from the project root.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from maya.canonicalize import canonicalize, extract_semantic_anchors
from zeno_client.chunking import Chunk, ChunkingConfig, chunk_file

DEFAULT_CFG = ChunkingConfig()  # avg=1 MiB, min=256 KiB, max=4 MiB


def _regex_forced_cuts(canon_text: str, patterns: list[str]) -> set[int]:
    """Byte offsets of lines matching any candidate regex (for forced cuts)."""
    cuts: set[int] = set()
    compiled = []
    for p in patterns:
        try:
            compiled.append(re.compile(p, re.MULTILINE))
        except re.error:
            continue  # malformed candidate; skip (sandbox Stage 1 will flag it)
    if not compiled:
        return cuts
    cursor = 0
    for line in canon_text.split("\n"):
        if any(rx.match(line) for rx in compiled):
            cuts.add(cursor)
        cursor += len(line.encode("utf-8")) + 1
    return cuts


def _chunk_canonical(canon: bytes, forced: set[int], cfg: ChunkingConfig) -> list[Chunk]:
    with tempfile.NamedTemporaryFile(delete=False, suffix=".ma") as tmp:
        tmp.write(canon)
        tmp_path = Path(tmp.name)
    try:
        return chunk_file(tmp_path, cfg=cfg, forced_cuts=forced)
    finally:
        tmp_path.unlink(missing_ok=True)


def chunk_ma(path: Path, cfg: ChunkingConfig = DEFAULT_CFG) -> list[Chunk]:
    """Production-equivalent chunking: canonicalize + semantic anchors + FastCDC."""
    canon = canonicalize(Path(path).read_bytes())
    forced = set(extract_semantic_anchors(canon))
    return _chunk_canonical(canon, forced, cfg)


def chunk_ma_with_regex(path: Path, patterns: list[str],
                        cfg: ChunkingConfig = DEFAULT_CFG) -> list[Chunk]:
    """Like chunk_ma, plus extra forced cuts for candidate regex rules."""
    canon = canonicalize(Path(path).read_bytes())
    text = canon.decode("utf-8", errors="replace")
    forced = set(extract_semantic_anchors(canon)) | _regex_forced_cuts(text, patterns)
    return _chunk_canonical(canon, forced, cfg)


def dedup_ratio(v1: Path, v2: Path,
                extra_patterns: list[str] | None = None) -> float:
    """Fraction of v2's bytes whose chunk hash already exists in v1."""
    c1 = chunk_ma_with_regex(Path(v1), extra_patterns or [])
    c2 = chunk_ma_with_regex(Path(v2), extra_patterns or [])
    h1 = {c.content_hash for c in c1}
    reused = sum(c.size for c in c2 if c.content_hash in h1)
    total = sum(c.size for c in c2)
    return reused / max(total, 1)
```

**Done when:**
- [ ] `python -c "from scripts.chunk_ma import chunk_ma; print('ok')"` works from the project root (or run scripts with the repo root on `PYTHONPATH`).
- [ ] `chunk_ma(Path('data/pairs/<asset>/v001.ma'))` returns a non-empty list of `Chunk` objects.
- [ ] `dedup_ratio(v1, v2)` returns a float in `[0, 1]` for a real pair.

---

## Step 2 — Collect Maya File Pairs

The training signal lives in *iterative saves*. You need at least **200 (vN, vN+1) pairs** to get started; 2,000+ is where the model becomes genuinely robust.

### Sourcing
- **Perforce / Shotgun / Ftrack:** `p4 print` or equivalent. Pull the last N versions per file.
- **On-disk publish trees:** most studios already keep `scene_v001.ma`, `scene_v002.ma` side by side.
- **Asset diversity matters more than count:** 200 pairs covering 50 different plugins beats 5,000 pairs of the same rig.

### Directory contract
The downstream tooling expects:
```
data/pairs/charA_rig/v001.ma
data/pairs/charA_rig/v002.ma
data/pairs/charA_rig/v003.ma
data/pairs/fxShot_042/v001.ma
data/pairs/fxShot_042/v002.ma
...
```
Each subdirectory is one "asset family." The miner produces a pair for every adjacent version.

**Done when:**
- [ ] `find data/pairs -name "v*.ma" | wc -l` is ≥ 400 (≥ 200 pairs × 2 files).
- [ ] At least 20 distinct asset families are present.
- [ ] You have a manifest listing which third-party plugins each family uses (helps stratification in Step 5).

---

## Step 3 — Build the Anomaly Miner

This is the heart of the data pipeline. For every pair, the miner identifies regions where source text is unchanged but the chunk hash flipped — the signature of a missing boundary.

### Algorithm
1. Source-level line diff (`difflib.SequenceMatcher`) of `v_n.ma` vs `v_n+1.ma`. Record the line ranges marked `equal`.
2. Chunk both files via `chunk_ma()` (the shared helper) — this runs the **current** canonicalization + semantic anchors + FastCDC, exactly like production. Each `Chunk` has `offset`, `size`, `content_hash`.
3. For each `equal` line range, translate to byte ranges and find the chunks that *contain* it.
4. If the containing chunks have **different hashes** between v_n and v_n+1 → that's an anomaly. Extract:
   - The schema window (the ~50 lines preceding the anomaly's start, with `createNode` / `setAttr` lines kept verbatim).
   - The containing chunk's size, hash, and byte offsets in both versions.
   - The plugin/node-type signature (e.g. `fxProprietaryCache`) if detectable.

> Note on offsets: the line diff is on **raw** `.ma` text while `chunk_ma()` chunks **canonical** bytes, so byte offsets won't line up exactly. For a first pass this coarse mapping is acceptable (anomalies are large, multi-KB regions). For strict correctness, canonicalize both versions first and diff the canonical text.

### `scripts/mine_anomalies.py` (sketch)
```python
import difflib
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from chunk_ma import chunk_ma  # shared helper from Step 1.5


def _line_byte_offset(lines: list[str], idx: int) -> int:
    return sum(len(l.encode("utf-8")) + 1 for l in lines[:idx])


def _chunk_at_byte(chunks, byte_pos: int):
    for c in chunks:
        if c.offset <= byte_pos < c.offset + c.size:
            return c
    return None


def mine_pair(v1: Path, v2: Path):
    lines1 = v1.read_text(encoding="utf-8", errors="replace").splitlines()
    lines2 = v2.read_text(encoding="utf-8", errors="replace").splitlines()
    sm = difflib.SequenceMatcher(a=lines1, b=lines2, autojunk=False)
    chunks1 = chunk_ma(v1)
    chunks2 = chunk_ma(v2)

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal" or i2 <= i1:
            continue
        c1 = _chunk_at_byte(chunks1, _line_byte_offset(lines1, i1))
        c2 = _chunk_at_byte(chunks2, _line_byte_offset(lines2, j1))
        if c1 is None or c2 is None or c1.content_hash == c2.content_hash:
            continue  # chunk missing or stable; nothing to learn
        yield {
            "asset": v1.parent.name,
            "v1_path": str(v1),
            "v2_path": str(v2),
            "schema_window": "\n".join(lines1[max(0, i1 - 50):i1 + 5]),
            "chunk_size": c1.size,
            "chunk_hash_v1": c1.content_hash,
            "chunk_hash_v2": c2.content_hash,
            "byte_start_v1": _line_byte_offset(lines1, i1),
        }


records = []
for asset in Path("data/pairs").iterdir():
    if not asset.is_dir():
        continue
    versions = sorted(asset.glob("v*.ma"))
    for v1, v2 in zip(versions, versions[1:]):
        records.extend(mine_pair(v1, v2))

pq.write_table(pa.Table.from_pylist(records), "data/anomalies.parquet")
```

The `v1_path` / `v2_path` fields are carried through because Step 4 needs them to re-chunk the pair when scoring candidate rules.

### Sanity expectations
On a healthy corpus you should see anomalies clustered around a small number of plugins (the top 10 plugins typically produce 80% of anomalies). If the distribution is uniform, your current ruleset is broken in a more fundamental way and you should fix that before training.

**Done when:**
- [ ] `data/anomalies.parquet` exists and contains > 200 rows.
- [ ] A quick `pandas.value_counts` on the detected `target_node` shows a long-tailed distribution (good — there's signal).
- [ ] Random spot-check: pick 5 anomalies, open them in a diff tool, confirm visually that the schema_window does contain an unhandled plugin node.

---

## Step 4 — Derive Ground-Truth Boundary Rules

For each anomaly, we don't yet know the optimal regex. We *do* know that some boundary would have prevented the dedup loss. We brute-force the small space of plausible boundaries and keep the one that works.

### Algorithm
For each anomaly:
1. Enumerate ~10–20 candidate cut patterns — typically `^\s*createNode\s+<NodeType>\b`, anchored at each `createNode` / `setAttr` line in the schema window.
2. For each candidate, re-chunk v1 and v2 with `ruleset + {candidate}`.
3. Score by **chunk match rate** in the previously-anomalous region: number of v1 chunks whose hash also appears in v2, divided by total chunks in the region.
4. Pick the candidate with the highest score that *also* doesn't reduce match rate elsewhere in the file.

### `scripts/derive_ground_truth.py` (sketch)
```python
import json
import re
from pathlib import Path

import pyarrow.parquet as pq

from chunk_ma import chunk_ma_with_regex  # shared helper from Step 1.5

# Same system prompt used at training AND inference time — keep them identical
# (see Section 5 of llm-trained-chunker.md).
SYSTEM_PROMPT = (
    "You are a CAS chunking pipeline engineer. Analyze the stripped Maya ASCII "
    "schema and provide a JSON response containing the regex rule required to "
    "inject a boundary just before the node declaration."
)


def candidate_rules(schema_window: str) -> list[dict]:
    out = []
    seen = set()
    for line in schema_window.splitlines():
        m = re.match(r'\s*createNode\s+(\w+)\b', line)
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            out.append({
                "target_node": m.group(1),
                "recommended_regex": rf"^\s*createNode\s+{re.escape(m.group(1))}\b",
                "rationale": f"Forces a boundary before {m.group(1)} nodes to stabilize CDC hashes.",
            })
    return out


def score(pattern: str, v1: str, v2: str) -> float:
    c1 = chunk_ma_with_regex(Path(v1), [pattern])
    c2 = chunk_ma_with_regex(Path(v2), [pattern])
    h1 = {c.content_hash for c in c1}
    h2 = {c.content_hash for c in c2}
    return len(h1 & h2) / max(len(h1 | h2), 1)


rows = pq.read_table("data/anomalies.parquet").to_pylist()
with open("data/ground_truth.jsonl", "w") as f:
    for r in rows:
        candidates = candidate_rules(r["schema_window"])
        if not candidates:
            continue
        # score() takes the regex STRING, not the whole candidate dict
        best = max(
            candidates,
            key=lambda c: score(c["recommended_regex"], r["v1_path"], r["v2_path"]),
        )
        f.write(json.dumps({
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": r["schema_window"]},
                {"role": "assistant", "content": json.dumps(best, indent=2)},
            ]
        }) + "\n")
```

Because `chunk_ma_with_regex` already includes the production semantic anchors, scoring a candidate measures the dedup gain **on top of** the current ruleset — exactly the marginal improvement we want to learn.

**Done when:**
- [ ] `data/ground_truth.jsonl` has at least 80% as many rows as `anomalies.parquet` (some anomalies will have no derivable rule — that's fine, log them).
- [ ] Spot-check: for 10 random rows, manually re-apply the suggested rule and confirm dedup ratio rises in that region.
- [ ] The distribution of `target_node` values matches the anomaly distribution from Step 3 (no skew introduced by the brute-force search).

---

## Step 5 — Payload Sanitization & Train/Val Split

The LLM must never see raw binary or base64 payloads — they waste context, leak studio IP, and don't carry useful signal. Strip them.

### `scripts/sanitize.py` (sketch)
```python
import json, random, re
from collections import defaultdict

PAYLOAD_RE = re.compile(
    r'(setAttr\s+"[^"]+"\s+-type\s+"[^"]+"\s+)"[^"]{200,}"',
    re.MULTILINE,
)

def sanitize(text: str) -> str:
    return PAYLOAD_RE.sub(r'\1"<STRIPPED_PAYLOAD>"', text)

rows = [json.loads(l) for l in open("data/ground_truth.jsonl")]
for r in rows:
    r["messages"][1]["content"] = sanitize(r["messages"][1]["content"])

random.seed(42)
by_node = defaultdict(list)
for r in rows:
    by_node[json.loads(r["messages"][2]["content"])["target_node"]].append(r)

train, val = [], []
for _, group in by_node.items():
    random.shuffle(group)
    cut = max(1, int(len(group) * 0.9))
    train.extend(group[:cut])
    val.extend(group[cut:])

with open("data/train.jsonl", "w") as f:
    for r in train: f.write(json.dumps(r) + "\n")
with open("data/val.jsonl", "w") as f:
    for r in val: f.write(json.dumps(r) + "\n")
```

The stratification by `target_node` ensures the validation set isn't dominated by whichever plugin happens to produce the most anomalies.

**Done when:**
- [ ] No row in `train.jsonl` or `val.jsonl` contains a base64-looking string longer than 200 chars.
- [ ] `val.jsonl` contains at least one example for every `target_node` that appears 10+ times in the full dataset.
- [ ] Train/val split is roughly 90/10.

---

## Step 6 — Fine-Tune with Unsloth + QLoRA

The script from Section 5 of [llm-trained-chunker.md](llm-trained-chunker.md) is the starting point. Below is the production-ready version with eval, gradient accumulation, and proper epoch-based training rather than a fixed `max_steps`.

### `scripts/train.py`
```python
from unsloth import FastLanguageModel
from trl import SFTTrainer
from transformers import TrainingArguments
from datasets import load_dataset

model, tokenizer = FastLanguageModel.from_pretrained(
    model_name="unsloth/Qwen2.5-3B-Instruct-bnb-4bit",
    max_seq_length=2048,   # 2048 fits the 8 GB Quadro RTX 4000; raise to 4096 on 16 GB+
    load_in_4bit=True,
)

model = FastLanguageModel.get_peft_model(
    model,
    r=16,
    lora_alpha=32,
    lora_dropout=0.05,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                    "gate_proj", "up_proj", "down_proj"],
    bias="none",
    use_gradient_checkpointing="unsloth",
    random_state=42,
)

train_ds = load_dataset("json", data_files="data/train.jsonl", split="train")
val_ds   = load_dataset("json", data_files="data/val.jsonl",   split="train")

trainer = SFTTrainer(
    model=model,
    tokenizer=tokenizer,
    train_dataset=train_ds,
    eval_dataset=val_ds,
    args=TrainingArguments(
        per_device_train_batch_size=2,
        gradient_accumulation_steps=8,
        num_train_epochs=3,
        learning_rate=2e-4,
        warmup_ratio=0.05,
        lr_scheduler_type="cosine",
        fp16=True,
        logging_steps=10,
        eval_strategy="steps",
        eval_steps=50,
        save_strategy="steps",
        save_steps=100,
        save_total_limit=3,
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        output_dir="models/maya_chunker_lora",
        seed=42,
    ),
)
trainer.train()
model.save_pretrained("models/maya_chunker_lora/final")
tokenizer.save_pretrained("models/maya_chunker_lora/final")
```

### Watching the run
- **Train loss** should drop from ~2.0 to < 0.5 within the first epoch.
- **Eval loss** must track train loss within ~0.2; a divergence > 0.5 means overfitting — reduce LoRA rank or add more data.
- If eval loss plateaus immediately, your dataset is too small or too homogeneous; revisit Steps 2–4.

### If you hit CUDA out-of-memory on the 8 GB Quadro
Apply in this order (close Maya first — it alone takes ~3.5 GB):
1. `per_device_train_batch_size=1` (bump `gradient_accumulation_steps` to 16 to keep effective batch ~16).
2. `max_seq_length=2048` (already set above).
3. Stay on **Qwen 2.5 3B** (or drop to **1.5B**); do not attempt 7B on 8 GB.

**Done when:**
- [ ] `models/maya_chunker_lora/final/` contains `adapter_model.safetensors`.
- [ ] Final eval loss is < 0.5.
- [ ] Manual smoke test: load the adapter, prompt with a held-out schema window, confirm output parses as JSON and the regex compiles.

---

## Step 7 — Serve with Constrained Decoding

The model alone is not safe to ship into the rule-generation pipeline — it can still emit broken JSON. Wrap inference in a JSON-schema grammar so malformed output is impossible.

### Schema for the rule DSL
```json
{
  "type": "object",
  "required": ["target_node", "recommended_regex", "rationale"],
  "properties": {
    "target_node":      {"type": "string", "pattern": "^[A-Za-z_][A-Za-z0-9_]*$"},
    "attribute_type":   {"type": "string"},
    "recommended_regex":{"type": "string", "minLength": 4, "maxLength": 256},
    "rationale":        {"type": "string", "maxLength": 500}
  }
}
```

### `scripts/serve.py` with `outlines`
```python
from outlines import models, generate
import json

llm = models.vllm(
    "models/maya_chunker_lora/final",
    dtype="bfloat16",
    max_model_len=4096,
)

with open("ruleset/rule_schema.json") as f:
    schema = f.read()

generator = generate.json(llm, schema)

def propose_rules(schema_window: str, n: int = 5):
    out = []
    for temp in [0.0, 0.2, 0.4, 0.6, 0.8][:n]:
        rule = generator(
            f"{SYSTEM_PROMPT}\n\nSCHEMA:\n{schema_window}",
            sampling_params={"temperature": temp, "max_tokens": 256, "seed": 42},
        )
        out.append(rule)
    return out
```

`outlines` masks the logits so the next-token sampler can only choose tokens that keep the partial output valid against the schema. This eliminates malformed-JSON failures entirely.

**Done when:**
- [ ] `python scripts/serve.py` boots and responds to a test prompt in < 2 seconds.
- [ ] 100 sequential calls produce 100 schema-valid outputs (no parse errors).
- [ ] Same prompt + same seed + temperature 0 yields byte-identical output across two runs (reproducibility check).

---

## Step 8 — Sandbox Gauntlet

Every candidate rule from Step 7 must pass all four stages before it can be merged. This is implemented as a `pytest` harness that takes a rule and a corpus path, and returns a structured pass/fail report.

### Four stages

| # | Stage | What it checks | Fail action |
| :- | :--- | :--- | :--- |
| 1 | Syntactic compile | `re.compile(rule)` and DSL parse succeed | Drop |
| 2 | Boundary correctness | Applied to the raw anomaly: produces > 1 chunk, none oversized, no mid-token cuts | Drop |
| 3 | Historical regression | Applied across the archive, aggregate dedup ratio does not decrease on **any** asset family | Drop, flag |
| 4 | Hash stability | Re-chunk a held-out set of (v_n, v_n+1) pairs; unchanged-source regions produce identical chunk hashes | Drop, flag |

### `scripts/sandbox.py` (sketch)
Rules are **regex strings**, not opaque ruleset objects, so the baseline is a `list[str]` of patterns already in `ruleset.json` (may be empty). Stage 3 measures dedup **per asset family** so a rule that helps one plugin but quietly hurts another is caught.

```python
from __future__ import annotations

import dataclasses
import difflib
import re
from pathlib import Path
from typing import Iterable

from chunk_ma import chunk_ma_with_regex, dedup_ratio  # shared helper from Step 1.5

MAX_CHUNK_BYTES = 10_000_000


@dataclasses.dataclass
class Report:
    rule_id: str
    passed: bool
    stages: dict  # stage_name -> (passed: bool, detail: str)


def _line_byte_offset(lines: list[str], idx: int) -> int:
    return sum(len(l.encode("utf-8")) + 1 for l in lines[:idx])


def _chunk_at_byte(chunks, byte_pos: int):
    for c in chunks:
        if c.offset <= byte_pos < c.offset + c.size:
            return c
    return None


def count_unchanged_regions_with_different_hashes(v1: Path, v2: Path,
                                                   patterns: list[str]) -> int:
    lines1 = v1.read_text(encoding="utf-8", errors="replace").splitlines()
    lines2 = v2.read_text(encoding="utf-8", errors="replace").splitlines()
    sm = difflib.SequenceMatcher(a=lines1, b=lines2, autojunk=False)
    c1 = chunk_ma_with_regex(v1, patterns)
    c2 = chunk_ma_with_regex(v2, patterns)
    drift = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal" or i2 <= i1:
            continue
        ch1 = _chunk_at_byte(c1, _line_byte_offset(lines1, i1))
        ch2 = _chunk_at_byte(c2, _line_byte_offset(lines2, j1))
        if ch1 is not None and ch2 is not None and ch1.content_hash != ch2.content_hash:
            drift += 1
    return drift


def dedup_ratio_archive(pairs_root: Path,
                        extra_patterns: list[str] | None = None) -> dict[str, float]:
    """Mean dedup ratio per asset family across its adjacent version pairs."""
    out: dict[str, float] = {}
    for asset_dir in sorted(p for p in pairs_root.iterdir() if p.is_dir()):
        versions = sorted(asset_dir.glob("v*.ma"))
        ratios = [dedup_ratio(v1, v2, extra_patterns=extra_patterns)
                  for v1, v2 in zip(versions, versions[1:])]
        if ratios:
            out[asset_dir.name] = sum(ratios) / len(ratios)
    return out


def validate(rule: dict, anomaly: dict, baseline_patterns: list[str],
             pairs_root: Path, holdout_pairs: Iterable[tuple[Path, Path]]) -> Report:
    rule_id = rule.get("id", rule.get("target_node", "unknown"))
    stages: dict[str, tuple[bool, str]] = {}
    pattern = rule["recommended_regex"]
    all_patterns = list(baseline_patterns) + [pattern]

    # Stage 1 — syntactic compile
    try:
        re.compile(pattern)
        stages["syntactic"] = (True, "compiled")
    except re.error as e:
        return Report(rule_id, False, {"syntactic": (False, str(e))})

    # Stage 2 — boundary correctness on the anomaly file
    chunks = chunk_ma_with_regex(Path(anomaly["v1_path"]), all_patterns)
    ok = len(chunks) > 1 and all(c.size < MAX_CHUNK_BYTES for c in chunks)
    stages["boundary"] = (ok, f"{len(chunks)} chunks")
    if not ok:
        return Report(rule_id, False, stages)

    # Stage 3 — historical regression (no family may drop > 0.5%)
    baseline = dedup_ratio_archive(pairs_root, extra_patterns=baseline_patterns or None)
    with_rule = dedup_ratio_archive(pairs_root, extra_patterns=all_patterns)
    if not baseline:
        return Report(rule_id, False, {**stages, "regression": (False, "no pairs found")})
    deltas = {a: with_rule.get(a, 0.0) - baseline[a] for a in baseline}
    ok = all(d >= -0.005 for d in deltas.values())
    stages["regression"] = (ok, f"min_delta={min(deltas.values()):.4f}")
    if not ok:
        return Report(rule_id, False, stages)

    # Stage 4 — hash stability on held-out pairs
    drift = sum(count_unchanged_regions_with_different_hashes(Path(v1), Path(v2), all_patterns)
                for v1, v2 in holdout_pairs)
    stages["stability"] = (drift == 0, f"drift={drift}")
    return Report(rule_id, drift == 0, stages)
```

**Done when:**
- [ ] The harness runs in < 60 s for a single rule against a 10 GB archive.
- [ ] On a known-good rule (one of the hand-derived ground-truth rules from Step 4), all four stages return `passed=True`.
- [ ] On a deliberately-broken rule (e.g. `^.`), Stage 3 fails loudly.

---

## Step 9 — Merge Into `ruleset.json`

Sandbox-passing rules are opened as PRs into the ruleset repo. Each rule carries provenance metadata so any chunk boundary in production traces back to a specific model checkpoint, validation report, and human reviewer.

### Rule entry shape
```json
{
  "id": "ngst2-skinlayer-2026-05-28-001",
  "created_at": "2026-05-28T02:14:00Z",
  "author": "qwen2.5-3b-lora@sha256:abc123...",
  "approved_by": "td.alice",
  "llm_model_checkpoint_hash": "sha256:abc123...",
  "validation_report_id": "sandbox-run-2026-05-28-007",
  "target_node": "ngst2SkinLayerData",
  "attribute_type": "ngst2SkinLayerDataStorage",
  "recommended_regex": "^\\s*createNode\\s+ngst2SkinLayerData\\b",
  "rationale": "ngSkinTools v2 stores monolithic layer arrays that break CDC hashes."
}
```

### Versioning policy
- **Patch bump (1.4.7 → 1.4.8):** new rule added, no existing rule modified or removed. Default case.
- **Minor bump (1.4.8 → 1.5.0):** existing rule semantics changed (rare; requires re-validation against the entire archive).
- **Major bump (1.5.0 → 2.0.0):** ruleset schema itself changes. Requires a chunker binary update too.

### Distribution
Sign the final `ruleset.json` with the studio's release key, publish to the internal package registry, and let studios pin a version. Hot-reload at the chunker is fine for patch bumps; minor/major bumps require a coordinated rollout.

**Done when:**
- [ ] A PR template exists that auto-populates `author`, `llm_model_checkpoint_hash`, and `validation_report_id` from the sandbox run.
- [ ] At least one TD has signed off on the merge workflow.
- [ ] The published `ruleset.json` is signed and the chunker verifies the signature on load.

---

## Step 10 — Continuous Improvement Loop

The point of this system is that it gets better automatically. Wire a nightly cron that closes the loop.

### Cron schedule
```cron
# /etc/cron.d/maya-chunker-llm
0 2 * * *  ml-ops  cd /opt/maya-chunker && ./scripts/nightly.sh
```

### `scripts/nightly.sh`
```bash
#!/usr/bin/env bash
set -euo pipefail

python scripts/mine_anomalies.py     --since "yesterday"
python scripts/derive_ground_truth.py
python scripts/sanitize.py

if [[ $(wc -l < data/train.jsonl) -gt $(cat data/last_trained_size) ]]; then
  if (( $(date +%u) == 7 )); then
    python scripts/train.py
    echo $(wc -l < data/train.jsonl) > data/last_trained_size
  fi
fi

python scripts/serve.py --daemon &
SERVE_PID=$!
trap "kill $SERVE_PID" EXIT

python scripts/propose_rules.py --queue data/anomalies_today.parquet \
                                --out   ruleset/proposals/
python scripts/sandbox.py       --proposals ruleset/proposals/ \
                                --out       ruleset/sandbox_reports/

python scripts/open_prs.py --passed ruleset/sandbox_reports/passed/
```

This makes the system **self-improving without being unsupervised**: new data flows in nightly, training happens weekly, but every shipped rule still passes through the sandbox + TD review.

**Done when:**
- [ ] Cron has run successfully for 7 consecutive nights.
- [ ] At least 3 LLM-authored rules have been merged via the PR workflow.
- [ ] A dashboard shows: anomalies/day, candidate rules/day, sandbox pass rate, PRs merged/week, current ruleset version.

---

## Step 11 — Troubleshooting

The five failure modes that actually bite in production:

### A. Dataset too small or imbalanced
**Symptoms:** eval loss plateaus high (> 1.0) within the first epoch; LLM produces the same rule shape for very different inputs.

**Fix:** look at `value_counts` on `target_node` in `train.jsonl`. If one plugin dominates (> 30% of examples), either downsample it or actively mine pairs from under-represented plugins. Aim for at least 5 examples per `target_node` you care about.

### B. Overly broad regex (catastrophic false positives)
**Symptoms:** Stage 3 of the sandbox fails repeatedly with large negative deltas on unrelated asset families.

**Fix:** the model is generalising from `\bsome\b` to `.*some.*`. Add LoRA regularization (`lora_dropout=0.1`), and **insert adversarial training examples** where the input contains a benign reference to the same node name (e.g. inside a comment) and the correct output is *no* rule.

### C. Payload stripper leaks binary tokens
**Symptoms:** training crashes with `CUDA out of memory` mid-step, or eval loss spikes on specific rows.

**Fix:** the `PAYLOAD_RE` in `sanitize.py` only catches `setAttr` with quoted payloads. Plugins that use unquoted hex dumps or multi-line arrays slip through. Add a length-based fallback: any line > 2,000 chars gets replaced with `<STRIPPED_LONG_LINE>`.

### D. Sandbox passes rules that hurt dedup on unseen assets
**Symptoms:** rule passes all four stages, ships in `ruleset.json`, and a week later a different studio reports dedup drop.

**Fix:** the historical corpus used in Stage 3 was not diverse enough. Grow it to include *all* asset families across *all* studios that consume the ruleset. Until you have that breadth, treat Stage 3 as advisory and require two TD approvals instead of one.

### E. Hash drift from model re-quantization
**Symptoms:** you re-quantize the LoRA adapter from FP16 to 4-bit for faster inference; the next day's proposals are subtly different from yesterday's.

**Fix:** this is *fine* because the sandbox catches it — drifted rules just won't pass the gauntlet. But to keep production *deterministic*, freeze the model checkpoint hash in the ruleset entry. Studios verify chunks against rules, never against the model itself. The "compiler vs interpreter" boundary is your safety net here.

---

## Appendix — Minimum Viable First Run

If you want to get something working in a single afternoon (before scaling), the minimum sequence is:

1. 20 pairs (Step 2) — anything you have on disk.
2. Mine + derive + sanitize (Steps 3–5) → expect ~50 training rows.
3. Train for 1 epoch (Step 6) with the default Unsloth script from the main doc — skip eval.
4. Serve without constrained decoding (Step 7, plain vLLM) — accept that ~10% of outputs will be malformed.
5. Run the sandbox manually (Step 8) on the top 5 candidates.
6. Hand-merge one rule into `ruleset.json` (Step 9, skip provenance).

This proves the loop end-to-end in ~4 hours. Then come back and harden each step.

---

## See also
- [llm-trained-chunker.md](llm-trained-chunker.md) — the architectural rationale this guide implements.
