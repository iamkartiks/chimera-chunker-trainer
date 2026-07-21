"""
Blender SDNA (struct DNA) parser.

Parses the payload of a DNA1 file block into a struct catalog used for
deterministic pointer renumbering during .blend canonicalization.
"""
from __future__ import annotations

import re
import struct
from typing import NamedTuple

_ARRAY_RE = re.compile(r"\[(\d+)\]")


class SDNAField(NamedTuple):
    offset: int
    size: int
    is_pointer: bool
    array_len: int


class SDNAStruct(NamedTuple):
    name: str
    size: int
    fields: list[SDNAField]


def _align4(offset: int) -> int:
    return (offset + 3) & ~3


def _read_cstring(data: bytes, offset: int) -> tuple[str, int]:
    end = data.index(b"\x00", offset)
    return data[offset:end].decode("ascii", errors="replace"), end + 1


def _array_len(name: str) -> int:
    matches = _ARRAY_RE.findall(name)
    if not matches:
        return 1
    total = 1
    for m in matches:
        total *= int(m)
    return total


def _is_pointer_field(name: str) -> bool:
    return name.startswith("*") or name.startswith("(*")


def parse_sdna(payload: bytes, ptr_size: int, little_endian: bool) -> list[SDNAStruct]:
    """
    Parse an SDNA blob (the payload of a DNA1 block, starting with ``SDNA``).

    Raises:
        ValueError: on malformed SDNA or struct size mismatches.
    """
    if len(payload) < 8 or payload[:4] != b"SDNA":
        raise ValueError("SDNA payload must start with SDNA magic")

    fmt_u16 = "<H" if little_endian else ">H"
    fmt_u32 = "<I" if little_endian else ">I"
    fmt_u16_pair = "<HH" if little_endian else ">HH"
    offset = 4

    def _expect_tag(tag: bytes) -> None:
        nonlocal offset
        if payload[offset : offset + 4] != tag:
            raise ValueError(f"Expected SDNA section {tag!r} at offset {offset}")
        offset += 4

    # NAME section
    _expect_tag(b"NAME")
    (name_count,) = struct.unpack_from(fmt_u32, payload, offset)
    offset += 4
    names: list[str] = []
    for _ in range(name_count):
        name, offset = _read_cstring(payload, offset)
        names.append(name)
    offset = _align4(offset)

    # TYPE section
    _expect_tag(b"TYPE")
    (type_count,) = struct.unpack_from(fmt_u32, payload, offset)
    offset += 4
    types: list[str] = []
    for _ in range(type_count):
        typ, offset = _read_cstring(payload, offset)
        types.append(typ)
    offset = _align4(offset)

    # TLEN section
    _expect_tag(b"TLEN")
    tlen: list[int] = []
    for _ in range(type_count):
        (size,) = struct.unpack_from(fmt_u16, payload, offset)
        offset += 2
        tlen.append(size)
    offset = _align4(offset)

    # STRC section
    _expect_tag(b"STRC")
    (struct_count,) = struct.unpack_from(fmt_u32, payload, offset)
    offset += 4

    structs: list[SDNAStruct] = []
    for _ in range(struct_count):
        (type_index, field_count) = struct.unpack_from(fmt_u16_pair, payload, offset)
        offset += 4
        struct_name = types[type_index]
        struct_size = tlen[type_index]

        fields: list[SDNAField] = []
        field_offset = 0
        for _ in range(field_count):
            (ft_idx, fn_idx) = struct.unpack_from(fmt_u16_pair, payload, offset)
            offset += 4
            field_name = names[fn_idx]
            arr_len = _array_len(field_name)
            is_ptr = _is_pointer_field(field_name)
            if is_ptr:
                fsize = ptr_size * arr_len
            else:
                fsize = tlen[ft_idx] * arr_len
            fields.append(
                SDNAField(
                    offset=field_offset,
                    size=fsize,
                    is_pointer=is_ptr,
                    array_len=arr_len,
                )
            )
            field_offset += fsize

        if field_offset != struct_size:
            raise ValueError(
                f"SDNA struct {struct_name!r} size mismatch: "
                f"computed {field_offset}, expected {struct_size}"
            )
        structs.append(SDNAStruct(name=struct_name, size=struct_size, fields=fields))

    return structs
