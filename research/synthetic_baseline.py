"""Small deterministic byte-level experiment, not a Maya compatibility test.

Run from the repository root: python3.11 research/synthetic_baseline.py
"""
from pathlib import Path
import random
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dcc_chunker.chunking import ChunkingConfig, chunk_file
from dcc_chunker.maya.canonicalize import extract_semantic_anchors
from dcc_chunker.store import DeduplicatedStore, compare_files


def scene():
    rng = random.Random(19)
    lines = ['//Maya ASCII 2024 scene', 'requires maya "2024";',
             'fileInfo "application" "maya";']
    for i in range(4000):
        values = ' '.join(f'{rng.random():.8f}' for _ in range(12))
        lines.extend((f'createNode animCurveTL -n "curve{i}";',
                      f'  setAttr ".ktv[0:5]" {values};'))
    return ('\n'.join(lines) + '\n').encode()


def overlap(a, b):
    seen = {c.content_hash for c in a}
    return sum(c.size for c in b if c.content_hash in seen) / sum(c.size for c in b) * 100


def main():
    original = scene()
    changed = original.replace(b'curve2000";', b'curve2000"; // edit', 1)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        a, b = root / 'v1.ma', root / 'v2.ma'
        a.write_bytes(original)
        b.write_bytes(changed)
        print(f'Input bytes: {len(original)}, {len(changed)}; edit: one inserted comment')
        for label, cfg in [('default', ChunkingConfig()),
                           ('16 KiB target', ChunkingConfig(min=4096, avg=16384, max=65536))]:
            ca, cb = chunk_file(a, cfg), chunk_file(b, cfg)
            print(f'Raw CDC {label}: {overlap(ca, cb):.2f}% target reuse; chunks {len(ca)}/{len(cb)}')
        ca = chunk_file(a, forced_cuts=set(extract_semantic_anchors(original)))
        cb = chunk_file(b, forced_cuts=set(extract_semantic_anchors(changed)))
        print(f'Raw anchors: {overlap(ca, cb):.2f}% target reuse; chunks {len(ca)}/{len(cb)}')
        report = compare_files(a, b, dcc_aware=True)
        print(f'Current DCC-aware report: {report.dedup_percentage:.2f}% (mixed byte domains)')
        try:
            DeduplicatedStore(root / 'store').ingest_file(a, 'scene', dcc_aware=True)
        except Exception as exc:
            print(f'DCC-aware ingest: {type(exc).__name__}: {exc}')
        try:
            patch = root / 'delta.zst'
            restored = root / 'restored.ma'
            subprocess.run(['zstd', '-q', f'--patch-from={a}', str(b), '-o', str(patch)], check=True)
            subprocess.run(['zstd', '-q', '-d', f'--patch-from={a}', str(patch), '-o', str(restored)], check=True)
            print(f'zstd patch: {patch.stat().st_size} bytes; byte-identical restore: {restored.read_bytes() == changed}')
        except FileNotFoundError:
            print('zstd executable unavailable; patch experiment skipped')


if __name__ == '__main__':
    main()
