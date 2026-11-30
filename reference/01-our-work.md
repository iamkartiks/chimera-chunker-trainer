# Our guides, video and results

Suggested order:

1. [Interactive walkthrough](../research/dedup-workflow-demo.html) — step
   through the workflow in a browser; its frames are illustrations.
2. [Narrated explainer video](../research/chimera_video/output/chimera-explained.mp4)
   — a rendered video of the research workflow. The MP4 is generated locally
   and Git-ignored, so it may not exist in a fresh checkout.
3. [Workflow guide](../research/workflow-guide.md) — the overall process and
   differences between compression, chunking, deduplication and deltas.
4. [Seek tables, hashes and patches](../research/seek-chunks-patches-explained.md)
   — the detailed explanation of boundaries, hashes, decoded patches and corrections.
5. [CAS and ML implementation update](../research/cas-ml-research.md) — which
   code path actually stores original bytes, tested behavior and limitations.
6. [Blender public-animation benchmarks](../research/blender-public-animation-benchmarks.md)
   and [Bike no-op investigation](../research/blender-bike-noop-investigation.md)
   — why results depend on scene saves and compression.
7. [Restoration and refactor plan](../research/restoration-and-refactor-plan.md)
   — architecture and milestones; read its update note because it records the
   earlier storage path as historical context.
8. [Maya utility guide](../research/maya-utility-guide.md) — compare local Maya
   versions without sending the files or installing this repository.
9. [Research index](../research/README.md) — remaining project notes, including
   synthetic benchmarks, the DCC survey and paper prospects.
