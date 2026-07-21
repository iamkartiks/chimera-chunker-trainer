"""Tests for Blender SDNA parsing."""
from __future__ import annotations

from pathlib import Path

import pytest

from dcc_chunker.blender.canonicalize import _decompress, _iter_bheads, _parse_abi
from dcc_chunker.blender.sdna import parse_sdna

MATILDA = Path("/Users/zeno/Desktop/matilda_001.blend")


def _matilda_dna1_payload() -> bytes | None:
    if not MATILDA.exists():
        return None
    raw = MATILDA.read_bytes()
    data = _decompress(raw)
    abi = _parse_abi(data)
    for bhead in _iter_bheads(data, abi):
        if bhead.code == b"DNA1":
            start = bhead.offset + bhead.header_size
            return data[start : start + bhead.data_size]
    return None


class TestParseSdna:
    def test_matilda_dna1_parses(self):
        payload = _matilda_dna1_payload()
        if payload is None:
            pytest.skip("matilda_001.blend not available on this machine")
        structs = parse_sdna(payload, ptr_size=8, little_endian=True)
        assert len(structs) > 100
        names = {s.name for s in structs}
        assert "Object" in names
        assert "Mesh" in names

    def test_matilda_object_has_pointer_fields(self):
        payload = _matilda_dna1_payload()
        if payload is None:
            pytest.skip("matilda_001.blend not available on this machine")
        structs = parse_sdna(payload, ptr_size=8, little_endian=True)
        obj = next(s for s in structs if s.name == "Object")
        ptr_fields = [f for f in obj.fields if f.is_pointer]
        assert ptr_fields
        assert sum(f.size for f in obj.fields) == obj.size

    def test_invalid_magic_raises(self):
        with pytest.raises(ValueError, match="SDNA"):
            parse_sdna(b"NOPE", ptr_size=8, little_endian=True)
