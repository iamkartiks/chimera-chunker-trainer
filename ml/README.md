# Chunker LLM Rules Compilation Pipeline

This directory contains the machine learning components that fine-tune a local
LLM (e.g. Qwen2.5 via QLoRA) on Maya ASCII version histories. The model acts as
a **rule compiler**: it proposes regex boundary rules that ship as a
deterministic `ruleset.json` — never as a runtime LLM dependency.

---

## Order of operations

```
┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐
│  pairs.json     │ ───> │ mine_anomalies  │ ───> │derive_ground_tr │
│  (you provide)  │      └─────────────────┘      └─────────────────┘
└─────────────────┘                                        │
                                                           ▼
┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐
│     train.py    │ <─── │    sanitize     │ <─── │ ground_truth    │
│ (QLoRA Tuning)  │      │  train/val      │      │    .jsonl       │
└─────────────────┘      └─────────────────┘      └─────────────────┘
         │
         ▼
┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐
│     serve.py    │ ───> │    sandbox.py   │ ───> │  ruleset.json   │
│  (LoRA infer)   │      │ (4-Stage Gate)  │      │ (Hot Path Rule) │
└─────────────────┘      └─────────────────┘      └─────────────────┘
```

| Step | Script | Input | Output | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **0** | *(you)* | studio filesystem / Ayon / etc. | `data/pairs.json` | Build version pairs in the format below |
| **1** | [mine_anomalies.py](mine_anomalies.py) | `data/pairs.json` | `data/anomalies.parquet` | Find identical text spans with unstable chunk hashes |
| **2** | [derive_ground_truth.py](derive_ground_truth.py) | `data/anomalies.parquet` | `data/ground_truth.jsonl` | Score regex candidates; emit chat labels |
| **3** | [sanitize.py](sanitize.py) | `data/ground_truth.jsonl` | `data/train.jsonl`, `data/val.jsonl` | Strip payloads; stratified train/val split |
| **4** | [train.py](train.py) | train/val JSONL | LoRA under `models/` | QLoRA SFT via Unsloth |
| **5** | [serve.py](serve.py) | LoRA adapter | FastAPI `:8000` | Propose rules from anomalies |
| **6** | [sandbox.py](sandbox.py) | proposals + anomalies | `ruleset/sandbox_reports/` | 4-stage validation gauntlet |
| **7** | [merge_ruleset.py](merge_ruleset.py) | `passed/` reports | `ruleset/ruleset.json` | Hand-approved merge into production artifact |

---

## Step 0 — `pairs.json` format (required input)

How you discover version pairs is up to you (Ayon, ShotGrid, folder walk, hand list).
The pipeline only requires a JSON object in this shape:

```json
{
  "<pair_id>": ["<absolute_path_v1.ma>", "<absolute_path_v2.ma>"],
  "...": ["...", "..."]
}
```

| Field | Rules |
| :--- | :--- |
| Top-level keys | Any stable string id (asset/task name). Used for logging only. |
| Values | Exactly **two** absolute paths to `.ma` files. |
| Order | Earlier version first, later second (e.g. `v001` → latest, or adjacent `v040` → `v041`). |
| Paths | Must exist on the machine that runs `mine_anomalies.py`. |

See [pairs.example.json](pairs.example.json). Copy and edit:

```bash
cp pairs.example.json data/pairs.json
# edit paths to real .ma files on your studio filesystem
```

---

## Manual training guide

### 1. Provide pairs
```bash
# after writing data/pairs.json yourself
python -c "import json; print(len(json.load(open('data/pairs.json'))), 'pairs')"
```

### 2. Mine CDC hash anomalies
```bash
python mine_anomalies.py --pairs-json data/pairs.json --out data/anomalies.parquet
```

### 3. Derive ground-truth labels
```bash
python derive_ground_truth.py --anomalies data/anomalies.parquet --out data/ground_truth.jsonl
```

### 4. Sanitize + split
```bash
python sanitize.py --input data/ground_truth.jsonl --train-out data/train.jsonl --val-out data/val.jsonl
```

### 5. Fine-tune
```bash
export PYTORCH_ALLOC_CONF=expandable_segments:True
python train.py --train data/train.jsonl --val data/val.jsonl \
  --out-dir models/maya_chunker_lora/final --model-size 1.5b --skip-eval
```

### 6. Serve + sandbox
```bash
python serve.py --model-dir models/maya_chunker_lora/final --port 8000
# other terminal:
python sandbox.py --anomalies data/anomalies.parquet --refresh \
  --proposals ruleset/proposals/ --out ruleset/sandbox_reports/
```

### 7. Merge passed rules + measure dedup
```bash
python merge_ruleset.py --passed ruleset/sandbox_reports/passed/ --dry-run
python merge_ruleset.py --passed ruleset/sandbox_reports/passed/ --approved-by your.name
python compare_dedup.py /path/v001.ma /path/v012.ma --ruleset ruleset/ruleset.json
```

---

## Automated orchestration

[run_training.py](run_training.py) runs mine → derive → sanitize → train (optional serve/sandbox):

```bash
python run_training.py --pairs-json data/pairs.json
python run_training.py --pairs-json data/pairs.json --test --skip-train
```

---

## Improving the model and algorithms

### Enrich training data
- Diversify asset types (rigs, animation, layout, modelling).
- Mix small edits and large structural changes.

### Tune training (`train.py`)
- LoRA rank / alpha, epochs, learning rate, max seq length for your GPU.

### Measure impact
- Use [compare_dedup.py](compare_dedup.py): raw vs anchors vs anchors+ruleset (byte dedup %, not just chunk count).
