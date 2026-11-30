from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dcc_chunker.builder import (
    create_manifest,
    reintegrate_manifest,
    write_chunks,
)
from dcc_chunker.chunking import ChunkingConfig, chunk_dcc_original_file, chunk_file
from dcc_chunker.store import DeduplicatedStore, compare_files


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dcc_chunker",
        description="DCC Chunker, Reassembly, Multi-File Delta Comparison & Deduplicated Entity Store CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Subcommand: chunk
    chunk_parser = subparsers.add_parser("chunk", help="Chunk a file and optionally save chunks and manifest")
    chunk_parser.add_argument("input_path", type=str, help="Path to the file to chunk")
    chunk_parser.add_argument("--out-dir", type=str, default=None, help="Directory to save extracted chunk files")
    chunk_parser.add_argument("--manifest", type=str, default=None, help="Path to save the generated manifest JSON")
    chunk_parser.add_argument("--dcc", action="store_true", help="Use format-aware boundaries on original bytes when supported")
    chunk_parser.add_argument("--avg", type=int, default=1024 * 1024, help="Average chunk size in bytes")
    chunk_parser.add_argument("--min", type=int, default=256 * 1024, help="Minimum chunk size in bytes")
    chunk_parser.add_argument("--max", type=int, default=4 * 1024 * 1024, help="Maximum chunk size in bytes")

    # Subcommand: build / reintegrate
    build_parser = subparsers.add_parser("build", aliases=["reintegrate"], help="Reassemble a file from manifest and chunk store")
    build_parser.add_argument("--manifest", type=str, required=True, help="Path to manifest JSON file")
    build_parser.add_argument("--chunks-dir", type=str, required=True, help="Directory containing chunk files")
    build_parser.add_argument("--output", type=str, required=True, help="Path for the output reassembled file")
    build_parser.add_argument("--no-verify", action="store_true", help="Disable individual chunk BLAKE3 verification")

    # Subcommand: compare
    comp_parser = subparsers.add_parser("compare", help="Compare two files and print chunk deduplication delta report")
    comp_parser.add_argument("file_a", type=str, help="Path to baseline file A")
    comp_parser.add_argument("file_b", type=str, help="Path to target file B")
    comp_parser.add_argument("--dcc", action="store_true", help="Use format-aware boundaries on original bytes when supported")
    comp_parser.add_argument("--avg", type=int, default=1024 * 1024, help="Average chunk size in bytes")
    comp_parser.add_argument("--min", type=int, default=256 * 1024, help="Minimum chunk size in bytes")
    comp_parser.add_argument("--max", type=int, default=4 * 1024 * 1024, help="Maximum chunk size in bytes")

    # Subcommand: store
    store_parser = subparsers.add_parser("store", help="Deduplicated Entity Store management")
    store_subparsers = store_parser.add_subparsers(dest="store_command", required=True)

    # store ingest
    ingest_parser = store_subparsers.add_parser("ingest", help="Ingest a file version into the deduplicated entity store")
    ingest_parser.add_argument("input_path", type=str, help="Path to file to ingest")
    ingest_parser.add_argument("--store-dir", type=str, required=True, help="Root directory of the deduplicated store")
    ingest_parser.add_argument("--entity", type=str, required=True, help="Entity name (e.g. character_hero)")
    ingest_parser.add_argument("--version", type=str, default=None, help="Version label (default: filename stem)")
    ingest_parser.add_argument("--dcc", action="store_true", help="Use format-aware boundaries on original bytes when supported")
    ingest_parser.add_argument("--avg", type=int, default=1024 * 1024, help="Average chunk size in bytes")
    ingest_parser.add_argument("--min", type=int, default=256 * 1024, help="Minimum chunk size in bytes")
    ingest_parser.add_argument("--max", type=int, default=4 * 1024 * 1024, help="Maximum chunk size in bytes")

    # store build
    sbuild_parser = store_subparsers.add_parser("build", help="Reassemble an entity file version from store")
    sbuild_parser.add_argument("--store-dir", type=str, required=True, help="Root directory of the deduplicated store")
    sbuild_parser.add_argument("--entity", type=str, required=True, help="Entity name")
    sbuild_parser.add_argument("--version", type=str, required=True, help="Version label to reassemble")
    sbuild_parser.add_argument("--output", type=str, default=None, help="Output path (default: store integrated_files location)")

    # store stats
    stats_parser = store_subparsers.add_parser("stats", help="View storage efficiency and deduplication metrics")
    stats_parser.add_argument("--store-dir", type=str, required=True, help="Root directory of the deduplicated store")
    stats_parser.add_argument("--entity", type=str, default=None, help="Optional specific entity name to filter")

    return parser


def main(args: list[str] | None = None) -> int:
    parser = build_parser()
    parsed = parser.parse_args(args)

    if parsed.command == "chunk":
        inp = Path(parsed.input_path)
        if not inp.exists():
            print(f"Error: Input file does not exist: {inp}", file=sys.stderr)
            return 1

        cfg = ChunkingConfig(min=parsed.min, avg=parsed.avg, max=parsed.max)
        chunks = chunk_dcc_original_file(inp, cfg=cfg) if parsed.dcc else chunk_file(inp, cfg=cfg)
        manifest = create_manifest(inp, chunks)

        print(f"File: {inp.name} ({manifest.total_size} bytes)")
        print(f"BLAKE3: {manifest.whole_file_hash}")
        print(f"Produced {len(chunks)} chunks:")
        for idx, c in enumerate(chunks):
            print(f"  [{idx:03d}] Offset: {c.offset:8d} | Size: {c.size:8d} | Hash: {c.content_hash}")

        if parsed.out_dir:
            written = write_chunks(inp, chunks, parsed.out_dir)
            print(f"Saved {len(written)} chunk files to {parsed.out_dir}")

        if parsed.manifest:
            m_path = Path(parsed.manifest)
            m_path.parent.mkdir(parents=True, exist_ok=True)
            m_path.write_text(manifest.to_json(), encoding="utf-8")
            print(f"Saved manifest to {m_path}")

        return 0

    elif parsed.command in ("build", "reintegrate"):
        m_path = Path(parsed.manifest)
        if not m_path.exists():
            print(f"Error: Manifest file does not exist: {m_path}", file=sys.stderr)
            return 1

        chunks_dir = Path(parsed.chunks_dir)
        if not chunks_dir.exists():
            print(f"Error: Chunks directory does not exist: {chunks_dir}", file=sys.stderr)
            return 1

        out_path = Path(parsed.output)
        try:
            reintegrate_manifest(
                manifest=m_path,
                chunk_provider=chunks_dir,
                output_path=out_path,
                verify_hashes=not parsed.no_verify,
            )
            print(f"Successfully reassembled file: {out_path} ({out_path.stat().st_size} bytes)")
            return 0
        except Exception as e:
            print(f"Reassembly failed: {e}", file=sys.stderr)
            return 2

    elif parsed.command == "compare":
        fa, fb = Path(parsed.file_a), Path(parsed.file_b)
        if not fa.exists() or not fb.exists():
            print(f"Error: One or both files do not exist: {fa}, {fb}", file=sys.stderr)
            return 1

        cfg = ChunkingConfig(min=parsed.min, avg=parsed.avg, max=parsed.max)
        report = compare_files(fa, fb, cfg=cfg, dcc_aware=parsed.dcc)

        print(f"--- Delta Comparison Report ---")
        print(f"File A: {report.file_a} ({report.total_bytes_a} bytes, {report.total_chunks_a} chunks)")
        print(f"File B: {report.file_b} ({report.total_bytes_b} bytes, {report.total_chunks_b} chunks)")
        print(f"Shared Chunks: {report.shared_chunks}")
        print(f"Unique Chunks A: {report.unique_chunks_a} | Unique Chunks B: {report.unique_chunks_b}")
        print(f"Shared Bytes: {report.shared_bytes} / {report.total_bytes_b} bytes")
        print(f"Deduplication Saving: {report.dedup_percentage:.2f}%")
        return 0

    elif parsed.command == "store":
        store = DeduplicatedStore(parsed.store_dir)
        cfg = ChunkingConfig(
            min=getattr(parsed, "min", 256 * 1024),
            avg=getattr(parsed, "avg", 1024 * 1024),
            max=getattr(parsed, "max", 4 * 1024 * 1024),
        )

        if parsed.store_command == "ingest":
            res = store.ingest_file(
                input_path=parsed.input_path,
                entity=parsed.entity,
                version_name=parsed.version,
                dcc_aware=parsed.dcc,
                cfg=cfg,
            )
            print(f"--- Ingestion Completed ---")
            print(f"Entity: {res.entity} | Version: {res.version_name}")
            print(f"Total Chunks: {res.total_chunks} (Reused: {res.reused_chunks}, New Written: {res.new_chunks})")
            print(f"Total Size: {res.total_bytes} bytes (Reused: {res.reused_bytes} B, New: {res.new_bytes} B)")
            print(f"Deduplication Efficiency: {res.dedup_percentage:.2f}%")
            print(f"Manifest: {res.manifest_path}")
            print(f"Integrated File: {res.integrated_file_path}")
            return 0

        elif parsed.store_command == "build":
            out_p = store.rebuild_file(
                entity=parsed.entity,
                version_name=parsed.version,
                output_path=parsed.output,
            )
            print(f"Successfully rebuilt file: {out_p} ({out_p.stat().st_size} bytes)")
            return 0

        elif parsed.store_command == "stats":
            stats = store.get_stats(entity=parsed.entity)
            print(f"--- Deduplicated Store Stats ({stats['entity']}) ---")
            print(f"Stored Versions: {stats['stored_versions_count']}")
            print(f"Logical Total Size: {stats['logical_total_bytes']} bytes")
            print(f"Physical Unique Chunks: {stats['physical_unique_bytes']} bytes")
            print(f"Space Saved: {stats['space_saved_bytes']} bytes ({stats['dedup_percentage']:.2f}%)")
            return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
