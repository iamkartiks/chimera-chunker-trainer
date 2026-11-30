# Research: versioned animation files

This is an initial investigation, not a production benchmark. The question is:
how can we store artist-created versions while restoring each original file
exactly, and how much space can we save in practice?

Start with the [animated workflow demonstration](dedup-workflow-demo.html) and
the [workflow guide](workflow-guide.md) for an overview of the algorithms.
For a deeper explanation see [seek tables, boundaries, hashes and patches](seek-chunks-patches-explained.md).

Read in order:

1. [Findings and repository audit](findings.md) — current behavior, correctness
   risks and what the existing numbers do and do not mean.
2. [Formats and storage](formats-and-storage.md) — Maya, Blender, chunking,
   compression, filesystems and the proposed direction.
3. [Experiments and next steps](experiments.md) — a reproducible synthetic
   measurement and a plan for representative artist-created files.
4. [Public data and Linux experiments](public-data-and-linux.md) — an Autodesk
   animation sample, controlled measurements, and instructions for your files.
5. [Blender compression source](blender-compression-source.md) — what the
   open-source writer does and a frame-level deduplication hypothesis.
6. [Paper prospect](paper-prospect.md) — possible contributions, prior work,
   and the evidence needed for a white paper or research paper.
7. [Standalone Maya utility](maya-utility-guide.md) — Linux instructions for
   comparing private files without installing the repository.
8. [Blender format reference](blender-format-reference.md) — headers, blocks,
   compression, a public animation sample and next experiments.
9. [Blender car pair results](blender-car-pair-results.md) — measured frame
   reuse, reversible patch experiments and reconstruction checks.
10. [Eight controlled Blender pairs](blender-controlled-pairs.md) — edit
    scenarios, adaptive frame selection and measured results.
11. [Larger Blender benchmarks](blender-complex-benchmarks.md) — three
    independent synthetic workloads and a verified whole-file fallback.
12. [Public animation benchmarks](blender-public-animation-benchmarks.md) —
    controlled edits to two artist-created Blender demo projects.
13. [Bike no-op investigation](blender-bike-noop-investigation.md) — decoded
    block churn, save-path controls, and exact compressed-file recovery costs.
14. [Restoration, reversible experiment and refactor plan](restoration-and-refactor-plan.md).
15. [DCC and interchange format survey](dcc-formats-survey.md).
16. [CAS restoration and ML research](cas-ml-research.md) — original-byte
    DCC boundaries, a Blender round trip and candidate ML directions.

No DCC application was available in this environment. Experiments inspect byte
patterns and do not prove a scene loads or behaves correctly in Maya. Sources
are linked beside their claims.
