from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dcc_chunker.builder import (
    create_manifest,
    reintegrate_manifest,
    write_chunks,
)
from dcc_chunker.chunking import ChunkingConfig, chunk_dcc_file, chunk_file


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dcc_chunker",
        description="DCC Chunker & File Reintegration / Building CLI Tool",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Subcommand: chunk
    chunk_parser = subparsers.add_parser("chunk", help="Chunk a file and optionally save chunks and manifest")
    chunk_parser.add_argument("input_path", type=str, help="Path to the file to chunk")
    chunk_parser.add_argument("--out-dir", type=str, default=None, help="Directory to save extracted chunk files")
    chunk_parser.add_argument("--manifest", type=str, default=None, help="Path to save the generated manifest JSON")
    chunk_parser.add_argument("--dcc", action="store_true", help="Enable DCC-aware canonicalization before chunking")
    chunk_parser.add_argument("--avg", type=int, default=1024 * 1024, help="Average chunk size in bytes")
    chunk_parser.add_argument("--min", type=int, default=256 * 1024, help="Minimum chunk size in bytes")
    chunk_parser.add_argument("--max", type=int, default=4 * 1024 * 1024, help="Maximum chunk size in bytes")

    # Subcommand: build / reintegrate
    build_parser = subparsers.add_parser("build", aliases=["reintegrate"], help="Reassemble a file from manifest and chunk store")
    build_parser.add_argument("--manifest", type=str, required=True, help="Path to manifest JSON file")
    build_parser.add_argument("--chunks-dir", type=str, required=True, help="Directory containing chunk files")
    build_parser.add_argument("--output", type=str, required=True, help="Path for the output reassembled file")
    build_parser.add_argument("--no-verify", action="store_true", help="Disable individual chunk BLAKE3 verification")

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
        if parsed.dcc:
            chunks = chunk_dcc_file(inp, cfg=cfg)
        else:
            chunks = chunk_file(inp, cfg=cfg)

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

    return 0


if __name__ == "__main__":
    sys.exit(main())
