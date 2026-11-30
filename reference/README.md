# Chimera reading room

This folder is an index of references for the project. Start with the local
guides, then use the external sources when you want to explore the underlying
formats, compression methods and storage research. External pages may change;
record an exact revision or version for reproducible experiments.

1. [Our guides, video and results](01-our-work.md)
2. [Deduplication, CAS and compression](02-storage-and-compression.md)
3. [Maya, Blender and other DCC formats](03-dcc-formats.md)
4. [Public datasets and benchmark practice](04-data-and-benchmarks.md)
5. [Machine learning and research directions](05-machine-learning.md)

Current status: original-byte chunking and a basic CAS manifest/restore path
work together in the tested Blender scenario. Reversible patch recipes are
still separate experiments and are not stored in the runtime CAS. See
[the implementation update](../research/cas-ml-research.md) before relying on
older research notes: some record earlier bugs and historical results.
