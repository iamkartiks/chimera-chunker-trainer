"""
mine_anomalies.py
=================
For every (v1, v2) .ma pair, identify regions where source text is
byte-identical between versions but the FastCDC chunk hash changed.
Those regions are the training signal: a semantic boundary is missing.

Inputs (pick one):
  --pairs-json  Path to pairs.json (see ml/pairs.example.json for format)
                { "assetName_task": ["/path/v001.ma", "/path/v014.ma"], ... }

  --pairs-root  Path to the directory-tree layout expected by the guide
                data/pairs/<asset>/v001.ma, v002.ma, ...

Defaults to --pairs-root data/pairs if neither flag is given.

Output:
  data/anomalies.parquet   (or path specified by --out)

Each row:
  asset, v1_path, v2_path, schema_window, chunk_size,
  chunk_hash_v1, chunk_hash_v2, byte_start_v1
"""
from __future__ import annotations

import argparse
import difflib
import json
import logging
import os
import sys
from pathlib import Path

# Add the repository root directory to sys.path so we can run from anywhere
HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pyarrow as pa
import pyarrow.parquet as pq

# Import the DCC-aware chunking function from dcc_chunker
from dcc_chunker.chunking import chunk_dcc_file

log = logging.getLogger("mine_anomalies")
logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _line_byte_offset(lines: list[str], idx: int) -> int:
    """Byte offset of the start of line[idx] in UTF-8 encoded text."""
    return sum(len(ln.encode("utf-8")) + 1 for ln in lines[:idx])


def _chunk_at_byte(chunks, byte_pos: int):
    for c in chunks:
        if c.offset <= byte_pos < c.offset + c.size:
            return c
    return None


# ---------------------------------------------------------------------------
# Core miner
# ---------------------------------------------------------------------------

def mine_pair(v1: Path, v2: Path) -> list[dict]:
    """
    Return anomaly records for a single (v1, v2) pair.

    An anomaly is a source-text region that is byte-identical between
    v1 and v2 but whose containing FastCDC chunk has a different hash —
    meaning a missing boundary caused unchanged bytes to be pulled into
    a changing chunk.

    Note on offsets: diffing is done on raw .ma text; chunk_ma() operates
    on canonical bytes.  The offset mapping is coarse (line-level), which
    is acceptable because anomalies are large multi-KB regions.
    """
    try:
        text1 = v1.read_text(encoding="utf-8", errors="replace")
        text2 = v2.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        log.warning("Cannot read pair (%s, %s): %s", v1, v2, e)
        return []

    lines1 = text1.splitlines()
    lines2 = text2.splitlines()

    try:
        chunks1 = chunk_dcc_file(v1)
        chunks2 = chunk_dcc_file(v2)
    except Exception as e:
        log.warning("Chunking failed for (%s, %s): %s", v1, v2, e)
        return []

    sm = difflib.SequenceMatcher(a=lines1, b=lines2, autojunk=False)
    records: list[dict] = []

    for tag, i1, i2, j1, _j2 in sm.get_opcodes():
        if tag != "equal" or i2 <= i1:
            continue

        byte_start1 = _line_byte_offset(lines1, i1)
        byte_start2 = _line_byte_offset(lines2, j1)

        c1 = _chunk_at_byte(chunks1, byte_start1)
        c2 = _chunk_at_byte(chunks2, byte_start2)

        if c1 is None or c2 is None:
            continue
        if c1.content_hash == c2.content_hash:
            continue  # chunk was stable; nothing to learn

        schema_window = "\n".join(lines1[max(0, i1 - 50): i1 + 5])

        records.append(
            {
                "asset": v1.parent.name if v1.parent.name != "" else v1.stem,
                "v1_path": str(v1),
                "v2_path": str(v2),
                "schema_window": schema_window,
                "chunk_size": c1.size,
                "chunk_hash_v1": c1.content_hash,
                "chunk_hash_v2": c2.content_hash,
                "byte_start_v1": byte_start1,
            }
        )

    return records


# ---------------------------------------------------------------------------
# Pair discovery
# ---------------------------------------------------------------------------

def _pairs_from_json(json_path: str) -> list[tuple[Path, Path]]:
    """Load pairs from user-provided pairs.json (see ml/pairs.example.json)."""
    with open(json_path, encoding="utf-8") as f:
        data: dict[str, list[str]] = json.load(f)
    pairs: list[tuple[Path, Path]] = []
    for key, paths in data.items():
        if not isinstance(paths, list) or len(paths) < 2:
            log.warning("Skipping malformed entry '%s': expected [v1, v2]", key)
            continue
        v1, v2 = Path(paths[0]), Path(paths[1])
        if not v1.exists():
            log.warning("v1 not found, skipping '%s': %s", key, v1)
            continue
        if not v2.exists():
            log.warning("v2 not found, skipping '%s': %s", key, v2)
            continue
        pairs.append((v1, v2))
    log.info("Loaded %d pair(s) from %s", len(pairs), json_path)
    return pairs


def _pairs_from_root(root: str) -> list[tuple[Path, Path]]:
    """Walk data/pairs/<asset>/v*.ma and yield adjacent (vN, vN+1) pairs."""
    pairs: list[tuple[Path, Path]] = []
    root_path = Path(root)
    if not root_path.is_dir():
        log.error("Pairs root directory not found: %s", root)
        return pairs
    for asset_dir in sorted(root_path.iterdir()):
        if not asset_dir.is_dir():
            continue
        versions = sorted(asset_dir.glob("v*.ma"))
        for v1, v2 in zip(versions, versions[1:]):
            pairs.append((v1, v2))
    log.info("Found %d pair(s) under %s", len(pairs), root)
    return pairs


# ---------------------------------------------------------------------------
# Checkpoint helpers
# ---------------------------------------------------------------------------

def _checkpoint_path(out_parquet: str) -> Path:
    """Sibling .jsonl file used as the incremental checkpoint."""
    p = Path(out_parquet)
    return p.parent / (p.stem + "_checkpoint.jsonl")


def _load_checkpoint(ckpt: Path) -> tuple[list[dict], set[str]]:
    """
    Read an existing checkpoint file.
    Returns (all_records_so_far, set_of_done_keys).
    A 'done key' is  str(v1_path) + "||" + str(v2_path).
    """
    records: list[dict] = []
    done: set[str] = set()
    if not ckpt.exists():
        return records, done
    with open(ckpt, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("_pair_done"):
                done.add(row["_pair_done"])
            else:
                records.append(row)
    log.info(
        "Checkpoint: %d record(s) already saved, %d pair(s) already done.",
        len(records), len(done),
    )
    return records, done


def _append_to_checkpoint(ckpt: Path, records: list[dict], pair_key: str) -> None:
    """
    Append this pair's anomaly records + a sentinel marker to the checkpoint.
    Uses line-append so the file is always readable even if the process is killed.
    """
    with open(ckpt, "a", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        # Sentinel: marks the pair as fully processed
        f.write(json.dumps({"_pair_done": pair_key}) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _checkpoint_to_parquet(records: list[dict], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if records:
        table = pa.Table.from_pylist(records)
    else:
        table = pa.table(
            {
                "asset":         pa.array([], type=pa.string()),
                "v1_path":       pa.array([], type=pa.string()),
                "v2_path":       pa.array([], type=pa.string()),
                "schema_window": pa.array([], type=pa.string()),
                "chunk_size":    pa.array([], type=pa.int64()),
                "chunk_hash_v1": pa.array([], type=pa.string()),
                "chunk_hash_v2": pa.array([], type=pa.string()),
                "byte_start_v1": pa.array([], type=pa.int64()),
            }
        )
    pq.write_table(table, str(out_path))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(
        description="Mine CDC anomalies from Maya .ma version pairs.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    source = ap.add_mutually_exclusive_group()
    source.add_argument(
        "--pairs-json",
        dest="pairs_json",
        default=None,
        help="Path to pairs.json (see ml/pairs.example.json). Takes priority over --pairs-root.",
    )
    source.add_argument(
        "--pairs-root",
        dest="pairs_root",
        default="data/pairs",
        help="Directory tree of pairs (default: data/pairs).",
    )
    ap.add_argument(
        "--out",
        default="data/anomalies.parquet",
        help="Output parquet file (default: data/anomalies.parquet).",
    )
    ap.add_argument(
        "--fresh",
        action="store_true",
        help=(
            "Ignore any existing checkpoint and start from scratch. "
            "Without this flag the script resumes from where it left off."
        ),
    )
    args = ap.parse_args()

    if args.pairs_json:
        pairs = _pairs_from_json(args.pairs_json)
    else:
        pairs = _pairs_from_root(args.pairs_root)

    if not pairs:
        log.error("No pairs to process. Exiting.")
        sys.exit(1)

    out_path = Path(args.out)
    ckpt_path = _checkpoint_path(args.out)

    # --- Resume or fresh start ---
    if args.fresh and ckpt_path.exists():
        ckpt_path.unlink()
        log.info("--fresh: removed existing checkpoint %s", ckpt_path)

    all_records, done_keys = _load_checkpoint(ckpt_path)

    pending = [
        (v1, v2) for v1, v2 in pairs
        if f"{v1}||{v2}" not in done_keys
    ]
    skipped = len(pairs) - len(pending)
    if skipped:
        log.info("Resuming: %d pair(s) already done, %d remaining.", skipped, len(pending))

    # --- Mine ---
    total_new = 0
    try:
        for idx, (v1, v2) in enumerate(pending, 1):
            log.info(
                "[%d/%d] Mining %s → %s",
                idx + skipped, len(pairs), v1.name, v2.name,
            )
            records = mine_pair(v1, v2)
            pair_key = f"{v1}||{v2}"
            _append_to_checkpoint(ckpt_path, records, pair_key)
            all_records.extend(records)
            total_new += len(records)
            log.info(
                "  %d anomaly(ies) found  |  total so far: %d  |  checkpoint: %s",
                len(records), len(all_records), ckpt_path.name,
            )
    except KeyboardInterrupt:
        log.warning(
            "\nInterrupted after %d/%d pairs. "
            "Progress saved to %s — re-run without --fresh to resume.",
            skipped + (idx - 1), len(pairs), ckpt_path,
        )
        # Still write whatever we have so the parquet is usable immediately
        _checkpoint_to_parquet(all_records, out_path)
        log.info("Partial parquet written: %s  (%d rows)", out_path, len(all_records))
        sys.exit(0)

    # --- Final parquet ---
    log.info("All pairs done. Total anomalies: %d", len(all_records))
    if not all_records:
        log.warning("No anomalies found — anomalies.parquet will be empty.")

    _checkpoint_to_parquet(all_records, out_path)
    log.info("Written: %s  (%d rows)", out_path, len(all_records))

    # Remove checkpoint only after successful parquet write
    if ckpt_path.exists():
        ckpt_path.unlink()
        log.info("Checkpoint removed (run complete).")


if __name__ == "__main__":
    main()
