# Beyond Static Heuristics: The LLM-Driven Dynamic Chunking Strategy for Maya

**Abstract:** Content-Defined Chunking (CDC) for proprietary, stateful 3D formats (like Maya ASCII and USD) relies heavily on semantic boundary injection to maintain high deduplication ratios (>70%). However, as VFX and Game studios continually adopt new third-party plugins, custom tools, and DCC updates, static regex rules and AST parsers rapidly become outdated. This leads to the generation of massive, monolithic chunks and catastrophic deduplication failures. This document outlines a comprehensive, production-ready framework for utilizing locally hosted, open-source Large Language Models (LLMs)—specifically fine-tuned coder models like Qwen 2.5—to dynamically infer new file structures and automatically generate new chunking rules, creating a self-healing, ever-evolving deduplication pipeline.

---

## 1. Problem Statement Context: The Fragility of Static CDC

The current "Chimera Manifesto" outlines a robust 3-Phase strategy: **Float Quantization**, **AST Sorting**, and **Semantic Boundary Injection**. This forces the high-speed chunker (FastCDC) to cut predictably at known boundary lines. 

However, modern Maya production pipelines are highly volatile. A standard character rig might utilize `ngSkinTools` for weight painting, a custom Yeti fur cache, and proprietary muscle solvers. When a Maya ASCII (`.ma`) file dumps this data, it doesn't use standard floating-point arrays. It outputs massive, unstructured blocks of base64-encoded strings or low-entropy binary blobs embedded as text.

> [!WARNING]
> **The Operational Nightmare:** Because our current chunking boundary definitions (the static `ruleset.json`) do not know about new, proprietary node schemas, the chunker fails to insert a semantic cut. The string is processed conventionally by FastCDC, resulting in a **Monolithic Chunk Anomaly**. Manually updating the C++ chunking logic every time a TD installs a new plugin is operationally impossible.

---

## 2. Visualizing The "Monolithic Chunk" Anomaly

To understand why chunking fails, we must look at how Maya writes data and how FastCDC reads it.

### Traditional Maya ASCII Data (Predictable)
Standard DAG nodes and transforms have high entropy and clear boundaries. Our static AST parser cuts these perfectly, yielding ~82% deduplication.

### Volatile Plugin Data (The Anomaly)
A newly acquired simulation plugin injects its state memory sequentially into the script:

```mel
createNode fxProprietaryCache -n "simNode1";
    setAttr ".data" -type "fxStorage" "A2B49xZ... [30 million characters] ...99F";
```

### The Hash Collision Problem

```mermaid
block-beta
  columns 1
  block:Group1
    A["createNode fxProprietaryCache"]
    B["30MB Base64 String..."]
    C["createNode nextStandardNode"]
  end
  Space1["FastCDC Rolling Hash fails to find cut marks in the base64 payload. It clumps everything together."]
```

If a single simulated byte changes inside the `fxStorage` array in `v002`, the entire 30MB unified chunk hashes differently. This drops deduplication on that section from 82% to **0%**.

---

## 3. Recommended Architecture: The Asynchronous Cold Path

**Why not put the LLM directly in the file chunker?** 
A storage pipeline must process iterative saves at hundreds of megabytes per second. LLM inference tops out at ~100 tokens/sec. Furthermore, LLMs are fundamentally non-deterministic; if the model hallucinates a slightly different boundary syntax between iterations, the hash alters entirely.

> [!IMPORTANT]  
> The LLM must be physically decoupled from the **Hot Path** (file saving). It must live entirely within the **Cold Path** (background rule generation).

> [!NOTE]
> **Mental model: LLM is a compiler, the chunker is an interpreter.**
> The fine-tuned Qwen lives at HQ and runs at *build time* to compile new Maya schemas into deterministic boundary rules. The artifact that ships to studios is a versioned `ruleset.json` (kilobytes), never a model. This means the production chunker has zero LLM dependency, zero GPU requirement, and reproduces byte-identical chunk boundaries across machines, OS versions, and quantization drifts.

### System Architecture Flowchart

```mermaid
graph TD
    subgraph Hot Path [Hot Path: Blazing Fast C++/Rust Engine]
        direction TB
        A[Incoming .ma / .usd File] --> B[FastCDC + AST Boundary Parser]
        B --> C{Chunk Size Check}
        C -->|< 4MB| D[Deduplicator / CAS Storage]
        C -->|> 10MB Anomaly| F[Anomaly Database Queue]
    end

    subgraph Cold Path [Cold Path: Asynchronous LLM Processing]
        direction TB
        F --> G[Data Sanitizer / Payload Stripper]
        G --> H[Local Qwen 2.5 Inference]
        H -->|JSON Rule Output| I[Proposed Regex/AST Boundary]
        I --> J{Automated Sandbox Testing Container}
        J -->|Dedup Increases| K[Merge into Core Ruleset.json]
        J -->|Fails/Breaks Hash| L[Flag TD For Human Review]
        K -.->|Hot Reloads Rules| B
    end
    
    style Hot Path fill:#2a0a0a,stroke:#ff5555,stroke-width:2px,color:#fff
    style Cold Path fill:#0a1a2a,stroke:#55aaff,stroke-width:2px,color:#fff
```

---

## 4. Technical Workflow: Improving Logic via Fine-Tuning

To improve the logic of the chunker specifically for Maya, we must train the LLM to understand Maya's syntax rules (MEL/ASCII schemas). Off-the-shelf LLMs will not consistently output the exact PCRE regex format we need without fine-tuning.

The core training signal comes from **iterative scene saves** — the v001/v002/v003 pairs every artist produces during a normal workday. These pairs are self-labeling: if a region of text is identical between two versions but ends up in *different* chunks, we know a boundary is missing somewhere upstream. No human needs to hand-author the label.

### Step 1: Diff the Version Pair
For each `(scene_vN.ma, scene_vN+1.ma)` pair, run a line-level source diff to identify which regions of the file are genuinely unchanged.

### Step 2: Detect Chunking Anomalies
Chunk both files with the *current* ruleset and compare chunk hashes. The failure mode we care about is:

> A span of source text is **byte-identical** between v001 and v002, but its containing chunk's hash **changed**.

This is the signature of a missing semantic boundary — the chunker dragged unchanged bytes into a chunk whose neighbouring bytes did change, and dedup collapsed for that region.

### Step 3: Extract & Sanitize the Schema
For each anomaly, extract the surrounding schema (typically the `createNode` / `setAttr` lines that *should* have triggered a cut). A Python parser strips the payload memory, leaving only the grammatical structure so it fits in the LLM's context window.

```diff
- createNode fxProprietaryCache -n "simNode1";
-     setAttr ".data" -type "fxStorage" "A2B49xZ...Osh021...";
+ createNode fxProprietaryCache -n "simNode1";
+     setAttr ".data" -type "fxStorage" "<STRIPPED_PAYLOAD>";
```

### Step 4: LLM Proposes the Boundary Rule
The sanitized schema (plus the *known good* boundary mined from the version pair) is submitted as a training example. At inference time, the fine-tuned model sees only the schema and generates a deterministic JSON response containing the exact PCRE syntax required to cut the file **before** the offending node instantiation.

---

## 5. Fine-Tuning Strategy: Qwen 2.5 on RTX Workstations

Given the extreme NDA requirements in VFX/AAA games, we must use a local model. **Qwen 2.5 (3B or 7B)** is the optimal choice due to its phenomenal performance in code logic and structured JSON formatting.

### Model Parameter Comparison for Fine-Tuning

| Model Version | VRAM Required (4-bit QLoRA) | Inference Speed | Accuracy on Maya Syntax | Best Hardware Target |
| :--- | :--- | :--- | :--- | :--- |
| **Qwen 2.5 1.5B** | ~3.5 GB | Ultra Fast | Moderate (requires large dataset) | RTX 3060 / Laptops |
| **Qwen 2.5 3B** | ~4.5 GB - 5.5 GB | Very Fast | High (Excellent JSON adherence) | **RTX 4000 (8GB)** |
| **Qwen 2.5 7B** | ~8 GB - 10 GB | Medium | Very High | RTX 3090 / 4090 (24GB) |

> [!TIP]
> Based on hardware constraints (e.g., 8GB VRAM), **Qwen 2.5 3B** is the absolute sweet spot for this chunking pipeline. It trains comfortably without OOM errors and follows JSON schema rules perfectly.

### The Fine-Tuning Dataset (Ground Truth)
The dataset is **mined**, not hand-authored. Every (v001, v002) pair the pipeline ingests can produce one or more training examples through the four-step workflow in Section 4. A studio that publishes a few hundred scenes a week generates thousands of labeled examples per month with zero TD effort.

The mining pipeline emits records in the same JSONL shape an SFT trainer expects: a sanitized schema as the user message, and the optimal boundary rule (discovered by searching the small space of candidate cut positions that would have made the v001 and v002 chunks match) as the assistant message.

**`training_data.jsonl` Example:**
```json
{"messages": [
  {"role": "system", "content": "You are a CAS chunking pipeline engineer. Analyze the stripped Maya ASCII schema and provide a JSON response containing the regex rule required to inject a boundary just before the node declaration."},
  {"role": "user", "content": "createNode ngst2SkinLayerData -n \"layerData\";\n    setAttr \".cdsl\" -type \"ngst2SkinLayerDataStorage\" \"<STRIPPED>\";"},
  {"role": "assistant", "content": "{\n  \"target_node\": \"ngst2SkinLayerData\",\n  \"attribute_type\": \"ngst2SkinLayerDataStorage\",\n  \"recommended_regex\": \"^\\\\s*createNode\\\\s+ngst2SkinLayerData\\\\b\",\n  \"rationale\": \"This third-party plugin utilizes monolithic skin layer arrays that break CDC hashes.\"\n}"}
]}
```

### Constrained Decoding at Inference Time
Fine-tuning alone does not *guarantee* the model emits valid JSON. To remove the last source of non-determinism, the inference server (vLLM or Ollama) wraps generation in a JSON-schema grammar via libraries like `outlines` or `lm-format-enforcer`. The model is *physically incapable* of producing output that doesn't parse, which means a malformed rule never reaches the Sandbox.

### The Unsloth Training Script
Using Unsloth, we can train this model directly on the local studio machine.

```python
from unsloth import FastLanguageModel
from trl import SFTTrainer
from transformers import TrainingArguments

# 1. Load the 3B Model
model, tokenizer = FastLanguageModel.from_pretrained(
    model_name = "unsloth/Qwen2.5-3B-Instruct-bnb-4bit",
    load_in_4bit = True,
)

# 2. Attach LoRA Adapters for Regex/JSON learning
model = FastLanguageModel.get_peft_model(
    model,
    r = 16,
    target_modules = ["q_proj", "k_proj", "v_proj", "o_proj"],
    bias = "none",
    use_gradient_checkpointing = "unsloth",
)

# 3. Train on our Maya ASCII database
trainer = SFTTrainer(
    model = model,
    tokenizer = tokenizer,
    train_dataset = dataset,
    args = TrainingArguments(
        per_device_train_batch_size = 2,
        max_steps = 150,
        learning_rate = 2e-4,
        fp16 = True,
        output_dir = "maya_chunker_lora",
    ),
)
trainer.train()
```

---

## 6. Real-World Execution Flow & Failsafes

When the pipeline is live, the feedback loop operates as a tightly gated build pipeline — *not* an unattended auto-merge:

1. **Anomaly Encountered:** An artist publishes a scene employing a new fluid plugin. Deduplication drops to 15%. The 30MB node is flagged, and its companion v001/v002 pair is queued.
2. **Nightly Batch Processing:** At 02:00, the Cold Path aggregates all flagged `.ma` segments and their version pairs.
3. **Local API Query:** The segments (stripped of payload arrays) are pushed to the fine-tuned Qwen 3B server via `Ollama` or `vLLM`, with constrained JSON decoding enabled. Each anomaly produces N=5 candidate rules at varied temperatures.
4. **Sandbox Validation — The Four-Stage Gauntlet:** Every candidate rule must pass *all* four stages before it is eligible for merge:
    - **Stage 1 — Syntactic compile check:** the regex/DSL must parse cleanly. Malformed candidates are dropped immediately.
    - **Stage 2 — Boundary correctness on the raw anomaly:** applying the rule to the original oversized chunk must split it into > 1 chunk, each under the size threshold, without truncating mid-token.
    - **Stage 3 — Regression on the historical corpus:** the rule is applied on top of the existing ruleset against the entire archive of previously processed `.ma` files. The aggregate deduplication ratio **must not regress anywhere** — this is the killer test that catches over-eager rules with hidden false positives.
    - **Stage 4 — Hash stability on held-out version pairs:** re-chunk a reserved set of (v001, v002) pairs. Unchanged regions must still produce identical chunk hashes between versions. This proves the rule didn't introduce non-determinism.
5. **Mandatory Human Review:** Every candidate that survives the gauntlet is opened as a PR-style review for a Pipeline TD. Review is fast (~30 seconds — the LLM did the work) but it is *not optional*. It establishes a clear chain of custody: a named human signed off on every rule that ever shipped.
6. **Versioned Rule Distribution:** Approved rules are merged into `ruleset.json` with strict semantic versioning and a cryptographic signature. Each rule carries provenance metadata: `id`, `created_at`, `author`, `llm_model_checkpoint_hash`, `validation_report_id`. Studios pin a ruleset version; rollouts are explicit and auditable.
7. **Autonomic Healing:** The next day, the studio chunker hot-reloads the new ruleset and the deduplication ratio for the affected scene family returns to 80%+.

> [!CAUTION]  
> **Human-in-the-Loop is mandatory, not a fallback.** Even rules that pass all four sandbox stages require TD approval before merge. If the sandbox rejects all generated candidates (flawed syntax, regression, or hash drift), the anomaly is diverted to a Slack/Teams webhook so a TD can manually author the regex. The dataset is then updated and the LLM is re-trained on the next nightly cycle.

## 7. Conclusion

By treating the LLM as a **build-time compiler** that produces a versioned, signed `ruleset.json` — and never as a runtime dependency — we eliminate the operational overhead of manually maintaining chunking heuristics without sacrificing the determinism a CAS pipeline demands. The artifact studios install remains a pure, GPU-free, byte-stable chunker; the fine-tuned Qwen 2.5 3B lives entirely at HQ.

The system operates as a self-improving loop: every iterative scene save artists produce becomes labeled training data, the LLM proposes new boundary rules nightly, the four-stage sandbox + mandatory TD review gate every merge, and the CAS infrastructure passively learns proprietary Maya data structures as technical artists invent them.
