"""
build_pairs_json.py
===================
Generalized filesystem scanner to discover version-pairs of asset files.

This script scans a directory containing asset subfolders, extracts version numbers
from file names (e.g. matching '_v001' or 'v002'), sorts them, and pairs the lowest
(first) version with the highest (latest) version for each asset.

It outputs a pairs JSON consumed by anomaly miners and training pipelines.

Usage:
    python build_pairs_json.py --pairs-root data/pairs --out data/pairs.json

Output format:
    {
      "charA_rig": ["/path/to/data/pairs/charA_rig/v001.ma", "/path/to/data/pairs/charA_rig/v004.ma"],
      "fx_smoke":  ["/path/to/data/pairs/fx_smoke/v001.ma", "/path/to/data/pairs/fx_smoke/v002.ma"]
    }
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
from pathlib import Path

log = logging.getLogger("build_pairs_json")
logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")


def _extract_version(filepath: Path) -> int:
    """
    Extract the version number from the file name.
    Matches patterns like '_v002' or 'v123' (case-insensitive).
    If no match is found, falls back to the modification time of the file.
    """
    stem = filepath.stem
    m = re.search(r"[._-]v(\d+)", stem, re.IGNORECASE)
    if m:
        return int(m.group(1))
    # Fallback to file modification time
    try:
        return int(filepath.stat().st_mtime)
    except Exception:
        return 0


def scan_for_pairs(pairs_root: Path, file_extension: str = ".ma") -> dict[str, list[str]]:
    """
    Scan subdirectories of pairs_root for files matching file_extension.
    Returns a dictionary mapping asset names to [first_version_path, latest_version_path].
    """
    pairs: dict[str, list[str]] = {}
    if not pairs_root.is_dir():
        log.error("Pairs root directory not found: %s", pairs_root)
        return pairs

    log.info("Scanning for version pairs in '%s'...", pairs_root)
    
    # Iterate over all subdirectories representing asset families
    for subdir in sorted(pairs_root.iterdir()):
        if not subdir.is_dir():
            continue
        
        # Gather matching files
        files = [f for f in subdir.iterdir() if f.is_file() and f.suffix.lower() == file_extension.lower()]
        if not files:
            continue
        
        # Sort files based on their extracted version number
        files.sort(key=_extract_version)
        
        v_first = files[0]
        v_latest = files[-1]
        
        # Only pair if we have different files (i.e. at least 2 versions exist)
        if len(files) >= 2 and v_first != v_latest:
            asset_name = subdir.name
            pairs[asset_name] = [str(v_first.resolve()), str(v_latest.resolve())]
            log.info(
                "  %-30s : v%03d -> v%03d (%d files found)",
                asset_name,
                _extract_version(v_first),
                _extract_version(v_latest),
                len(files)
            )
        else:
            log.debug("Skipping subdirectory '%s': requires at least 2 distinct version files", subdir.name)

    log.info("Found %d valid version pair(s).", len(pairs))
    return pairs


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Build a version-pairs JSON mapping from asset directories.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument(
        "--pairs-root",
        default="data/pairs",
        help="Path to the directory containing asset subdirectories (default: data/pairs).",
    )
    ap.add_argument(
        "--ext",
        default=".ma",
        help="File extension to scan for (default: .ma).",
    )
    ap.add_argument(
        "--out",
        default="data/pairs.json",
        help="Output path for the pairs JSON (default: data/pairs.json).",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be written to stdout instead of creating the file.",
    )
    args = ap.parse_args()

    pairs_root = Path(args.pairs_root)
    pairs = scan_for_pairs(pairs_root, file_extension=args.ext)

    if not pairs:
        log.warning("No version pairs found. JSON mapping will be empty.")

    output_json = json.dumps(pairs, indent=2)

    if args.dry_run:
        print(output_json)
        log.info("Dry run: file NOT written.")
        return

    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(output_json + "\n", encoding="utf-8")
    log.info("Successfully wrote pairs json mapping to %s", out_path)


if __name__ == "__main__":
    main()
