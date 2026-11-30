#!/usr/bin/env python3
"""Compare raw and Maya-aware CAS storage for pairs of published shot versions."""
import argparse
import json
import platform
import re
import sys
import tempfile
from pathlib import Path

from benchmark_version_store import ChunkingConfig, measure


def scene(root, version):
    if not re.fullmatch(r"v[0-9]+", version):
        raise ValueError("Expected a version folder such as v013; received {!r}".format(version))
    folder = root / version
    files = sorted(p for p in folder.rglob("*")
                   if p.suffix.lower() == ".ma" and not p.name.startswith(".converting-") and p.is_file())
    if len(files) != 1:
        raise ValueError("Expected one .ma in {}, found {}".format(folder, len(files)))
    return files[0]


def run_pair(versions, files):
    cfg = ChunkingConfig(min=4096, avg=16384, max=65536)
    result = {"versions": versions}
    for mode in ("raw", "dcc"):
        print("{} -> {}: {} ingest and restore".format(*versions, mode), file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory(prefix="chimera-maya-") as scratch:
            report = measure(files, mode, cfg, Path(scratch))
        base, target = report["versions"]
        report["target_new_chunk_bytes"] = target["chunk_bytes_to_date"] - base["chunk_bytes_to_date"]
        report["target_manifest_bytes"] = target["manifest_bytes_to_date"] - base["manifest_bytes_to_date"]
        report["target_archive_saving_pct"] = (
            round(100 * (1 - target["archive_growth_bytes"] / target["original_bytes"]), 3)
            if target["original_bytes"] else None
        )
        result[mode] = report
    for a, b in zip(result["raw"]["versions"], result["dcc"]["versions"]):
        if a["original_sha256"] != b["original_sha256"]:
            raise ValueError("Input changed between methods; retry with stable scene copies")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="directory containing the version folders")
    parser.add_argument("--pair", nargs=2, action="append", metavar=("BASE", "TARGET"),
                        help="repeat to select pairs; default: v013 v014 and v008 v009")
    args = parser.parse_args()
    pairs = args.pair or [("v013", "v014"), ("v008", "v009")]
    try:
        inputs = [(pair, [scene(args.root, version) for version in pair]) for pair in pairs]
        reports = [run_pair(pair, paths) for pair, paths in inputs]
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, "Benchmark failed: {}\n".format(exc))
    print(json.dumps({"schema": "chimera-maya-cas-pairs-v1", "python": platform.python_version(),
                      "pairs": reports}, indent=2))


if __name__ == "__main__":
    main()
