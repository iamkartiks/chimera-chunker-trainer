#!/usr/bin/env python3
"""Compare ordered Maya ASCII versions locally; requires Python 3.8+ only."""
import argparse
import gzip
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

BLOCK_SIZES = (16 * 1024, 64 * 1024, 1024 * 1024)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(data)
    return digest.hexdigest()


def inspect(path):
    with path.open('rb') as stream:
        magic = stream.read(4)
    kind = 'gzip' if magic[:2] == b'\x1f\x8b' else 'uncompressed_or_unknown'
    info = {'bytes': path.stat().st_size, 'sha256': file_hash(path), 'container': kind}
    if magic == b'\x28\xb5\x2f\xfd':
        info['container'] = 'zstandard_unknown_for_maya'
        info['text_inspection'] = 'skipped: unsupported container'
        return info
    opener = gzip.open if kind == 'gzip' else open
    counts = {'create_node_lines': 0, 'animation_curve_node_lines': 0,
              'keyframe_attribute_lines': 0, 'reference_command_lines': 0}
    decoded_bytes = 0
    try:
        with opener(path, 'rb') as stream:
            for line in stream:
                decoded_bytes += len(line)
                stripped = line.lstrip()
                counts['create_node_lines'] += stripped.startswith(b'createNode ')
                counts['animation_curve_node_lines'] += stripped.startswith(b'createNode animCurve')
                counts['keyframe_attribute_lines'] += stripped.startswith(b'setAttr ') and b'.ktv[' in line
                counts['reference_command_lines'] += stripped.startswith(b'file -r')
        info['text_inspection'] = 'line-based heuristic; does not validate Maya syntax'
        info['decoded_bytes'] = decoded_bytes
        info['line_counts'] = counts
    except (OSError, EOFError, zlib.error) as exc:
        info['text_inspection'] = 'failed: ' + type(exc).__name__
    return info


def index_blocks(path, size):
    index = {}
    with path.open('rb') as stream:
        while True:
            offset = stream.tell()
            data = stream.read(size)
            if not data:
                break
            key = (sha(data), len(data))
            index.setdefault(key, offset)
    return index


def compare_blocks(base, target, size, target_hash):
    start = time.perf_counter()
    index = index_blocks(base, size)
    base_unique = sum(key[1] for key in index)
    new_keys = set()
    reused = new_bytes = blocks = 0
    digest = hashlib.sha256()
    with base.open('rb') as a, target.open('rb') as b:
        while True:
            data = b.read(size)
            if not data:
                break
            blocks += 1
            key = (sha(data), len(data))
            if key in index:
                a.seek(index[key])
                restored = a.read(len(data))
                if restored != data:
                    raise RuntimeError('hash collision or input changed during comparison')
                reused += len(data)
            else:
                restored = data
                if key not in new_keys:
                    new_keys.add(key)
                    new_bytes += len(data)
            digest.update(restored)
    return {'block_bytes': size, 'target_blocks': blocks, 'base_unique_payload_bytes': base_unique,
            'target_reused_from_base_bytes': reused, 'target_new_unique_payload_bytes': new_bytes,
            'target_reconstruction_sha256_matches': digest.hexdigest() == target_hash,
            'elapsed_seconds': round(time.perf_counter() - start, 3),
            'excludes': 'storage index, manifests, filesystem overhead, compression'}


def run_zstd(base, target, target_hash):
    binary = shutil.which('zstd')
    if binary is None:
        return {'status': 'skipped: zstd executable not found'}
    start = time.perf_counter()
    try:
        with tempfile.TemporaryDirectory(prefix='maya-compare-') as temp:
            root = Path(temp)
            packed_a, packed_b, patch, restore = [root / name for name in ('a.zst', 'b.zst', 'patch.zst', 'restored')]
            for source, dest in ((base, packed_a), (target, packed_b)):
                subprocess.run([binary, '-q', '-f', str(source), '-o', str(dest)], check=True, capture_output=True)
            patch_target = target
            if base.samefile(target):
                patch_target = root / 'target-copy'
                shutil.copyfile(target, patch_target)
            subprocess.run([binary, '-q', '-f', '--patch-from=' + str(base), str(patch_target), '-o', str(patch)], check=True, capture_output=True)
            subprocess.run([binary, '-q', '-d', '-f', '--patch-from=' + str(base), str(patch), '-o', str(restore)], check=True, capture_output=True)
            return {'status': 'ok', 'base_independent_bytes': packed_a.stat().st_size,
                    'target_independent_bytes': packed_b.stat().st_size, 'target_patch_bytes': patch.stat().st_size,
                    'target_reconstruction_sha256_matches': file_hash(restore) == target_hash,
                    'elapsed_seconds_all_operations': round(time.perf_counter() - start, 3),
                    'excludes': 'metadata and filesystem overhead; patch requires the exact original base'}
    except (OSError, subprocess.CalledProcessError) as exc:
        return {'status': 'failed: ' + type(exc).__name__}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path, help='two or more scene versions in chronological order')
    parser.add_argument('--zstd', action='store_true', help='also compare zstd compression and verified patch (uses temporary disk space)')
    args = parser.parse_args()
    if len(args.files) < 2:
        parser.error('provide at least two files in chronological order')
    paths = [p.resolve() for p in args.files]
    if any(not p.is_file() for p in paths):
        parser.error('all input paths must be existing regular files')
    try:
        files = [inspect(p) for p in paths]
        pairs = []
        for i in range(len(paths) - 1):
            pair = {'base_index': i + 1, 'target_index': i + 2,
                    'fixed_blocks': [compare_blocks(paths[i], paths[i + 1], size, files[i + 1]['sha256']) for size in BLOCK_SIZES]}
            if args.zstd:
                pair['zstd'] = run_zstd(paths[i], paths[i + 1], files[i + 1]['sha256'])
            pairs.append(pair)
        # Detect files changed during the multiple passes.
        if any(file_hash(path) != info['sha256'] for path, info in zip(paths, files)):
            raise RuntimeError('an input file changed during comparison; retry with stable copies')
        print(json.dumps({'schema': 'maya-comparison-v1', 'python': platform.python_version(),
                          'files_in_argument_order': files, 'adjacent_pairs': pairs}, indent=2))
    except (OSError, RuntimeError) as exc:
        print('Comparison failed: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
