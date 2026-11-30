# Research and white-paper potential

## Assessment

There is a credible applied research question: how much can exact, recoverable
storage of versioned animation scenes improve when a system uses knowledge of
scene structure and compression frames? The current work is exploratory; the
single controlled byte edit and unverified historical results do not establish
a new algorithm, a performance claim, or a gap in prior work.

A white paper could explain the problem, measurements and engineering lessons.
A research paper would additionally need a specific contribution, meaningful
comparisons, a sound evaluation and a clear account of prior work. The bar and
expected novelty vary by venue. A useful negative result can be publishable,
especially if accompanied by a representative, reproducible workload study,
but acceptance cannot be predicted.

## Potential contributions to investigate

* Characterize how real Maya and Blender saves change at the byte, chunk,
  compression-frame and scene-structure levels over artist workflows.
* Develop a format-aware, **exactly reversible** storage technique and show
  when it outperforms well-tuned general methods, including total overhead.
* Study the tradeoff between storage, restore latency, ingest speed, memory,
  indexing, and dependency depth over longer version histories.
* Release a licensed benchmark corpus or reproducible scene-generation
  procedures and measurements, subject to contributor permissions.

These are possible directions, not verified novelty claims. Content-defined
chunking already has a mature literature, including
[FastCDC](https://www.usenix.org/conference/atc16/technical-sessions/presentation/xia).
Combining deduplication and delta compression is also established, for example
[Shilane et al. (2012)](https://www.usenix.org/conference/hotstorage12/workshop-program/presentation/shilane)
and [DeepSketch (2022)](https://www.usenix.org/conference/fast22/presentation/park).
More focused literature review is needed before claiming that a particular
DCC-specific technique or dataset is new.

## Evidence needed

Use multiple representative assets and sequential artist saves, including
unchanged re-saves, small and large edits, compressed and uncompressed files,
and supported DCC versions. Document provenance, dependencies, license and
whether results can be reproduced or data shared. Compare independent
compression, fixed chunks, established CDC implementations and whole-file
delta compression, with equal accounting for bases and metadata. Include a
well-tuned baseline and an ablation of each proposed component.

Report per-workload distributions and failures, incremental and total stored
bytes, index and filesystem overhead, ingest and restore throughput, memory,
random-access costs and long-term base retention. Verify byte-identical
restoration for every version and DCC opening and animation behavior on a
representative subset. Document threats to validity and cases where simpler
methods win. Do not imply the 80–90% goal is achieved without this evidence.

The next milestone is a small reproducible workload study, followed by a
prototype if the measured gaps justify it. Maintain source citations and
experiment records from the start; write conclusions after the evidence.
