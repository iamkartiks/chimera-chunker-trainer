"""
sanitize.py
===========
Sanitizes raw ground-truth JSONL training files by removing large binary /
base64 plugin payloads. Splitting into train.jsonl and val.jsonl via
stratification by target_node.
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import re
from collections import defaultdict
from pathlib import Path

log = logging.getLogger("sanitize")
logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")

# Catches setAttr commands with long quoted strings
PAYLOAD_RE = re.compile(
    r'(setAttr\s+"[^"]+"\s+-type\s+"[^"]+"\s+)"[^"]{200,}"',
    re.MULTILINE,
)


def sanitize(text: str) -> str:
    """
    Strips out binary blobs or base64 data.
    Also strips any extremely long lines fallback (> 2000 chars) that miss regex.
    """
    text = PAYLOAD_RE.sub(r'\1"<STRIPPED_PAYLOAD>"', text)
    lines = []
    for line in text.splitlines():
        if len(line) > 2000:
            lines.append("<STRIPPED_LONG_LINE>")
        else:
            lines.append(line)
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Sanitize ground-truth payloads and split into train/val sets.")
    ap.add_argument("--input", default="data/ground_truth.jsonl", help="Input ground truth jsonl.")
    ap.add_argument("--train-out", default="data/train.jsonl", help="Train dataset output path.")
    ap.add_argument("--val-out", default="data/val.jsonl", help="Val dataset output path.")
    ap.add_argument("--val-ratio", type=float, default=0.1, help="Validation set ratio.")
    ap.add_argument("--seed", type=int, default=42, help="Random seed.")
    args = ap.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        log.error("Input ground truth file not found: %s", input_path)
        return

    random.seed(args.seed)

    log.info("Reading ground truth dataset from %s...", input_path)
    with open(input_path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]

    log.info("Sanitizing %d rows...", len(rows))
    for r in rows:
        # Message 1 is the user prompt (contains the schema window)
        r["messages"][1]["content"] = sanitize(r["messages"][1]["content"])

    # Group by target_node for stratified splitting
    by_node = defaultdict(list)
    for r in rows:
        try:
            assistant_content = json.loads(r["messages"][2]["content"])
            target_node = assistant_content["target_node"]
        except Exception:
            target_node = "unknown"
        by_node[target_node].append(r)

    train_set = []
    val_set = []

    for node_type, group in by_node.items():
        random.shuffle(group)
        # Allocate at least 1 validation sample if group is reasonably sized
        val_size = max(1, int(len(group) * args.val_ratio)) if len(group) >= 2 else 0
        cut = len(group) - val_size
        train_set.extend(group[:cut])
        val_set.extend(group[cut:])

    # Final shuffle of full splits
    random.shuffle(train_set)
    random.shuffle(val_set)

    log.info(
        "Split summary: %d train rows, %d validation rows (split ratio: %.1f%%)",
        len(train_set),
        len(val_set),
        (len(val_set) / max(len(rows), 1)) * 100,
    )

    # Write output files
    train_out_path = Path(args.train_out)
    train_out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(train_out_path, "w", encoding="utf-8") as f:
        for r in train_set:
            f.write(json.dumps(r) + "\n")

    val_out_path = Path(args.val_out)
    val_out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(val_out_path, "w", encoding="utf-8") as f:
        for r in val_set:
            f.write(json.dumps(r) + "\n")

    log.info("Written sanitized train set to: %s", train_out_path)
    log.info("Written sanitized val set to: %s", val_out_path)


if __name__ == "__main__":
    main()
