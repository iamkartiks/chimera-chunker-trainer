# Run the two Maya CAS benchmarks on the Linux shot machine

The local Git bundle contains a benchmark branch based on the Chimera repository
and includes the original-byte store and benchmark scripts used here. Copy
`chimera-maya-linux.bundle` to your Linux home folder. From Bash:

```bash
cd /home/kartikey.sinha/Desktop/local-git-repos
git clone -b maya-linux-benchmark "$HOME/chimera-maya-linux.bundle" chimera-maya-bench
cd chimera-maya-bench
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python research/run_maya_benchmark.py ../ma-versions > "$HOME/chimera-maya-results.json"
```

The bundle supplies source code. Pip uses your configured package index or local
wheelhouse for dependencies. Python 3.9 or newer is required. If Chimera is
already cloned on that machine, you can use a separate worktree for the benchmark:

```bash
git fetch "$HOME/chimera-maya-linux.bundle" refs/heads/maya-linux-benchmark
git worktree add --detach ../chimera-maya-bench FETCH_HEAD
```

Run those two commands from the existing clone, then use the environment setup
and benchmark commands above from the new worktree.

The runner finds one .ma per version folder, including nested scene directories.
It tests v013→v014 and v008→v009, running raw CDC and the Maya-aware store in
separate temporary stores at 4/16/64 KiB minimum/average/maximum sizes. Both
versions are rebuilt from each store and checked against the original size and
SHA-256. Progress goes to stderr. On success, attach the single JSON report here.
It includes file fingerprints, byte counts, timings and restore results. No Maya
installation is needed. For other shots specify one or more pairs, for example
`--pair v001 v002 --pair v003 v004`.

Compare `target_new_chunk_bytes`, `target_manifest_bytes` and
`target_archive_saving_pct` by method. The saving counts the additional chunks
and manifest relative to the target file size. Integrated full copies appear
separately in each version record. Actual filesystem allocation, native Maya
loading and external asset resolution are separate measurements.

For direct investigation of a changed attribute, attach a compressed pair of
original .ma files. A short excerpt is useful for explaining syntax. A complete
byte-preserving pair allows exact chunk boundaries, storage and restoration to
be measured.
