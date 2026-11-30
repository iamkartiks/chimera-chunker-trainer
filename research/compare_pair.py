"""Compare two local files without changing them; outputs measurements as JSON."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dcc_chunker.chunking import ChunkingConfig, chunk_file


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('target', type=Path)
    args = parser.parse_args()
    a, b = args.base.resolve(), args.target.resolve()
    if not a.is_file() or not b.is_file():
        parser.error('both arguments must be existing files')
    raw_a, raw_b = a.read_bytes(), b.read_bytes()
    result = {'base_bytes': len(raw_a), 'target_bytes': len(raw_b),
              'base_sha256': sha256(raw_a), 'target_sha256': sha256(raw_b),
              'methods': {}}
    for name, cfg in [('cdc_default', ChunkingConfig()),
                      ('cdc_16k', ChunkingConfig(min=4096, avg=16384, max=65536))]:
        start = time.perf_counter()
        ca, cb = chunk_file(a, cfg), chunk_file(b, cfg)
        payloads = {c.content_hash: raw_a[c.offset:c.offset+c.size] for c in ca}
        initial = sum(map(len, payloads.values()))
        new = 0
        for c in cb:
            if c.content_hash not in payloads:
                payloads[c.content_hash] = raw_b[c.offset:c.offset+c.size]
                new += c.size
        rebuilt = b''.join(payloads[c.content_hash] for c in cb)
        result['methods'][name] = {'base_unique_payload_bytes': initial,
            'target_added_payload_bytes': new, 'base_chunks': len(ca),
            'target_chunks': len(cb), 'target_restore_matches': rebuilt == raw_b,
            'elapsed_seconds': round(time.perf_counter() - start, 3),
            'excludes': 'manifest, index, filesystem allocation, compression'}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            za, zb, patch, restored = [tmp / x for x in ('a.zst', 'b.zst', 'patch.zst', 'restored')]
            start = time.perf_counter()
            for source, dest in ((a, za), (b, zb)):
                subprocess.run(['zstd', '-q', '-f', str(source), '-o', str(dest)], check=True)
            # zstd refuses to use the same path for both dictionary and input.
            patch_target = b
            if a.samefile(b):
                patch_target = tmp / 'target-copy'
                patch_target.write_bytes(raw_b)
            subprocess.run(['zstd', '-q', '-f', f'--patch-from={a}', str(patch_target), '-o', str(patch)], check=True)
            subprocess.run(['zstd', '-q', '-d', '-f', f'--patch-from={a}', str(patch), '-o', str(restored)], check=True)
            result['methods']['zstd_cli_default'] = {
                'base_independent_bytes': za.stat().st_size,
                'target_independent_bytes': zb.stat().st_size,
                'target_patch_bytes': patch.stat().st_size,
                'target_restore_matches': restored.read_bytes() == raw_b,
                'elapsed_seconds_all_operations': round(time.perf_counter()-start, 3),
                'excludes': 'metadata, filesystem allocation; patch requires original base'}
    except FileNotFoundError:
        result['methods']['zstd_cli_default'] = {'skipped': 'zstd executable not found'}
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
