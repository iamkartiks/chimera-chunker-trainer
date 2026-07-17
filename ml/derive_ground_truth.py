"""
derive_ground_truth.py
======================
For each anomaly, brute-force plausible boundary rules and identify
the one that maximizes chunk match rates. Output a ground_truth.jsonl
file formatted for LLM instruction fine-tuning.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
from pathlib import Path

# pyrefly: ignore [missing-import]
import pyarrow.parquet as pq

import sys
from pathlib import Path

# Add the repository root directory to sys.path so we can run from anywhere
HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import tempfile
from dcc_chunker.chunking import chunk_file, ChunkingConfig, Chunk
from dcc_chunker.maya.canonicalize import canonicalize, extract_semantic_anchors

# Import from package
DEFAULT_CFG = ChunkingConfig()

def _regex_forced_cuts(canon_text: str, patterns: list[str]) -> set[int]:
    """Byte offsets of lines matching any candidate regex (for forced cuts)."""
    cuts: set[int] = set()
    compiled = []
    for p in patterns:
        try:
            compiled.append(re.compile(p, re.MULTILINE))
        except re.error:
            continue
    if not compiled:
        return cuts
    cursor = 0
    for line in canon_text.split("\n"):
        if any(rx.match(line) for rx in compiled):
            cuts.add(cursor)
        cursor += len(line.encode("utf-8")) + 1
    return cuts


def _chunk_canonical(canon: bytes, forced: set[int], cfg: ChunkingConfig) -> list[Chunk]:
    with tempfile.NamedTemporaryFile(delete=False, suffix=".ma") as tmp:
        tmp.write(canon)
        tmp_path = Path(tmp.name)
    try:
        return chunk_file(tmp_path, cfg=cfg, forced_cuts=forced)
    finally:
        tmp_path.unlink(missing_ok=True)


def chunk_ma_with_regex(path: Path, patterns: list[str],
                        cfg: ChunkingConfig = DEFAULT_CFG) -> list[Chunk]:
    """Like chunk_ma, plus extra forced cuts for candidate regex rules."""
    canon = canonicalize(Path(path).read_bytes())
    text = canon.decode("utf-8", errors="replace")
    forced = set(extract_semantic_anchors(canon)) | _regex_forced_cuts(text, patterns)
    return _chunk_canonical(canon, forced, cfg)

log = logging.getLogger("derive_ground_truth")
logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")

# System prompt is identical for training and inference
SYSTEM_PROMPT = (
    "You are a CAS chunking pipeline engineer. Analyze the stripped Maya ASCII "
    "schema and provide a JSON response containing the regex rule required to "
    "inject a boundary just before the node declaration."
)


def candidate_rules(schema_window: str) -> list[dict]:
    """
    Generate regex rule candidates by identifying node names from createNode lines.
    """
    out = []
    seen = set()
    for line in schema_window.splitlines():
        m = re.match(r'\s*createNode\s+(\w+)\b', line)
        if m and m.group(1) not in seen:
            node_type = m.group(1)
            seen.add(node_type)
            out.append({
                "target_node": node_type,
                "recommended_regex": rf"^\s*createNode\s+{re.escape(node_type)}\b",
                "rationale": f"Forces a boundary before {node_type} nodes to stabilize CDC hashes.",
            })
    return out


def score_candidate(pattern: str, v1_path: str, v2_path: str) -> float:
    """
    Evaluate chunk match rate for v1 and v2 using the candidate regex pattern.
    """
    try:
        c1 = chunk_ma_with_regex(Path(v1_path), [pattern])
        c2 = chunk_ma_with_regex(Path(v2_path), [pattern])
    except Exception as e:
        log.warning("Scoring failed for pattern '%s' on %s/%s: %s", pattern, v1_path, v2_path, e)
        return 0.0

    h1 = {c.content_hash for c in c1}
    h2 = {c.content_hash for c in c2}
    intersection = h1 & h2
    union = h1 | h2
    return len(intersection) / max(len(union), 1)


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Derive ground-truth CDC boundary rules from anomalies.",
    )
    ap.add_argument(
        "--anomalies",
        default="data/anomalies.parquet",
        help="Path to anomalies parquet file.",
    )
    ap.add_argument(
        "--out",
        default="data/ground_truth.jsonl",
        help="Output path for ground truth JSONL.",
    )
    args = ap.parse_args()

    anomalies_path = Path(args.anomalies)
    if not anomalies_path.exists():
        log.error("Anomalies file not found: %s", anomalies_path)
        return

    log.info("Reading anomalies from %s...", anomalies_path)
    rows = pq.read_table(str(anomalies_path)).to_pylist()

    log.info("Processing %d anomalies...", len(rows))
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    derived_count = 0
    with open(out_path, "w", encoding="utf-8") as f:
        for idx, r in enumerate(rows, 1):
            window = r["schema_window"]
            candidates = candidate_rules(window)
            if not candidates:
                log.debug("[%d/%d] No candidates found in window", idx, len(rows))
                continue

            # Evaluate each candidate and pick the best one
            scored_candidates = []
            for c in candidates:
                val = score_candidate(c["recommended_regex"], r["v1_path"], r["v2_path"])
                scored_candidates.append((val, c))

            if not scored_candidates:
                continue

            # Sort descending by score
            scored_candidates.sort(key=lambda x: x[0], reverse=True)
            best_score, best_rule = scored_candidates[0]

            # Write the structured conversation for training
            f.write(json.dumps({
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": window},
                    {"role": "assistant", "content": json.dumps(best_rule, indent=2)},
                ]
            }) + "\n")
            derived_count += 1

            if idx % 50 == 0 or idx == len(rows):
                log.info("[%d/%d] Derived ground-truth for %d anomalies so far", idx, len(rows), derived_count)

    log.info("Done. Wrote %d derived ground-truth records to %s", derived_count, out_path)


if __name__ == "__main__":
    main()
