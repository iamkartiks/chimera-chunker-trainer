# 🤖 Chunker LLM Rules Compilation Pipeline

This directory contains the machine learning components designed to train a local Large Language Model (e.g., `Qwen2.5-3B-Instruct` via QLoRA) on version histories of Maya ASCII files. The trained model acts as a **rule compiler** that automatically discovers optimal CDC boundaries and outputs them as deterministic regex patterns.

---

## 📋 Order of Operations

To extract, compile, and validate new boundary rules, the training pipeline processes data through the following sequence:

```
┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐
│  data/pairs/    │ ───> │ build_pairs_json│ ───> │ mine_anomalies  │
│  (Asset Files)  │      └─────────────────┘      └─────────────────┘
└─────────────────┘                                        │
                                                           ▼
┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐
│     train.py    │ <─── │  data split     │ <─── │derive_ground_tr │
│ (QLoRA Tuning)  │      │  (train/val)    │      │  (Labels Gen)   │
└─────────────────┘      └─────────────────┘      └─────────────────┘
         │
         ▼
┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐
│     serve.py    │ ───> │    sandbox.py   │ ───> │  ruleset.json   │
│  (Outlines API) │      │ (4-Stage Gate)  │      │ (Hot Path Rule) │
```

| Step | Script / Component | Input | Output | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **1** | [build_pairs_json.py](build_pairs_json.py) | `data/pairs/` directory | `data/pairs.json` | Groups asset files by folder, extracts version numbers, and maps adjacent versions. |
| **2** | [mine_anomalies.py](mine_anomalies.py) | `data/pairs.json` | `data/anomalies.parquet` | Matches identical text spans between version pairs that split into different chunk hashes. |
| **3** | [derive_ground_truth.py](derive_ground_truth.py) | `data/anomalies.parquet` | `data/ground_truth.jsonl` | Brute-forces candidate regex patterns to identify boundaries that maximize chunk match rates. |
| **-** | **Data Preparation** | `data/ground_truth.jsonl` | `data/train.jsonl` & `data/val.jsonl` | Split derived samples (e.g. 90/10 split) into training and validation sets. |
| **4** | [train.py](train.py) | `data/train.jsonl` & `data/val.jsonl` | LoRA Adapter checkpoints in `models/` | Executes QLoRA SFT fine-tuning using Unsloth. |
| **5** | [serve.py](serve.py) | Fine-tuned Adapter weights | FastAPI Server at `http://127.0.0.1:8000` | Exposes model inference with schema-constrained JSON outputs. |
| **6** | [sandbox.py](sandbox.py) | Server endpoints | `ruleset/sandbox_reports/` | Validates regex proposals against syntax, size, regression, and stability tests. |

---

## 🚀 Execution & Training Guide

### 1. Manual Step-by-Step Training

#### Step 1: Scan for Version Pairs
Walks the asset subdirectories and builds a pairs map:
```bash
python build_pairs_json.py --pairs-root data/pairs --out data/pairs.json
```

#### Step 2: Mine CDC Hash Anomalies
Locates stable byte regions with unstable hashes:
```bash
python mine_anomalies.py --pairs-json data/pairs.json --out data/anomalies.parquet
```

#### Step 3: Derive Ground-Truth Labels
Scores regex candidates and writes instructions:
```bash
python derive_ground_truth.py --anomalies data/anomalies.parquet --out data/ground_truth.jsonl
```

#### Step 4: Run SFT Fine-Tuning
Execute the local QLoRA fine-tuning (GPU required):
```bash
python train.py --train data/train.jsonl --val data/val.jsonl --out-dir models/my_fine_tuned_model
```

#### Step 5: Start Inference Server
Hosts the model using vLLM and outlines for structured generation:
```bash
python serve.py --model-dir models/my_fine_tuned_model --port 8000
```

#### Step 6: Execute Sandbox Validation
Run the proposal gauntlet to confirm safety and performance:
```bash
python sandbox.py --pairs-root data/pairs --proposals ruleset/proposals/ --out ruleset/sandbox_reports
```

---

### 2. Automated Pipeline Orchestration

The [run_training.py](run_training.py) script serves as the master coordinator. It automates the entire flow: runs the anomaly miner, derives training tokens, splits files, kicks off training, starts a server daemon, runs the sandbox, and updates the local ruleset.

```bash
# Execute the full end-to-end training pipeline
python run_training.py --pairs-json data/pairs.json

# Test existing checkpoints and run the validation sandbox without retraining
python run_training.py --pairs-json data/pairs.json --test --skip-train
```

---

## 📈 How to Improve the Model and Algorithms

To optimize deduplication and improve boundary prediction accuracy, focus on the following strategies:

### 1. Enriching Instructions & Training Data
* **Diversify Asset Types:** Train on a variety of assets (character rigs, heavy animation tracks, set dressings, layout blocks). The more variety the model sees, the better it generalizes.
* **Balanced Versions:** Provide assets with both minor modifications (small edits) and major structural changes. This helps the model identify boundaries that remain stable across massive edits.

### 2. Tuning Model Hyperparameters
Edit [train.py](train.py) to tweak training parameters:
* **LoRA Rank (`r`) and Alpha (`lora_alpha`):** For structural syntax matching, a rank of `r=16` and alpha of `32` is recommended. If learning custom plugin layouts, increase to `r=32` and `lora_alpha=64`.
* **Target Modules:** By default, training targets projection layers (`q_proj`, `v_proj`, etc.). If the model struggles to output correct JSON schemas, add projection layers like `lm_head` or embedding tokens to the fine-tune targets.
* **Epochs & Batching:** Since standard datasets are highly repetitive, train for `3` epochs using a low learning rate (`2e-4`) to prevent over-fitting on specific node names.

### 3. Modifying Outlines JSON Constraints
The rule schemas are enforced using Outlines in [rules_schema.json](rules_schema.json). 
* **Target Node Constraints:** Add character limits or string patterns to prevent the LLM from outputting hallucinated node types.
* **Regex Lookaheads:** If boundaries require lookaheads or multiple conditional matches, modify the schema definition for `recommended_regex` to allow structured regex lists.

### 4. Improving Anomaly Scoring
Modify the scoring thresholds inside [derive_ground_truth.py](derive_ground_truth.py):
* **Matching Thresholds:** By default, candidates are selected by comparing the intersection-over-union match rates of v1/v2 chunks. If you want to optimize for network speed, adjust the score formula to reward smaller, more stable boundary cuts.
