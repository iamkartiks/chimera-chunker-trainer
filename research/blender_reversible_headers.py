"""Measure reversible header normalization and original compressed restoration.

Research only: same-aligned Blender headers, in-memory, zstd CLI, no archive.
"""
import argparse
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dcc_chunker.blender.canonicalize import _iter_bheads, _parse_abi
from blender_frame_compare import parse


def run(*args):
    subprocess.run(['zstd', '-q', *map(str, args)], check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('base', type=Path)
    p.add_argument('target', type=Path)
    args = p.parse_args()
    base, base_frames, base_table = parse(args.base)
    target, target_frames, target_table = parse(args.target)
    with tempfile.TemporaryDirectory(prefix='chimera-reversible-') as tmp:
        root = Path(tmp)
        old, new, normal, side, delta, side_z, recovered, side_r = [root / x for x in
            ('base.raw', 'target.raw', 'normalized.raw', 'sidecar', 'delta.zst', 'sidecar.zst', 'normalized-restored', 'sidecar-restored')]
        run('-d', args.base, '-o', old)
        run('-d', args.target, '-o', new)
        a, b = old.read_bytes(), new.read_bytes()
        aa, ba = _parse_abi(a), _parse_abi(b)
        if aa != ba:
            raise ValueError('different ABI; this aligned-only experiment cannot proceed')
        ab, bb = list(_iter_bheads(a, aa)), list(_iter_bheads(b, ba))
        if not ab or not bb or ab[-1].code != b'ENDB' or bb[-1].code != b'ENDB':
            raise ValueError('incomplete block stream')
        normalized = bytearray(b)
        records = bytearray()
        count = 0
        for x, y in zip(ab, bb):
            if (x.offset, x.code, x.data_size, x.old_ptr_offset) != (y.offset, y.code, y.data_size, y.old_ptr_offset):
                continue
            pos = y.old_ptr_offset
            original = b[pos:pos + ba.ptr_size]
            substitute = a[pos:pos + aa.ptr_size]
            if original != substitute:
                records.extend(struct.pack('<Q', pos))
                records.extend(original)
                normalized[pos:pos+ba.ptr_size] = substitute
                count += 1
        normal.write_bytes(normalized)
        side.write_bytes(records)
        run('--patch-from='+str(old), normal, '-o', delta)
        run('-3', side, '-o', side_z)
        run('-d', '--patch-from='+str(old), delta, '-o', recovered)
        run('-d', side_z, '-o', side_r)
        decoded = bytearray(recovered.read_bytes())
        serialized = side_r.read_bytes()
        record_size = 8 + ba.ptr_size
        if len(serialized) % record_size: raise ValueError('bad sidecar')
        for index in range(0, len(serialized), record_size):
            (pos,) = struct.unpack_from('<Q', serialized, index)
            if pos + ba.ptr_size > len(decoded): raise ValueError('bad sidecar offset')
            decoded[pos:pos+ba.ptr_size] = serialized[index+8:index+record_size]
        if decoded != b: raise ValueError('decoded target reconstruction failed')
        payload = delta.stat().st_size + side_z.stat().st_size + (0 if base_table == target_table else len(target_table))
        shared = {f for f, _ in base_frames}
        restored_frames = []
        rows = []
        offset = 0
        for i, (frame, length) in enumerate(target_frames):
            chunk = decoded[offset:offset+length]
            if len(chunk) != length: raise ValueError('short decoded stream')
            offset += length
            if frame in shared:
                restored_frames.append(frame)
                rows.append({'index':i, 'method':'reuse', 'bytes':0})
                continue
            raw, compressed, original, correction, result = [root / (str(i)+'-'+x) for x in ('raw','recompressed','original','correction','result')]
            raw.write_bytes(chunk)
            original.write_bytes(frame)
            run('-3', '--no-check', raw, '-o', compressed)
            run('--patch-from='+str(compressed), original, '-o', correction)
            if correction.stat().st_size < len(frame):
                run('-d', '--patch-from='+str(compressed), correction, '-o', result)
                restored_frame, cost, method = result.read_bytes(), correction.stat().st_size, 'correction'
            else:
                restored_frame, cost, method = frame, len(frame), 'raw'
            if restored_frame != frame: raise ValueError('compressed target frame mismatch')
            payload += cost
            rows.append({'index':i, 'method':method, 'bytes':cost})
            restored_frames.append(restored_frame)
        if offset != len(decoded): raise ValueError('decoded stream length mismatch')
        assembled = b''.join(restored_frames) + target_table
        print(json.dumps({'normalized_header_fields':count, 'sidecar_raw_bytes':len(records),
            'sidecar_zstd_bytes':side_z.stat().st_size, 'normalized_decoded_patch_bytes':delta.stat().st_size,
            'compressed_frame_corrections_or_raw':rows, 'target_added_payload_bytes':payload,
            'target_original_bytes':len(target), 'target_sha256':hashlib.sha256(target).hexdigest(),
            'decoded_target_restored_exactly':decoded == b, 'original_target_restored_exactly':assembled == target,
            'excludes':'base, manifest, index, filesystem overhead and codec/runtime cost'}, indent=2))


if __name__ == '__main__':
    main()
