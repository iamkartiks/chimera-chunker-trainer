"""
Tests for the Blender DCC canonicalization layer.
Validates: decompression, BHEAD parsing, pointer zeroing/renumbering,
semantic anchors, determinism, and registry routing.
"""
from __future__ import annotations

import struct
from pathlib import Path

import pytest

from dcc_chunker.blender.canonicalize import (
    BHead,
    _BlendABI,
    _decompress,
    _iter_bheads,
    _parse_abi,
    _renumber_pointers,
    _zero_pointers,
    canonicalize,
    extract_semantic_anchors,
)
from dcc_chunker.chunking import chunk_dcc_file
from dcc_chunker.registry import canonicalize_file


# ---------------------------------------------------------------------------
# Helpers to build synthetic .blend data
# ---------------------------------------------------------------------------

def _make_blend_header(ptr_size: int = 8, little_endian: bool = True) -> bytes:
    """Build a minimal 12-byte legacy .blend header."""
    ptr_char = b"-" if ptr_size == 8 else b"_"
    end_char = b"v" if little_endian else b"V"
    return b"BLENDER" + ptr_char + end_char + b"400"


def _make_blend4x_header(little_endian: bool = True) -> bytes:
    """Build a 17-byte Blender 4.x / file-format 17 header."""
    end_char = b"v" if little_endian else b"V"
    return b"BLENDER17-01" + end_char + b"0500"


def _make_bhead_block(
    code: bytes,
    payload: bytes,
    old_ptr: int = 0xDEADBEEF_CAFEBABE,
    ptr_size: int = 8,
    little_endian: bool = True,
    sdna_index: int = 0,
    count: int = 1,
) -> bytes:
    fmt = "<" if little_endian else ">"
    size_bytes = struct.pack(fmt + "I", len(payload))
    ptr_bytes = struct.pack(fmt + ("Q" if ptr_size == 8 else "I"), old_ptr)
    sdna = struct.pack(fmt + "I", sdna_index)
    count_bytes = struct.pack(fmt + "I", count)
    return code[:4].ljust(4, b"\x00") + size_bytes + ptr_bytes + sdna + count_bytes + payload


def _make_large_bhead_block(
    code: bytes,
    payload: bytes,
    old_ptr: int = 0xDEADBEEF_CAFEBABE,
    little_endian: bool = True,
    sdna_index: int = 0,
    count: int = 1,
) -> bytes:
    fmt = "<" if little_endian else ">"
    header = code[:4].ljust(4, b"\x00")
    header += struct.pack(fmt + "I", sdna_index)
    header += struct.pack(fmt + "Q", old_ptr)
    header += struct.pack(fmt + "Q", len(payload))
    header += struct.pack(fmt + "I", count)
    header += struct.pack(fmt + "I", 0)
    return header + payload


def _make_endb(ptr_size: int = 8, little_endian: bool = True) -> bytes:
    fmt = "<" if little_endian else ">"
    return b"ENDB" + struct.pack(fmt + "I", 0) + b"\x00" * ptr_size + struct.pack(fmt + "II", 0, 0)


def _make_endb_large(little_endian: bool = True) -> bytes:
    return _make_large_bhead_block(b"ENDB", b"", old_ptr=0, little_endian=little_endian)


def _synthetic_blend(
    n_blocks: int = 3,
    ptr_size: int = 8,
    little_endian: bool = True,
    volatile_ptr: int = 0xDEADBEEF_CAFEBABE,
) -> bytes:
    """Build a minimal valid legacy .blend file with n_blocks of synthetic geometry."""
    header = _make_blend_header(ptr_size, little_endian)
    body = b""
    for i in range(n_blocks):
        payload = f"geometry_data_block_{i:03d}".encode() * 16
        body += _make_bhead_block(b"ME\x00\x00", payload, old_ptr=volatile_ptr, ptr_size=ptr_size)
    body += _make_endb(ptr_size, little_endian)
    return header + body


def _synthetic_blend_v17(
    blocks: list[tuple[bytes, bytes]] | None = None,
    *,
    volatile_ptr: int = 0xDEADBEEF_CAFEBABE,
    little_endian: bool = True,
) -> bytes:
    """Build a file-format 17 .blend with optional explicit (code, payload) blocks."""
    header = _make_blend4x_header(little_endian)
    body = b""
    if blocks is None:
        blocks = [
            (b"ME\x00\x00", f"geometry_data_block_{i:03d}".encode() * 512)
            for i in range(8)
        ]
    for code, payload in blocks:
        body += _make_large_bhead_block(code, payload, old_ptr=volatile_ptr, little_endian=little_endian)
    body += _make_endb_large(little_endian)
    return header + body


# ---------------------------------------------------------------------------
# Test: decompression
# ---------------------------------------------------------------------------

class TestDecompression:
    def test_raw_blend_passes_through(self):
        raw = _synthetic_blend()
        result = _decompress(raw)
        assert result == raw

    def test_gzip_from_offset_12(self):
        import gzip as _gzip

        header = _make_blend_header()
        body = b"GEOMETRY_DATA" * 100
        compressed = _gzip.compress(body)
        data = header + compressed
        result = _decompress(data)
        assert result == header + body

    def test_zstd_whole_file(self):
        pytest.importorskip("zstandard")
        import zstandard as zstd

        raw = _synthetic_blend()
        compressed = zstd.ZstdCompressor().compress(raw)
        result = _decompress(compressed)
        assert result == raw


# ---------------------------------------------------------------------------
# Test: header parsing (ABI detection)
# ---------------------------------------------------------------------------

class TestHeaderParsing:
    def test_legacy_64bit_le(self):
        data = _make_blend_header(ptr_size=8, little_endian=True) + b"\x00" * 100
        abi = _parse_abi(data)
        assert abi.ptr_size == 8
        assert abi.little_endian is True
        assert abi.header_end == 12
        assert abi.large_bhead is False

    def test_legacy_32bit_be(self):
        data = _make_blend_header(ptr_size=4, little_endian=False) + b"\x00" * 100
        abi = _parse_abi(data)
        assert abi.ptr_size == 4
        assert abi.little_endian is False
        assert abi.header_end == 12
        assert abi.large_bhead is False

    def test_blender4x_header(self):
        data = _make_blend4x_header(little_endian=True) + b"\x00" * 100
        abi = _parse_abi(data)
        assert abi.ptr_size == 8
        assert abi.little_endian is True
        assert abi.header_end == 17
        assert abi.large_bhead is True

    def test_invalid_magic_raises(self):
        with pytest.raises(ValueError, match="Not a valid"):
            _parse_abi(b"NOTBLEND" + b"\x00" * 20)


# ---------------------------------------------------------------------------
# Test: block walker
# ---------------------------------------------------------------------------

class TestIterBheads:
    def test_walks_legacy_blocks(self):
        data = _synthetic_blend(n_blocks=3)
        abi = _parse_abi(data)
        blocks = list(_iter_bheads(data, abi))
        assert len(blocks) == 4  # 3 ME + ENDB
        assert blocks[0].code == b"ME\x00\x00"
        assert blocks[-1].code == b"ENDB"

    def test_walks_v17_blocks(self):
        data = _synthetic_blend_v17()
        abi = _parse_abi(data)
        blocks = list(_iter_bheads(data, abi))
        assert len(blocks) == 9  # 8 ME + ENDB
        assert all(isinstance(b, BHead) for b in blocks)
        assert blocks[-1].code == b"ENDB"
        assert abi.large_bhead is True
        assert blocks[0].header_size == 32


# ---------------------------------------------------------------------------
# Test: BHEAD pointer zeroing
# ---------------------------------------------------------------------------

class TestBheadPointerZeroing:
    def test_pointers_are_zeroed_legacy(self):
        volatile_ptr = 0xDEADBEEF_CAFEBABE
        data = _synthetic_blend(n_blocks=4, volatile_ptr=volatile_ptr)
        abi = _parse_abi(data)
        zeroed, count = _zero_pointers(data, abi)
        assert count == 4
        ptr_bytes = struct.pack("<Q", volatile_ptr)
        assert ptr_bytes in data
        assert ptr_bytes not in zeroed

    def test_pointers_are_zeroed_v17(self):
        volatile_ptr = 0xDEADBEEF_CAFEBABE
        data = _synthetic_blend_v17(volatile_ptr=volatile_ptr)
        abi = _parse_abi(data)
        zeroed, count = _zero_pointers(data, abi)
        assert count == 8
        ptr_bytes = struct.pack("<Q", volatile_ptr)
        assert ptr_bytes in data
        assert ptr_bytes not in zeroed

    def test_payload_data_unchanged(self):
        data = _synthetic_blend(n_blocks=2)
        abi = _parse_abi(data)
        zeroed, _ = _zero_pointers(data, abi)
        assert b"geometry_data_block_000" in zeroed
        assert b"geometry_data_block_001" in zeroed

    def test_endb_terminates_correctly(self):
        data = _synthetic_blend(n_blocks=2)
        abi = _parse_abi(data)
        zeroed, _ = _zero_pointers(data, abi)
        assert b"ENDB" in zeroed


# ---------------------------------------------------------------------------
# Test: semantic anchors
# ---------------------------------------------------------------------------

class TestSemanticAnchors:
    def test_v17_anchors_at_block_ends(self):
        data = _synthetic_blend_v17()
        abi = _parse_abi(data)
        block_ends = {
            b.offset + b.header_size + b.data_size
            for b in _iter_bheads(data, abi)
            if b.code != b"ENDB"
        }
        anchors = extract_semantic_anchors(data, min_group=32 * 1024)
        assert anchors
        assert anchors == sorted(anchors)
        assert all(a in block_ends for a in anchors)
        assert all(a > 0 and a < len(data) for a in anchors)

    def test_test_block_isolated(self):
        big = b"X" * (48 * 1024)
        thumb = b"THUMBNAIL_PREVIEW" * 4096
        data = _synthetic_blend_v17(
            blocks=[
                (b"DATA", big),
                (b"TEST", thumb),
                (b"DATA", big),
            ]
        )
        abi = _parse_abi(data)
        blocks = [b for b in _iter_bheads(data, abi) if b.code != b"ENDB"]
        test_block = next(b for b in blocks if b.code == b"TEST")
        test_start = test_block.offset
        test_end = test_block.offset + test_block.header_size + test_block.data_size

        anchors = extract_semantic_anchors(data, min_group=64 * 1024)
        assert test_start in anchors
        assert test_end in anchors

    def test_chunk_dcc_file_uses_anchors(self, tmp_path: Path):
        data = _synthetic_blend_v17()
        f = tmp_path / "scene.blend"
        f.write_bytes(data)
        chunks = chunk_dcc_file(f)
        assert len(chunks) > 1
        chunks2 = chunk_dcc_file(f)
        assert [(c.offset, c.size, c.content_hash) for c in chunks] == [
            (c.offset, c.size, c.content_hash) for c in chunks2
        ]


# ---------------------------------------------------------------------------
# Test: determinism across saves
# ---------------------------------------------------------------------------

class TestDeterminism:
    def test_same_geometry_different_ptrs_is_identical(self, monkeypatch):
        monkeypatch.setenv("CHIMERA_BLEND_ZERO_OLD_PTR", "1")
        data_session1 = _synthetic_blend(volatile_ptr=0x7FFF_1234_ABCD_0001)
        data_session2 = _synthetic_blend(volatile_ptr=0x7FFF_9999_DEAD_BEEF)
        assert data_session1 != data_session2
        assert canonicalize(data_session1) == canonicalize(data_session2)

    def test_changed_geometry_produces_different_canonical(self, monkeypatch):
        monkeypatch.setenv("CHIMERA_BLEND_ZERO_OLD_PTR", "1")
        data_v1 = _synthetic_blend(n_blocks=2, volatile_ptr=0x1111)
        data_v2 = _synthetic_blend(n_blocks=3, volatile_ptr=0x1111)
        assert canonicalize(data_v1) != canonicalize(data_v2)

    def test_renumber_deterministic_v17(self, monkeypatch):
        monkeypatch.setenv("CHIMERA_BLEND_PTR_RENUMBER", "1")
        monkeypatch.delenv("CHIMERA_BLEND_ZERO_OLD_PTR", raising=False)
        d1 = _synthetic_blend_v17(volatile_ptr=0x1000_0000_0001)
        d2 = _synthetic_blend_v17(volatile_ptr=0x2000_0000_0002)
        assert d1 != d2
        assert canonicalize(d1) == canonicalize(d2)

    def test_renumber_idempotent(self, monkeypatch):
        monkeypatch.setenv("CHIMERA_BLEND_PTR_RENUMBER", "1")
        raw = _synthetic_blend_v17()
        once = canonicalize(raw)
        twice = canonicalize(once)
        assert once == twice

    def test_renumber_structural_integrity(self):
        blocks = [(b"ME\x00\x00", f"block_{i}".encode() * 128) for i in range(4)]
        body = _make_blend4x_header()
        for i, (code, payload) in enumerate(blocks):
            body += _make_large_bhead_block(code, payload, old_ptr=0x1000 + i)
        body += _make_endb_large()
        raw = body
        abi = _parse_abi(raw)
        renumbered = _renumber_pointers(raw, abi)
        before = [b for b in _iter_bheads(raw, abi) if b.code != b"ENDB"]
        after = [b for b in _iter_bheads(renumbered, abi) if b.code != b"ENDB"]
        assert len(before) == len(after)
        assert [b.code for b in before] == [b.code for b in after]
        assert [b.data_size for b in before] == [b.data_size for b in after]
        ptrs = {b.old_ptr for b in after}
        assert len(ptrs) == len(after)
        assert 0 not in ptrs


# ---------------------------------------------------------------------------
# Test: registry routing
# ---------------------------------------------------------------------------

class TestRegistry:
    def test_blend_extension_routes_to_canonicalizer(self, tmp_path: Path):
        blend_data = _synthetic_blend()
        f = tmp_path / "test.blend"
        f.write_bytes(blend_data)
        result = canonicalize_file(f)
        assert result is not None
        assert result[:7] == b"BLENDER"

    def test_unknown_extension_returns_none(self, tmp_path: Path):
        f = tmp_path / "scene.fbx"
        f.write_bytes(b"FBX_DATA_HERE")
        assert canonicalize_file(f) is None

    def test_dcc_hint_overrides_extension(self, tmp_path: Path):
        blend_data = _synthetic_blend()
        f = tmp_path / "mystery.bin"
        f.write_bytes(blend_data)
        result = canonicalize_file(f, dcc_hint="blender")
        assert result is not None

    def test_maya_ascii_is_canonicalized(self, tmp_path: Path):
        f = tmp_path / "scene.ma"
        f.write_bytes(b'//Maya ASCII 2024 scene\nfileInfo "os" "Linux";\n')
        result = canonicalize_file(f)
        assert result is not None
        assert b"//Maya ASCII scene" in result
        assert b"Linux" not in result
        assert b"chimera.canonical" in result
