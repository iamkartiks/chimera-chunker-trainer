"""
compare_dedup.py
================
Utility script to compare two asset versions and calculate the deduplication ratio.
Compares:
  1. Raw FastCDC Chunking (no preprocessing)
  2. DCC-Aware Chunking (canonicalization + semantic anchors)

Usage:
    python compare_dedup.py path/to/v001.ma path/to/v002.ma
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Add the parent directory to sys.path so we can run from anywhere
HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dcc_chunker.chunking import chunk_file, chunk_dcc_file


def get_dedup_stats(c1: list, c2: list) -> tuple[int, int, float]:
    """Calculate reused chunks count, reused bytes, and deduplication percentage."""
    h1 = {c.content_hash for c in c1}
    reused_count = 0
    reused_bytes = 0
    for c in c2:
        if c.content_hash in h1:
            reused_count += 1
            reused_bytes += c.size
            
    total_bytes = sum(c.size for c in c2)
    ratio = reused_bytes / max(total_bytes, 1)
    return reused_count, reused_bytes, ratio * 100


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Compare deduplication performance of two DCC files."
    )
    ap.add_argument("file1", help="Path to the first (reference) file version.")
    ap.add_argument("file2", help="Path to the second (modified) file version.")
    args = ap.parse_args()

    f1 = Path(args.file1)
    f2 = Path(args.file2)

    if not f1.exists() or not f2.exists():
        print(f"Error: One or both files do not exist.\n  File 1: {f1}\n  File 2: {f2}")
        sys.exit(1)

    print(f"Analyzing Version Pair:")
    print(f"  Ref Version (V1): {f1.name} ({f1.stat().st_size / 1024 / 1024:.2f} MB)")
    print(f"  New Version (V2): {f2.name} ({f2.stat().st_size / 1024 / 1024:.2f} MB)")
    print("-" * 65)

    # 1. Raw FastCDC (No canonicalization/anchors)
    print("Running Raw FastCDC Chunking (No Preprocessing)...")
    try:
        raw_c1 = chunk_file(f1)
        raw_c2 = chunk_file(f2)
        raw_reused_cnt, raw_reused_bytes, raw_pct = get_dedup_stats(raw_c1, raw_c2)
        print(f"  V1 Chunks: {len(raw_c1)} | V2 Chunks: {len(raw_c2)}")
        print(f"  Reused Chunks: {raw_reused_cnt}/{len(raw_c2)} ({raw_reused_cnt/max(len(raw_c2), 1)*100:.1f}%)")
        print(f"  Deduplicated Bytes: {raw_reused_bytes / 1024 / 1024:.2f} MB")
        print(f"  >> Raw Dedup Percentage: {raw_pct:.2f}%")
    except Exception as e:
        print(f"  Raw chunking failed: {e}")
        raw_pct = 0.0

    print("-" * 65)

    # 2. DCC-Aware Chunking (Canonicalization + Anchors)
    print("Running DCC-Aware Chunking (Canonicalization + Semantic Anchors)...")
    try:
        dcc_c1 = chunk_dcc_file(f1)
        dcc_c2 = chunk_dcc_file(f2)
        dcc_reused_cnt, dcc_reused_bytes, dcc_pct = get_dedup_stats(dcc_c1, dcc_c2)
        print(f"  V1 Chunks: {len(dcc_c1)} | V2 Chunks: {len(dcc_c2)}")
        print(f"  Reused Chunks: {dcc_reused_cnt}/{len(dcc_c2)} ({dcc_reused_cnt/max(len(dcc_c2), 1)*100:.1f}%)")
        print(f"  Deduplicated Bytes: {dcc_reused_bytes / 1024 / 1024:.2f} MB")
        print(f"  >> DCC-Aware Dedup Percentage: {dcc_pct:.2f}%")
    except Exception as e:
        print(f"  DCC-Aware chunking failed: {e}")
        dcc_pct = 0.0

    print("-" * 65)
    improvement = dcc_pct - raw_pct
    print(f"Deduplication Gain: +{improvement:.2f}% increase in reuse efficiency.")


if __name__ == "__main__":
    main()
