"""
Chimera Blender DCC Canonicalizer
==================================
Strips Blender's save-time volatility sources before FastCDC chunking:

  1. Transparent decompression — Blender 4.x wraps the entire file in a Zstd frame;
     older versions use GZip from byte 12. We unwrap to raw BLEND bytes first.

  2. BHEAD old_ptr handling — every file-block header contains a field holding the
     original heap address from the saving process (volatile due to OS ASLR).
     Optional zeroing or DNA-guided renumbering makes saves deterministic.

  3. Block-aligned semantic anchors — forced FastCDC cuts at BHEAD boundaries.

Format reference:
  https://wiki.blender.org/wiki/Development/Architecture/File_Format
  Header (legacy/3.x): BLENDER[-_]v### (12 bytes)
  Header (4.x+):       BLENDER17-01v#### (17 bytes)
  Legacy block:        [code:4][size:4][old_ptr][sdna:4][count:4][data]
  LargeBHead (v17+):   [code:4][sdna:4][old_ptr:8][len:8][count:4][pad:4][data]
"""
from __future__ import annotations

import gzip
import io
import os
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Final, NamedTuple

try:
    # pyrefly: ignore [missing-import]
    import zstandard as zstd_mod
except ImportError:  # pragma: no cover
    zstd_mod = None  # type: ignore

from dcc_chunker.blender.sdna import SDNAStruct, parse_sdna

_DANGLING_PTR_SENTINEL: Final[int] = 0xFFFF_FFFF_FFFF_FFFF
_ISOLATE_CODES: Final[frozenset[bytes]] = frozenset({b"TEST"})


class _BlendABI(NamedTuple):
    ptr_size: int       # 4 or 8 bytes
    little_endian: bool
    header_end: int     # byte offset where first block begins
    large_bhead: bool   # True for file-format 17 (LargeBHead, 32-byte headers)


class BHead(NamedTuple):
    code: bytes
    offset: int
    header_size: int
    old_ptr: int
    old_ptr_offset: int
    sdna_index: int
    count: int
    data_size: int


# ---------------------------------------------------------------------------
# Decompression
# ---------------------------------------------------------------------------

def _decompress(data: bytes) -> bytes:
    """
    Strip any outer Zstd or GZip wrapper transparently.

    Blender 4.x: entire file is a single Zstd frame (starts with 0x28 B5 2F FD).
    Blender 3.x: bytes 0-11 are header, bytes 12+ are a Zstd or GZip frame.
    Blender 2.x: bytes 0-11 are header, bytes 12+ are GZip.
    Uncompressed: returned as-is.

    IMPORTANT: Blender .blend files are Zstd *multi-frame* streams. A naive
    ZstdDecompressor().decompress() call stops at the first frame boundary
    and silently truncates the output to ~66 KB instead of the full ~32 MB.
    We use stream_reader with read_across_frames=True to consume all frames.
    """
    # Blender 4.x — whole file is Zstd (multi-frame)
    if data[:4] == b"\x28\xb5\x2f\xfd":
        if zstd_mod is None:
            raise RuntimeError("zstandard package required to decompress Blender 4.x files")
        dctx = zstd_mod.ZstdDecompressor()
        with dctx.stream_reader(io.BytesIO(data), read_across_frames=True) as reader:
            return reader.read()

    if len(data) < 13:
        return data

    body = data[12:]

    # Blender 3.x — body starts with Zstd (multi-frame)
    if body[:4] == b"\x28\xb5\x2f\xfd":
        if zstd_mod is None:
            raise RuntimeError("zstandard package required to decompress Blender 3.x files")
        dctx = zstd_mod.ZstdDecompressor()
        with dctx.stream_reader(io.BytesIO(body), read_across_frames=True) as reader:
            return data[:12] + reader.read()

    # Legacy — body starts with GZip
    if body[:2] == b"\x1f\x8b":
        with gzip.open(io.BytesIO(body)) as gz:
            return data[:12] + gz.read()

    return data  # already raw


# ---------------------------------------------------------------------------
# Header parsing
# ---------------------------------------------------------------------------

def _parse_abi(data: bytes) -> _BlendABI:
    if len(data) < 12 or data[:7] != b"BLENDER":
        raise ValueError("Not a valid .blend file (bad magic or too short)")

    # Blender 4.2+ / file-format 17: "BLENDER17-01v####" → 17-byte header, LargeBHead
    if len(data) >= 17 and data[7:9] == b"17":
        little_endian = data[12] == ord("v")
        return _BlendABI(
            ptr_size=8,
            little_endian=little_endian,
            header_end=17,
            large_bhead=True,
        )

    # Legacy: byte 7 = '-' (64-bit) or '_' (32-bit), byte 8 = 'v' (LE) or 'V' (BE)
    ptr_size = 8 if data[7] == ord("-") else 4
    little_endian = data[8] == ord("v")
    return _BlendABI(
        ptr_size=ptr_size,
        little_endian=little_endian,
        header_end=12,
        large_bhead=False,
    )


def _header_size(abi: _BlendABI) -> int:
    return 32 if abi.large_bhead else 16 + abi.ptr_size


def _iter_bheads(data: bytes, abi: _BlendABI) -> Iterator[BHead]:
    """
    Walk every BHEAD block in a decompressed .blend file.

    Yields one record per block (including ENDB). Stops cleanly on truncation.
    """
    hdr_size = _header_size(abi)
    fmt_u32 = "<I" if abi.little_endian else ">I"
    fmt_u64 = "<Q" if abi.little_endian else ">Q"
    fmt_u32_pair = "<II" if abi.little_endian else ">II"
    fmt_ptr = fmt_u64 if abi.ptr_size == 8 else ("<I" if abi.little_endian else ">I")
    offset = abi.header_end

    while offset + hdr_size <= len(data):
        code = data[offset : offset + 4]

        if abi.large_bhead:
            (sdna_index,) = struct.unpack_from(fmt_u32, data, offset + 4)
            (old_ptr,) = struct.unpack_from(fmt_u64, data, offset + 8)
            (data_size,) = struct.unpack_from(fmt_u64, data, offset + 16)
            (count,) = struct.unpack_from(fmt_u32, data, offset + 24)
            old_ptr_offset = offset + 8
        else:
            (data_size,) = struct.unpack_from(fmt_u32, data, offset + 4)
            (old_ptr,) = struct.unpack_from(fmt_ptr, data, offset + 8)
            sdna_index, count = struct.unpack_from(fmt_u32_pair, data, offset + 8 + abi.ptr_size)
            old_ptr_offset = offset + 8

        yield BHead(
            code=code,
            offset=offset,
            header_size=hdr_size,
            old_ptr=old_ptr,
            old_ptr_offset=old_ptr_offset,
            sdna_index=sdna_index,
            count=count,
            data_size=data_size,
        )

        if code == b"ENDB":
            break

        block_total = hdr_size + data_size
        if offset + block_total > len(data):
            break
        offset += block_total


def _block_end(bhead: BHead) -> int:
    if bhead.code == b"ENDB":
        return bhead.offset + bhead.header_size
    return bhead.offset + bhead.header_size + bhead.data_size


# ---------------------------------------------------------------------------
# BHEAD old_ptr zeroing
# ---------------------------------------------------------------------------

def _zero_pointers(data: bytes, abi: _BlendABI) -> tuple[bytes, int]:
    """
    Walk every BHEAD block and replace header old_ptr with zeros.

    Warning: zeroing all old_ptr values collapses every block to address 0 and
    breaks Blender relinking. Use only as an opt-in dedup measurement tool;
    prefer ``CHIMERA_BLEND_PTR_RENUMBER`` for loadable canonical output.
    """
    out = bytearray(data)
    zeroed = 0
    for bhead in _iter_bheads(data, abi):
        if bhead.code == b"ENDB":
            break
        out[bhead.old_ptr_offset : bhead.old_ptr_offset + abi.ptr_size] = b"\x00" * abi.ptr_size
        zeroed += 1
    return bytes(out), zeroed


# ---------------------------------------------------------------------------
# DNA-guided pointer renumbering
# ---------------------------------------------------------------------------

def _pack_ptr(value: int, abi: _BlendABI) -> bytes:
    fmt = "<Q" if abi.little_endian else ">Q"
    if abi.ptr_size == 4:
        fmt = "<I" if abi.little_endian else ">I"
    return struct.pack(fmt, value & ((1 << (abi.ptr_size * 8)) - 1))


def _read_ptr(buf: bytes, offset: int, abi: _BlendABI) -> int:
    fmt = "<Q" if abi.little_endian else ">Q"
    if abi.ptr_size == 4:
        fmt = "<I" if abi.little_endian else ">I"
    (value,) = struct.unpack_from(fmt, buf, offset)
    return value


def _write_ptr(out: bytearray, offset: int, value: int, abi: _BlendABI) -> None:
    out[offset : offset + abi.ptr_size] = _pack_ptr(value, abi)


def _remap_ptr(value: int, addr_map: dict[int, int]) -> int:
    if value == 0:
        return 0
    if value in addr_map:
        return addr_map[value]
    return _DANGLING_PTR_SENTINEL


def _rewrite_typed_payload(
    out: bytearray,
    payload_offset: int,
    payload: bytes,
    sdna_struct: SDNAStruct,
    count: int,
    addr_map: dict[int, int],
    abi: _BlendABI,
) -> None:
    struct_size = sdna_struct.size
    for inst in range(count):
        base = payload_offset + inst * struct_size
        for field in sdna_struct.fields:
            if not field.is_pointer:
                continue
            for elem in range(field.array_len):
                off = base + field.offset + elem * abi.ptr_size
                old = _read_ptr(payload, off - payload_offset, abi)
                _write_ptr(out, off, _remap_ptr(old, addr_map), abi)


def _rewrite_raw_data_payload(
    out: bytearray,
    payload_offset: int,
    payload: bytes,
    addr_map: dict[int, int],
    abi: _BlendABI,
) -> None:
    if abi.ptr_size == 0 or len(payload) % abi.ptr_size != 0:
        return
    n = len(payload) // abi.ptr_size
    for i in range(n):
        off = payload_offset + i * abi.ptr_size
        old = _read_ptr(payload, i * abi.ptr_size, abi)
        if old != 0 and old not in addr_map:
            return
    for i in range(n):
        off = payload_offset + i * abi.ptr_size
        old = _read_ptr(payload, i * abi.ptr_size, abi)
        _write_ptr(out, off, _remap_ptr(old, addr_map), abi)


def _renumber_pointers(data: bytes, abi: _BlendABI) -> bytes:
    """
    Remap every heap address to a deterministic sequential ID in file order.

    Preserves referential integrity so renumbered files remain loadable by Blender.
    """
    blocks = list(_iter_bheads(data, abi))
    addr_map: dict[int, int] = {}
    next_id = 1
    for bhead in blocks:
        if bhead.code == b"ENDB":
            continue
        if bhead.old_ptr and bhead.old_ptr not in addr_map:
            addr_map[bhead.old_ptr] = next_id
            next_id += 1

    sdna_catalog: list[SDNAStruct] | None = None
    for bhead in blocks:
        if bhead.code == b"DNA1" and bhead.data_size > 0:
            payload = data[bhead.offset + bhead.header_size : _block_end(bhead)]
            sdna_catalog = parse_sdna(payload, abi.ptr_size, abi.little_endian)
            break

    out = bytearray(data)
    for bhead in blocks:
        if bhead.code == b"ENDB":
            continue

        _write_ptr(out, bhead.old_ptr_offset, _remap_ptr(bhead.old_ptr, addr_map), abi)

        if bhead.data_size == 0 or bhead.code == b"DNA1":
            continue

        payload_offset = bhead.offset + bhead.header_size
        payload = data[payload_offset:_block_end(bhead)]

        if bhead.sdna_index > 0 and sdna_catalog is not None and bhead.sdna_index < len(sdna_catalog):
            _rewrite_typed_payload(
                out,
                payload_offset,
                payload,
                sdna_catalog[bhead.sdna_index],
                bhead.count,
                addr_map,
                abi,
            )
        elif bhead.sdna_index == 0:
            _rewrite_raw_data_payload(out, payload_offset, payload, addr_map, abi)

    return bytes(out)


# ---------------------------------------------------------------------------
# Semantic anchors
# ---------------------------------------------------------------------------

def extract_semantic_anchors(canonical_data: bytes, *, min_group: int = 64 * 1024) -> list[int]:
    """
    Return deterministic byte offsets for block-aligned FastCDC forced cuts.

    Groups consecutive BHEAD blocks until ``min_group`` bytes, then emits a cut.
    Blocks in ``_ISOLATE_CODES`` (e.g. TEST thumbnail) get start/end cuts so
    volatile preview data dirties only its own chunk(s).
    """
    abi = _parse_abi(canonical_data)
    anchors: list[int] = []
    group_start = 0

    for bhead in _iter_bheads(canonical_data, abi):
        if bhead.code == b"ENDB":
            break

        block_start = bhead.offset
        block_end = _block_end(bhead)

        if bhead.code in _ISOLATE_CODES:
            if block_start > group_start:
                anchors.append(block_start)
            anchors.append(block_end)
            group_start = block_end
            continue

        if block_end - group_start >= min_group:
            anchors.append(block_end)
            group_start = block_end

    return sorted({a for a in anchors if 0 < a < len(canonical_data)})


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _enabled(name: str) -> bool:
    return str(os.environ.get(name, "0")).strip().lower() in ("1", "true", "yes", "on")


def canonicalize(raw_data: bytes) -> bytes:
    """
    Return a canonical version of a .blend file's bytes suitable for
    content-defined chunking. The canonical form is always fully decompressed.

    Optional transforms (env flags, default off):
      - ``CHIMERA_BLEND_PTR_RENUMBER=1`` — DNA-guided pointer renumbering (loadable)
      - ``CHIMERA_BLEND_ZERO_OLD_PTR=1`` — header old_ptr zeroing (measurement only)

    Args:
        raw_data: raw bytes as read from disk (may be compressed)

    Returns:
        Canonical bytes (deterministic across OS saves and machines)

    Raises:
        ValueError: if the data does not look like a .blend file
        RuntimeError: if a required decompression library is missing
    """
    decompressed = _decompress(raw_data)
    abi = _parse_abi(decompressed)

    if _enabled("CHIMERA_BLEND_PTR_RENUMBER"):
        return _renumber_pointers(decompressed, abi)

    if _enabled("CHIMERA_BLEND_ZERO_OLD_PTR"):
        canonical, _ = _zero_pointers(decompressed, abi)
        return canonical

    return decompressed


def canonicalize_path(path: str | Path) -> bytes:
    """Convenience wrapper that reads a file and canonicalizes it."""
    return canonicalize(Path(path).read_bytes())
