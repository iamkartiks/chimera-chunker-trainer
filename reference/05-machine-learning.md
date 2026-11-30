# Machine learning and research references

* [Our CAS and ML research notes](../research/cas-ml-research.md): a proposed
  cost-selection or candidate-retrieval role, evaluation plan and limitations.
* [Existing Maya rule-compiler workflow](../ml/README.md): the current LLM-based
  boundary-rule experiment. It remains a baseline; its benefit needs controlled
  evaluation on unseen assets.
* [DeepSketch — USENIX FAST 2022](https://www.usenix.org/conference/fast22/presentation/park):
  learned sketches for finding similar delta-compression references. Its
  [research code](https://github.com/postech-caoslab/deepsketch-fast2022) is
  available; its suitability, license details and pretrained weights have not
  been verified for our DCC use case.
* [LightGBM](https://github.com/lightgbm-org/LightGBM): an open-source
  gradient-boosted-tree framework for a small tabular cost or ranking model.
  It is a framework, not a ready-trained scene deduplication model.
* [Faiss](https://github.com/facebookresearch/faiss): a vector similarity
  search library. It is an index, not a trained model and not automatically
  necessary for a small dataset.

Keep ML outside the correctness boundary: deterministic codecs and verification
must restore exact bytes even when a model selects a poor candidate. Separate
training and test data by project or asset, not adjacent versions of one scene.
