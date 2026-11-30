"""Lossless DCC-aware boundaries in the original input byte stream.

Unsupported or unrecognized input falls back to generic raw CDC.
"""
from __future__ import annotations

import struct
from pathlib import Path

from dcc_chunker.chunk_core import Chunk, ChunkingConfig, chunk_file


def _seekable_zstd_cuts(path: Path) -> set[int]:
    """Extract validated frame starts and seek-table start; no decompression."""
    size = path.stat().st_size
    if size < 17:
        return set()
    with path.open('rb') as f:
        f.seek(-9, 2)
        count, descriptor, footer = struct.unpack('<IBI', f.read(9))
        if footer != 0x8F92EAB1 or descriptor & 0x7F:
            return set()
        entry_size = 12 if descriptor & 0x80 else 8
        table_size = 17 + count * entry_size
        start = size - table_size
        if start < 0:
            return set()
        f.seek(start)
        magic, declared = struct.unpack('<II', f.read(8))
        if magic != 0x184D2A5E or declared != table_size - 8:
            return set()
        entries = f.read(count * entry_size)
        offset = 0
        cuts = set()
        for i in range(count):
            compressed, _ = struct.unpack_from('<II', entries, i * entry_size)
            if compressed < 4 or offset + compressed > start:
                return set()
            f.seek(offset)
            if f.read(4) != b'\x28\xb5\x2f\xfd':
                return set()
            offset += compressed
            if offset < size:
                cuts.add(offset)
        return cuts if count and offset == start else set()


def original_boundaries(path: str | Path) -> set[int]:
    """Return format-informed boundaries referring only to original bytes."""
    p = Path(path)
    if p.suffix.lower() == '.ma':
        from dcc_chunker.maya.canonicalize import extract_semantic_anchors
        data = p.read_bytes()
        try:
            data.decode('utf-8')  # ensure byte offsets do not change through replacement
        except UnicodeDecodeError:
            return set()
        return set(extract_semantic_anchors(data))
    if p.suffix.lower() == '.blend':
        with p.open('rb') as f:
            magic = f.read(7)
        if magic[:4] == b'\x28\xb5\x2f\xfd':
            return _seekable_zstd_cuts(p)
        if magic == b'BLENDER':
            from dcc_chunker.blender.canonicalize import extract_semantic_anchors
            try:
                return set(extract_semantic_anchors(p.read_bytes()))
            except (ValueError, struct.error):
                return set()
    return set()


def chunk_dcc_original_file(path: str | Path, cfg: ChunkingConfig | None = None) -> list[Chunk]:
    """Hash original bytes at DCC-informed boundaries, with raw CDC fallback."""
    return chunk_file(path, cfg=cfg, forced_cuts=original_boundaries(path))
