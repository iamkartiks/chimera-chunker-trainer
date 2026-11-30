"""Compare raw CDC and spaced Maya anchors; emit aggregate measurements as JSON."""
import argparse
import json
import sys
import tempfile
from pathlib import Path
from time import perf_counter

from benchmark_version_store import sha256
from dcc_chunker.builder import create_manifest, reintegrate_manifest, write_chunks
from dcc_chunker.chunk_core import ChunkingConfig, chunk_file
from dcc_chunker.dcc_boundaries import original_boundaries


def spaced_anchors(path, spacing):
    """Keep a Maya anchor only after enough bytes since the previous kept anchor."""
    kept = set()
    last = 0
    for offset in sorted(original_boundaries(path)):
        if offset - last >= spacing:
            kept.add(offset)
            last = offset
    return kept


def trial(paths, expected, spacing, root):
    cfg = ChunkingConfig(min=4096, avg=16384, max=65536)
    chunks_dir = root / "chunks"
    seen = set()
    rows = []
    for index, path in enumerate(paths):
        start = perf_counter()
        cuts = spaced_anchors(path, spacing) if spacing else set()
        chunks = chunk_file(path, cfg=cfg, forced_cuts=cuts)
        sizes = write_chunks(path, chunks, chunks_dir)
        added = sum(size for digest, size in sizes.items() if digest not in seen)
        seen.update(sizes)
        manifest = create_manifest(path, chunks)
        recipe = root / "{}.json".format(index)
        recipe.write_text(manifest.to_json(), encoding="utf-8")
        metadata = recipe.stat().st_size
        rows.append(dict(input_bytes=manifest.total_size, kept_anchors=len(cuts),
                         chunks=len(chunks), added_chunk_bytes=added, manifest_bytes=metadata,
                         archive_growth_bytes=added + metadata,
                         chunk_and_store_seconds=perf_counter() - start))
    for index, row in enumerate(rows):
        start = perf_counter()
        output = reintegrate_manifest(root / "{}.json".format(index), chunks_dir, root / "restore.ma")
        row["restore_seconds"] = perf_counter() - start
        if output.stat().st_size != row["input_bytes"] or sha256(output) != expected[index]:
            raise ValueError("Restore mismatch for input {}".format(index + 1))
        row["restore_exact"] = True
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("versions", nargs="+", type=Path, help="plain .ma versions in chronological order")
    args = parser.parse_args()
    if len(args.versions) < 2:
        parser.error("Supply at least two versions of one shot")
    for path in args.versions:
        if path.suffix.lower() != ".ma" or not path.is_file():
            parser.error("Expected a readable .ma file: {}".format(path))
        with path.open("rb") as source:
            if not source.read(16).startswith((b"//Maya ASCII", b"\xef\xbb\xbf//Maya ASCII")):
                parser.error("Expected plain Maya ASCII: {}".format(path))
    expected = [sha256(path) for path in args.versions]
    result = {"schema": "maya-spaced-anchors-v1", "chunk_sizes_bytes": [4096, 16384, 65536],
              "spacing_bytes": 8192, "methods": {}}
    for name, spacing in (("raw", 0), ("grouped", result["spacing_bytes"])):
        print("Testing {}".format(name), file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory() as work:
            result["methods"][name] = trial(args.versions, expected, spacing, Path(work))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
