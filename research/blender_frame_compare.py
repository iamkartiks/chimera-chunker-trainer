#!/usr/bin/env python3
"""Inspect and compare seekable Zstandard frames, preserving the original bytes.

This research tool validates table bounds and frame magic, not decompression or
the entire Zstandard specification. It keeps both files in memory.
"""
import argparse
import hashlib
import json
import subprocess
import struct
import tempfile
from pathlib import Path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def parse(path):
    data = path.read_bytes()
    if len(data) < 17:
        raise ValueError('file too short for seekable zstd footer')
    count, descriptor, magic = struct.unpack_from('<IBI', data, len(data) - 9)
    if magic != 0x8F92EAB1 or descriptor & 0x7f:
        raise ValueError('seekable zstd footer missing or unsupported descriptor')
    entry_size = 12 if descriptor & 0x80 else 8
    table_size = 8 + count * entry_size + 9
    start = len(data) - table_size
    if start < 0:
        raise ValueError('invalid seek table size')
    header, frame_size = struct.unpack_from('<II', data, start)
    if header != 0x184D2A5E or frame_size != table_size - 8:
        raise ValueError('invalid seek table header')
    frames, offset = [], 0
    for i in range(count):
        compressed, decoded = struct.unpack_from('<II', data, start + 8 + i * entry_size)
        if compressed < 4 or offset + compressed > start or data[offset:offset+4] != b'\x28\xb5\x2f\xfd':
            raise ValueError('frame bounds or magic invalid')
        frames.append((data[offset:offset + compressed], decoded))
        offset += compressed
    if offset != start:
        raise ValueError('frame sizes do not cover original data before table')
    return data, frames, data[start:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--zstd-patches', action='store_true', help='test patches against frames at the same index')
    parser.add_argument('--decoded-patches', action='store_true', help='test decoded deltas plus corrections to original compressed frames')
    args = parser.parse_args()
    base, base_frames, base_table = parse(args.base)
    target, target_frames, target_table = parse(args.target)
    known = {digest(frame): frame for frame, _ in base_frames}
    known[digest(base_table)] = base_table
    base_unique = sum(len(x) for x in known.values())
    base_hashes = set(known)
    new_bytes = 0
    target_info, rebuilt = [], []
    for frame, uncompressed in target_frames:
        key = digest(frame)
        shared = key in base_hashes
        if key not in known:
            known[key] = frame
            new_bytes += len(frame)
        if known[key] != frame:
            raise ValueError('hash collision')
        rebuilt.append(known[key])
        target_info.append({'compressed_bytes': len(frame), 'uncompressed_bytes': uncompressed,
                            'matches_base_frame': shared})
    key = digest(target_table)
    if key not in known:
        known[key] = target_table
        new_bytes += len(target_table)
    rebuilt.append(known[key])
    report = {'base': {'bytes': len(base), 'sha256': digest(base),
                              'frames': [{'compressed_bytes': len(x), 'uncompressed_bytes': y} for x, y in base_frames],
                              'seek_table_bytes': len(base_table)},
                      'target': {'bytes': len(target), 'sha256': digest(target), 'frames': target_info,
                                 'seek_table_bytes': len(target_table)},
                      'base_unique_payload_bytes': base_unique, 'target_new_unique_payload_bytes': new_bytes,
                      'seek_table_matches_base': target_table == base_table,
                      'target_reconstruction_sha256_matches': digest(b''.join(rebuilt)) == digest(target),
                      'excludes': 'manifest, index and filesystem overhead'}
    if args.zstd_patches:
        patch_total = 0 if target_table == base_table else len(target_table)
        restored_frames = []
        frame_report = []
        with tempfile.TemporaryDirectory(prefix='blender-frames-') as temp:
            root = Path(temp)
            for i, (frame, _) in enumerate(target_frames):
                if digest(frame) in base_hashes and known[digest(frame)] == frame:
                    restored_frames.append(known[digest(frame)])
                    frame_report.append({'index': i, 'encoding': 'shared', 'added_bytes': 0})
                    continue
                if i >= len(base_frames):
                    restored_frames.append(frame)
                    patch_total += len(frame)
                    frame_report.append({'index': i, 'encoding': 'raw', 'added_bytes': len(frame)})
                    continue
                old, new, patch, decoded = [root / (str(i) + name) for name in ('-old', '-new', '-patch', '-decoded')]
                old.write_bytes(base_frames[i][0])
                new.write_bytes(frame)
                subprocess.run(['zstd', '-q', '--patch-from=' + str(old), str(new), '-o', str(patch)], check=True)
                if patch.stat().st_size < len(frame):
                    subprocess.run(['zstd', '-q', '-d', '--patch-from=' + str(old), str(patch), '-o', str(decoded)], check=True)
                    restored_frames.append(decoded.read_bytes())
                    patch_total += patch.stat().st_size
                    frame_report.append({'index': i, 'encoding': 'patch', 'added_bytes': patch.stat().st_size})
                else:
                    restored_frames.append(frame)
                    patch_total += len(frame)
                    frame_report.append({'index': i, 'encoding': 'raw', 'added_bytes': len(frame)})
        report['same_index_frame_patches'] = {
            'target_added_payload_bytes_including_table': patch_total,
            'frames': frame_report,
            'target_reconstruction_sha256_matches': digest(b''.join(restored_frames) + target_table) == digest(target),
            'excludes': 'base, manifest, index, filesystem overhead; patches depend on the original base frames'}
        compressed_restored_frames = restored_frames
    if args.decoded_patches:
        total = 0 if target_table == base_table else len(target_table)
        restored_frames = []
        rows = []
        with tempfile.TemporaryDirectory(prefix='blender-decoded-') as temp:
            root = Path(temp)
            for i, (frame, _) in enumerate(target_frames):
                if digest(frame) in base_hashes and known[digest(frame)] == frame:
                    restored_frames.append(frame)
                    rows.append({'index': i, 'encoding': 'shared', 'added_bytes': 0})
                    continue
                if i >= len(base_frames):
                    restored_frames.append(frame)
                    total += len(frame)
                    rows.append({'index': i, 'encoding': 'raw', 'added_bytes': len(frame)})
                    continue
                old, new, old_dec, new_dec, delta, restored_dec, recompressed, correction, final = [
                    root / (str(i) + '-' + name) for name in
                    ('old', 'new', 'old-dec', 'new-dec', 'delta', 'restored-dec', 'recompressed', 'correction', 'final')]
                old.write_bytes(base_frames[i][0])
                new.write_bytes(frame)
                def run(*cmd):
                    subprocess.run(['zstd', '-q', *map(str, cmd)], check=True)
                run('-d', old, '-o', old_dec)
                run('-d', new, '-o', new_dec)
                run('--patch-from=' + str(old_dec), new_dec, '-o', delta)
                run('-d', '--patch-from=' + str(old_dec), delta, '-o', restored_dec)
                run('-3', '--no-check', restored_dec, '-o', recompressed)
                run('--patch-from=' + str(recompressed), new, '-o', correction)
                run('-d', '--patch-from=' + str(recompressed), correction, '-o', final)
                if final.read_bytes() != frame:
                    raise ValueError('decoded-patch reconstruction differs from target frame')
                candidate = delta.stat().st_size + correction.stat().st_size
                if candidate < len(frame):
                    total += candidate
                    restored_frames.append(final.read_bytes())
                    rows.append({'index': i, 'encoding': 'decoded_patch_and_correction',
                                 'decoded_patch_bytes': delta.stat().st_size,
                                 'correction_bytes': correction.stat().st_size, 'added_bytes': candidate})
                else:
                    total += len(frame)
                    restored_frames.append(frame)
                    rows.append({'index': i, 'encoding': 'raw', 'added_bytes': len(frame)})
        report['decoded_frame_patches_with_corrections'] = {
            'target_added_payload_bytes_including_table': total, 'frames': rows,
            'target_reconstruction_sha256_matches': digest(b''.join(restored_frames) + target_table) == digest(target),
            'excludes': 'base, manifest, index, filesystem overhead; exact recompressor and base frames are required'}
        decoded_restored_frames = restored_frames
    if args.zstd_patches and args.decoded_patches:
        compressed_rows = report['same_index_frame_patches']['frames']
        decoded_rows = report['decoded_frame_patches_with_corrections']['frames']
        selected, choices, total = [], [], 0 if target_table == base_table else len(target_table)
        for i, (compressed, decoded) in enumerate(zip(compressed_rows, decoded_rows)):
            if decoded['added_bytes'] < compressed['added_bytes']:
                chosen, payload = decoded, decoded_restored_frames[i]
            else:
                chosen, payload = compressed, compressed_restored_frames[i]
            selected.append(payload)
            total += chosen['added_bytes']
            choices.append({'index': i, 'encoding': chosen['encoding'], 'added_bytes': chosen['added_bytes']})
        report['adaptive_frame_patches'] = {
            'target_added_payload_bytes_including_table': total, 'frames': choices,
            'target_reconstruction_sha256_matches': digest(b''.join(selected) + target_table) == digest(target),
            'excludes': 'base, manifest, index, filesystem overhead and candidate-selection cost'}
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
