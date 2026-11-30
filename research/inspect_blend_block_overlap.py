"""Summarize decoded Blender block overlap; no source contents are printed."""
import argparse
from collections import Counter
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dcc_chunker.blender.canonicalize import _iter_bheads, _parse_abi


def sha(data):
    return hashlib.sha256(data).digest()


def scan(data):
    abi = _parse_abi(data)
    blocks = list(_iter_bheads(data, abi))
    if not blocks or blocks[-1].code != b'ENDB':
        raise ValueError('block stream did not reach ENDB')
    if blocks[-1].offset + blocks[-1].header_size != len(data):
        raise ValueError('block stream has trailing bytes')
    return abi, blocks


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('base', type=Path)
    p.add_argument('target', type=Path)
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        paths = [root / 'base', root / 'target']
        for source, target in zip((a.base, a.target), paths):
            subprocess.run(['zstd', '-q', '-d', str(source), '-o', str(target)], check=True)
        base, target = [p.read_bytes() for p in paths]
    aa, ab = scan(base)
    ba, bb = scan(target)
    def full(data, b):
        return data[b.offset:b.offset + b.header_size + b.data_size]
    def payload(data, b):
        return data[b.offset+b.header_size:b.offset+b.header_size+b.data_size]
    full_base = {sha(full(base, b)) for b in ab}
    payload_base = {sha(payload(base, b)) for b in ab}
    full_bytes = sum(len(full(target, b)) for b in bb if sha(full(target, b)) in full_base)
    payload_bytes = sum(b.data_size for b in bb if sha(payload(target, b)) in payload_base)
    total_payload = sum(b.data_size for b in bb)
    matched = Counter()
    changed = Counter()
    for x, y in zip(ab, bb):
        if x.code == y.code and x.data_size == y.data_size:
            matched['same_position_code_and_size'] += 1
            matched['old_pointer_equal'] += x.old_ptr == y.old_ptr
            matched['payload_equal'] += payload(base, x) == payload(target, y)
            matched['full_block_equal'] += full(base, x) == full(target, y)
            if x.offset == y.offset and x.header_size == y.header_size and aa.ptr_size == ba.ptr_size:
                h1 = base[x.offset:x.offset+x.header_size]
                h2 = target[y.offset:y.offset+y.header_size]
                ptr_start = x.old_ptr_offset - x.offset
                for i, (v1, v2) in enumerate(zip(h1, h2)):
                    if v1 != v2:
                        changed['old_pointer_field_bytes'] += ptr_start <= i < ptr_start + aa.ptr_size
                        changed['other_header_bytes'] += not (ptr_start <= i < ptr_start + aa.ptr_size)
                changed['payload_bytes'] += sum(v1 != v2 for v1, v2 in zip(payload(base, x), payload(target, y)))
    print(json.dumps({'base_bytes':len(base), 'target_bytes':len(target),
        'decoded_same_byte_positions':sum(x == y for x, y in zip(base, target)),
        'base_blocks':len(ab), 'target_blocks':len(bb),
        'target_full_block_bytes_with_a_base_hash_match':full_bytes,
        'target_payload_bytes_with_a_base_hash_match':payload_bytes,
        'target_payload_bytes_total':total_payload,
        'same_ordinal_code_and_size_blocks':dict(matched),
        'changed_bytes_in_aligned_blocks':dict(changed),
        'limitations':'whole-block equality, not optimal byte reuse; hash lookup not direct byte-verified; ordinal alignment not object identity'}, indent=2))


if __name__ == '__main__':
    main()
