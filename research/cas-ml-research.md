# CAS restoration and machine-learning research update

## Implemented storage milestone

`chunk_dcc_original_file()` uses boundaries in the original byte stream and
hashes original chunks using BLAKE3. For UTF-8 Maya ASCII it uses existing
line-based structural anchors. For seekable Zstandard `.blend` files it reads
frame sizes and the seek table; raw Blender block boundaries are also supported.
It falls back to generic raw CDC for unsupported layouts, including gzip and
unknown encodings. Format awareness is a best-effort boundary policy, not
semantic validation of a DCC scene or a guarantee of high reuse.

The CLI's `chunk --dcc`, `compare --dcc` and `store ingest --dcc`, and
`DeduplicatedStore` with `dcc_aware=True`, use this original-byte path.
`chunk_dcc_file()` is retained for backward compatibility as a *canonicalized
analysis* API: its offsets and hashes refer to transformed bytes and cannot be
used to read the original file. It can be lossy. Don't feed those metadata to
the original-byte chunk writer.

Raw CDC code now lives in `dcc_chunker/chunk_core.py`, DCC original-byte
boundaries in `dcc_chunker/dcc_boundaries.py`, and canonicalized analysis in
`dcc_chunker/dcc_analysis.py`. `dcc_chunker/chunking.py` retains compatibility
imports. This is the first separation, not the entire proposed reorganization.

The writer now hashes source payloads before storing and checks existing chunk
files instead of silently reusing corrupt content. Manifest-based restoration
validates contiguous offsets, nonnegative sizes and chunk hash syntax before
writing; it verifies each chunk and the whole file before replacing output.
It still isn't a multi-object transactional, replicated or crash-durable store.
Global stats now count identical bytes stored separately under different entity
directories; `physical_unique_bytes` is still logical chunk payload bytes, not
filesystem allocated bytes, manifests or reconstructed full copies. Repeated
new chunks in one ingest may still inflate per-ingest metrics.

### Real Blender check

The Bike Ride small-animation base and target were ingested into a fresh local
store using DCC-aware original-byte chunking. Rebuilding the target produced
an exact byte match to its original (5,982,439 bytes). Blender 5.0.1 opened the
restored file in background mode with auto-executed scripts disabled and
matched the recorded object count, target camera position at the test frame and
material property. This is a limited application check, not a render, complete
scene comparison or production validation. Maya has synthetic byte-round-trip
coverage, but no Maya application test has been run.

The Bike target had 24 chunks and reused 76,723 target bytes (1.28%) according
to the current ingest report. This is *exact chunk reuse*, not the 8.70%
patch-based benchmark from the same family of scenes. The runtime CAS does not
yet persist patches or correction recipes; the patch experiments are separate.
Their reported numbers should not be attributed to this CAS implementation.

## What ML could do

The current `ml/` workflow mines Maya differences and trains a language model
to propose regex anchors, then validates and exports deterministic rules. That
is an experiment: no controlled evidence in this checkout proves it improves
end-to-end storage on unseen production assets. Do not discard the existing
pipeline or claim its training results are ineffective without reproducing them.

An alternative research question is: **can a small model reduce the cost of
choosing which exact, lossless candidate to try or which base chunk to compare?**
The model would only rank or select candidates; deterministic codecs and hashes
remain responsible for exact reconstruction. A wrong prediction may cost time
or storage, but must never change the bytes restored. Always compare against a
verified full-target fallback and impose a maximum allowed cost.

Two candidate approaches:

1. **Cost prediction / selection.** Train a small gradient-boosted model on
   cheap features such as file type, sizes, frame position, byte-sample
   similarity and exact reuse counts. Labels must be actual measured costs of
   each candidate, including metadata and processing. [LightGBM](https://github.com/lightgbm-org/LightGBM)
   is an open-source framework suitable for a small tabular regression/ranking
   baseline, not a pre-trained DCC model. Train only after gathering data.
2. **Base candidate retrieval.** Research such as [DeepSketch](https://www.usenix.org/conference/fast22/presentation/park)
   learns similarity-preserving signatures to find candidate base blocks for
   delta compression; [research code](https://github.com/postech-caoslab/deepsketch-fast2022)
   is available. We have not validated its license, pretrained weights, dataset
   availability, DCC fit or speed here. Compare with non-ML same-index,
   neighboring-frame and byte-sketch retrieval before considering integration.
   A vector-search library such as [Faiss](https://github.com/facebookresearch/faiss)
   may be relevant only at sufficient scale; it is an index, not a trained model.

Do not train an LLM merely to guess boundaries or bytes without evidence that
its compute, memory and data cost beat simpler methods. A boundary policy is
another possible ML experiment, but it must yield stable coverage of original
bytes and demonstrate benefits against CDC and format-aware baselines.

## Suggested evaluation before training

* Build licensed or permissioned real version histories across distinct
  projects, sizes, DCC versions, animation edits and save settings. Keep raw
  private files on approved infrastructure; document what features are stored.
* Split by **asset/project**, not randomly by chunk or adjacent versions, to
  prevent near-identical content appearing in training and test sets. Reserve
  unseen DCC versions and real artist edits for separate evaluation.
* Measure every candidate on training examples to obtain oracle labels: added
  bytes including recipes, ingest/restore time, memory and exact recovery.
  Include original-file and whole-file patch baselines, simple heuristics and
  exhaustive candidate search as lower/upper reference points.
* Report regret against the oracle, actual end-to-end size and time including
  feature/model inference overhead, failures, per-project and worst-case
  behavior. A random split of chunks or merely reproducing training gains is
  not enough. Run ablations and cross-version tests.
* Train an initial LightGBM model only if there are enough independent projects
  and labels. Evaluate DeepSketch as a separate retrieval baseline if its
  practical availability and license fit. Pin model, codec, dependencies and
  dataset versions. Do not place a learned model in the restoration path unless
  its use and compatibility can be made deterministic; preferably restore
  solely from recorded recipe and deterministic codecs.

## Next work

Build a versioned persistent recipe format that references CAS objects and
bases and supports raw chunk and patch alternatives with integrity checks and
full-target fallback. Add crash-safe publication and corruption/recovery tests,
then reproduce exact file hashes and meaningful DCC behavior for more real
Blender and Maya assets. Only after those foundations should we train or deploy
ML, and we should retain the current Maya trainer as a baseline until evaluated.
