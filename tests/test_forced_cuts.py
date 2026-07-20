"""Tests for FastCDC forced-cut behavior."""
from __future__ import annotations

from pathlib import Path

from dcc_chunker.chunking import ChunkingConfig, chunk_file


def test_forced_cut_overrides_min_size(tmp_path: Path):
    """Semantic/regex cuts must apply even before cfg.min (default 256KiB)."""
    # ~8 KiB payload — well under default min_size.
    body = (b"A" * 4096) + b"CUT_HERE" + (b"B" * 4096)
    p = tmp_path / "blob.bin"
    p.write_bytes(body)

    cut_at = body.index(b"CUT_HERE")
    cfg = ChunkingConfig(avg=1024 * 1024, min=256 * 1024, max=4 * 1024 * 1024)
    chunks = chunk_file(p, cfg=cfg, forced_cuts={cut_at})

    assert len(chunks) == 2
    assert chunks[0].size == cut_at
    assert chunks[1].offset == cut_at
    assert chunks[0].size + chunks[1].size == len(body)


def test_forced_cut_ignored_when_empty_set(tmp_path: Path):
    body = b"X" * 8192
    p = tmp_path / "blob.bin"
    p.write_bytes(body)
    cfg = ChunkingConfig(avg=1024 * 1024, min=256 * 1024, max=4 * 1024 * 1024)
    chunks = chunk_file(p, cfg=cfg, forced_cuts=set())
    assert len(chunks) == 1
    assert chunks[0].size == len(body)
