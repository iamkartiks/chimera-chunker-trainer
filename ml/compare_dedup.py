"""
compare_dedup.py
================
Compare deduplication for a Maya version pair across chunking modes:

  1. Raw FastCDC (no preprocess)
  2. DCC anchors only (canonicalize + semantic anchors)
  3. DCC + ruleset.json regex cuts (production path)

Usage:
    python compare_dedup.py path/to/v001.ma path/to/v012.ma
    python compare_dedup.py v001.ma v012.ma --ruleset ruleset/ruleset.json
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dcc_chunker.chunking import chunk_dcc_file, chunk_file
from dcc_chunker.ruleset import load_ruleset_patterns


def get_dedup_stats(c1: list, c2: list) -> tuple[int, int, float]:
    """Reused chunk count, reused bytes, dedup percentage (of v2 bytes)."""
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


def _print_mode(label: str, c1: list, c2: list) -> float:
    reused_cnt, reused_bytes, pct = get_dedup_stats(c1, c2)
    print(f"{label}")
    print(f"  V1 chunks: {len(c1)} | V2 chunks: {len(c2)}")
    print(
        f"  Reused chunks: {reused_cnt}/{len(c2)} "
        f"({reused_cnt / max(len(c2), 1) * 100:.1f}%)"
    )
    print(f"  Reused bytes: {reused_bytes / 1024 / 1024:.2f} MB")
    print(f"  >> Dedup: {pct:.2f}%")
    return pct


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Compare dedup: raw vs anchors vs anchors+ruleset."
    )
    ap.add_argument("file1", help="Reference version (e.g. v001.ma).")
    ap.add_argument("file2", help="Later version (e.g. v012.ma).")
    ap.add_argument(
        "--ruleset",
        default="ruleset/ruleset.json",
        help="Path to ruleset.json (default: ruleset/ruleset.json).",
    )
    args = ap.parse_args()

    f1 = Path(args.file1)
    f2 = Path(args.file2)
    if not f1.exists() or not f2.exists():
        print(f"Error: missing file(s)\n  {f1}\n  {f2}")
        sys.exit(1)

    patterns = load_ruleset_patterns(args.ruleset)
    print("Analyzing version pair:")
    print(f"  V1: {f1} ({f1.stat().st_size / 1024 / 1024:.2f} MB)")
    print(f"  V2: {f2} ({f2.stat().st_size / 1024 / 1024:.2f} MB)")
    print(f"  Ruleset: {args.ruleset} ({len(patterns)} regex pattern(s))")
    print("-" * 65)

    print("1) Raw FastCDC...")
    raw_pct = _print_mode("Raw", chunk_file(f1), chunk_file(f2))
    print("-" * 65)

    print("2) DCC anchors only (no ruleset)...")
    anchors_pct = _print_mode(
        "Anchors",
        chunk_dcc_file(f1),
        chunk_dcc_file(f2),
    )
    print("-" * 65)

    print("3) DCC anchors + ruleset...")
    rules_pct = _print_mode(
        "Anchors+Ruleset",
        chunk_dcc_file(f1, ruleset=args.ruleset),
        chunk_dcc_file(f2, ruleset=args.ruleset),
    )
    print("-" * 65)

    print("Impact summary:")
    print(f"  Anchors vs raw:          {anchors_pct - raw_pct:+.2f} pp")
    print(f"  Ruleset vs anchors-only: {rules_pct - anchors_pct:+.2f} pp")
    print(f"  Ruleset vs raw:          {rules_pct - raw_pct:+.2f} pp")
    if not patterns:
        print("  (ruleset empty — merge passed rules first, then re-run)")


if __name__ == "__main__":
    main()
