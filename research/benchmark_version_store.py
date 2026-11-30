"""Measure a chronological scene history using one temporary Chimera entity."""
import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dcc_chunker.chunking import ChunkingConfig
from dcc_chunker.store import DeduplicatedStore


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def file_bytes(directory):
    return sum(p.stat().st_size for p in directory.rglob("*") if p.is_file())


def measure(files, mode, cfg, work):
    store = DeduplicatedStore(work / "store")
    records = []
    previous = 0
    for index, path in enumerate(files, 1):
        expected = sha256(path)
        start = perf_counter()
        store.ingest_file(path, "scene", str(index), dcc_aware=(mode == "dcc"), cfg=cfg)
        elapsed = perf_counter() - start
        payload = file_bytes(store.chunks_dir)
        metadata = file_bytes(store.manifests_dir)
        archive = payload + metadata
        records.append(dict(version=index, original_bytes=path.stat().st_size,
                            original_sha256=expected, chunk_bytes_to_date=payload,
                            manifest_bytes_to_date=metadata, archive_growth_bytes=archive - previous,
                            integrated_copy_bytes_to_date=file_bytes(store.integrated_dir),
                            ingest_with_checkout_seconds=elapsed))
        previous = archive

    # Old versions must still build after later versions have entered the same store.
    for record in records:
        start = perf_counter()
        restored = store.rebuild_file("scene", str(record["version"]), work / "verify.tmp")
        record["restore_seconds"] = perf_counter() - start
        if restored.stat().st_size != record["original_bytes"] or sha256(restored) != record["original_sha256"]:
            raise ValueError(f"Restored version {record['version']} differs from its input")
        record["restore_exact"] = True
    return dict(mode=mode, chunk_sizes_bytes=[cfg.min, cfg.avg, cfg.max], versions=records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["dcc", "raw"], default="dcc")
    parser.add_argument("--sizes", nargs=3, type=int, metavar=("MIN", "AVG", "MAX"),
                        default=(262144, 1048576, 4194304))
    parser.add_argument("versions", nargs="+", type=Path, help="stable scene copies, oldest first")
    args = parser.parse_args()
    minimum, average, maximum = args.sizes
    if not 0 < minimum <= average <= maximum:
        parser.error("sizes must satisfy 0 < MIN <= AVG <= MAX")
    cfg = ChunkingConfig(min=minimum, avg=average, max=maximum)
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps(measure(args.versions, args.mode, cfg, Path(temp)), indent=2))


if __name__ == "__main__":
    main()
