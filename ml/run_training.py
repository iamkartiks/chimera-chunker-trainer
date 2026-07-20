"""
run_training.py
===============
Single-command driver for the chunker LLM training pipeline.

Usage — training round only (data prep + fine-tune):
    python run_training.py --pairs-json data/pairs.json

Usage — training + validation round (also propose + sandbox rules):
    python run_training.py --pairs-json data/pairs.json --test

Usage — skip training, only run the test round on an existing adapter:
    python run_training.py --pairs-json data/pairs.json --test --skip-train

Steps run in order:
  1. mine_anomalies.py       → data/anomalies.parquet
  2. derive_ground_truth.py  → data/ground_truth.jsonl
  3. sanitize.py             → data/train.jsonl + data/val.jsonl
  4. train.py                → models/maya_chunker_lora/final/
  [--test only]
  5. serve.py                → model server (background process)
  6. sandbox.py              → ruleset/sandbox_reports/

Each step is run as a subprocess.  If any step exits non-zero the driver
prints a clear failure message and stops immediately (no silent continue).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger("run_training")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)

PYTHON = sys.executable  # use the same Python that launched this script


# ---------------------------------------------------------------------------
# Step runner
# ---------------------------------------------------------------------------

def _run(step_name: str, cmd: list[str], cwd: str | None = None) -> None:
    """
    Run a command and raise SystemExit on failure.
    Streams stdout/stderr live so the user can see progress.
    """
    log.info("=== %s ===", step_name)
    log.info("Running: %s", " ".join(cmd))
    t0 = time.monotonic()
    result = subprocess.run(cmd, cwd=cwd)
    elapsed = time.monotonic() - t0
    if result.returncode != 0:
        log.error(
            "FAILED: %s exited with code %d  (%.1f s)",
            step_name, result.returncode, elapsed,
        )
        sys.exit(result.returncode)
    log.info("OK: %s  (%.1f s)\n", step_name, elapsed)


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _validate_pairs_json(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        log.error("pairs-json not found: %s", path)
        sys.exit(1)
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        log.error("pairs-json is not valid JSON: %s", e)
        sys.exit(1)
    if not isinstance(data, dict) or not data:
        log.error("pairs-json must be a non-empty object { key: [v1, v2], ... }")
        sys.exit(1)
    log.info("pairs-json: %d pair(s) loaded from %s", len(data), path)
    return data


def _check_output(label: str, path: str) -> None:
    if not Path(path).exists():
        log.error("Expected output not found after %s: %s", label, path)
        sys.exit(1)
    log.info("  Output OK: %s", path)


# ---------------------------------------------------------------------------
# Pipeline steps
# ---------------------------------------------------------------------------

def step_mine(pairs_json: str, anomalies_out: str, here: str) -> None:
    _run(
        "Step 1 — mine_anomalies",
        [PYTHON, "mine_anomalies.py", "--pairs-json", pairs_json, "--out", anomalies_out],
        cwd=here,
    )
    _check_output("mine_anomalies", anomalies_out)


def step_derive(anomalies_in: str, gt_out: str, here: str) -> None:
    _run(
        "Step 2 — derive_ground_truth",
        [PYTHON, "derive_ground_truth.py",
         "--anomalies", anomalies_in, "--out", gt_out],
        cwd=here,
    )
    _check_output("derive_ground_truth", gt_out)


def step_sanitize(gt_in: str, train_out: str, val_out: str, here: str) -> None:
    _run(
        "Step 3 — sanitize",
        [PYTHON, "sanitize.py",
         "--input", gt_in,
         "--train-out", train_out,
         "--val-out", val_out],
        cwd=here,
    )
    _check_output("sanitize (train)", train_out)
    _check_output("sanitize (val)",   val_out)


def step_train(train_jsonl: str, val_jsonl: str, model_out: str, here: str) -> None:
    _run(
        "Step 4 — train",
        [PYTHON, "train.py",
         "--train", train_jsonl,
         "--val", val_jsonl,
         "--out-dir", model_out],
        cwd=here,
    )
    adapter = Path(model_out) / "adapter_model.safetensors"
    if not adapter.exists():
        log.error("Training finished but adapter not found: %s", adapter)
        sys.exit(1)
    log.info("  Adapter OK: %s", adapter)


def step_serve(model_dir: str, here: str) -> subprocess.Popen:
    """Launch the model server in the background and wait for it to be ready."""
    log.info("=== Step 5 — serve (background) ===")
    proc = subprocess.Popen(
        [PYTHON, "serve.py", "--model-dir", model_dir, "--daemon"],
        cwd=here,
    )
    # Give the server a few seconds to load
    log.info("Waiting 15 s for model server to start (pid %d)...", proc.pid)
    time.sleep(15)
    if proc.poll() is not None:
        log.error("serve.py exited early with code %d", proc.returncode)
        sys.exit(1)
    log.info("  Server running (pid %d)\n", proc.pid)
    return proc


def step_sandbox(pairs_json: str, reports_out: str, here: str) -> None:
    _run(
        "Step 6 — sandbox",
        [PYTHON, "sandbox.py",
         "--pairs-root", "data/pairs",
         "--proposals", "ruleset/proposals/",
         "--out", reports_out],
        cwd=here,
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(
        description="Run the chunker LLM training pipeline end-to-end.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument(
        "--pairs-json",
        required=True,
        dest="pairs_json",
        help="Path to pairs.json (see ml/pairs.example.json for the required format).",
    )
    ap.add_argument(
        "--data-dir",
        default="data",
        dest="data_dir",
        help="Directory where intermediate artifacts are written (default: data).",
    )
    ap.add_argument(
        "--model-out",
        default="models/maya_chunker_lora/final",
        dest="model_out",
        help="Output directory for the trained LoRA adapter (default: models/maya_chunker_lora/final).",
    )
    ap.add_argument(
        "--test",
        action="store_true",
        help="After training, also run the serve + sandbox validation round.",
    )
    ap.add_argument(
        "--skip-train",
        action="store_true",
        dest="skip_train",
        help=(
            "Skip data-prep + training steps and go straight to --test. "
            "Requires a trained adapter at --model-out already."
        ),
    )
    args = ap.parse_args()

    here = str(Path(__file__).resolve().parent)
    pairs_json = os.path.abspath(args.pairs_json)
    data_dir = os.path.abspath(args.data_dir)

    # Paths for intermediate artifacts
    anomalies_out  = os.path.join(data_dir, "anomalies.parquet")
    gt_out         = os.path.join(data_dir, "ground_truth.jsonl")
    train_out      = os.path.join(data_dir, "train.jsonl")
    val_out        = os.path.join(data_dir, "val.jsonl")
    model_out      = os.path.abspath(args.model_out)
    reports_out    = os.path.abspath("ruleset/sandbox_reports")

    _validate_pairs_json(pairs_json)

    # ------------------------------------------------------------------ #
    # Training round                                                       #
    # ------------------------------------------------------------------ #
    if not args.skip_train:
        log.info("=== TRAINING ROUND ===")
        log.info("Pairs JSON : %s", pairs_json)
        log.info("Data dir   : %s", data_dir)
        log.info("Model out  : %s\n", model_out)

        step_mine(pairs_json, anomalies_out, here)
        step_derive(anomalies_out, gt_out, here)
        step_sanitize(gt_out, train_out, val_out, here)
        step_train(train_out, val_out, model_out, here)

        log.info("Training round complete.")
        log.info("  Adapter: %s", os.path.join(model_out, "adapter_model.safetensors"))
    else:
        log.info("--skip-train set; skipping data-prep and training.")
        adapter = Path(model_out) / "adapter_model.safetensors"
        if not adapter.exists():
            log.error(
                "--skip-train requires an existing adapter at %s", adapter
            )
            sys.exit(1)
        log.info("Found existing adapter: %s", adapter)

    # ------------------------------------------------------------------ #
    # Test / validation round                                              #
    # ------------------------------------------------------------------ #
    if args.test:
        log.info("\n=== TEST ROUND ===")
        serve_proc = step_serve(model_out, here)
        try:
            step_sandbox(pairs_json, reports_out, here)
        finally:
            log.info("Stopping model server (pid %d)...", serve_proc.pid)
            serve_proc.terminate()
            try:
                serve_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                serve_proc.kill()

        log.info("Test round complete.")
        log.info("  Sandbox reports: %s", reports_out)
        log.info(
            "  Review passing proposals under ruleset/proposals/ "
            "and merge into ruleset.json."
        )
    else:
        log.info(
            "\nTo run the test/validation round:\n"
            "  python run_training.py --pairs-json %s --test",
            pairs_json,
        )

    log.info("\nDone.")


if __name__ == "__main__":
    main()
