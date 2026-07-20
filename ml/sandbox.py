"""
sandbox.py
==========
Runs a 4-stage sandbox validation gauntlet on proposed regex rules.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import re
from pathlib import Path
from typing import Iterable

# Make HTTP requests to query local server
try:
    import urllib.request
    import urllib.error
    has_urllib = True
except ImportError:
    has_urllib = False

# pyrefly: ignore [missing-import]
import pyarrow.parquet as pq

import sys
import tempfile
import difflib

# Add the repository root directory to sys.path so we can run from anywhere
HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dcc_chunker.chunking import chunk_file, ChunkingConfig, Chunk
from dcc_chunker.maya.canonicalize import canonicalize, extract_semantic_anchors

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


def dedup_ratio(v1: Path, v2: Path,
                extra_patterns: list[str] | None = None) -> float:
    """Fraction of v2's bytes whose chunk hash already exists in v1."""
    c1 = chunk_ma_with_regex(Path(v1), extra_patterns or [])
    c2 = chunk_ma_with_regex(Path(v2), extra_patterns or [])
    h1 = {c.content_hash for c in c1}
    reused = sum(c.size for c in c2 if c.content_hash in h1)
    total = sum(c.size for c in c2)
    return reused / max(total, 1)

MAX_CHUNK_BYTES = 10_000_000

log = logging.getLogger("sandbox")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@dataclasses.dataclass
class Report:
    rule_id: str
    passed: bool
    stages: dict[str, tuple[bool, str]]  # stage_name -> (passed, detail)


def _line_byte_offset(lines: list[str], idx: int) -> int:
    return sum(len(l.encode("utf-8")) + 1 for l in lines[:idx])


def _chunk_at_byte(chunks, byte_pos: int):
    for c in chunks:
        if c.offset <= byte_pos < c.offset + c.size:
            return c
    return None


def count_unchanged_regions_with_different_hashes(v1: Path, v2: Path,
                                                   patterns: list[str]) -> int:
    lines1 = v1.read_text(encoding="utf-8", errors="replace").splitlines()
    lines2 = v2.read_text(encoding="utf-8", errors="replace").splitlines()
    sm = difflib.SequenceMatcher(a=lines1, b=lines2, autojunk=False)
    c1 = chunk_ma_with_regex(v1, patterns)
    c2 = chunk_ma_with_regex(v2, patterns)
    drift = 0
    for tag, i1, i2, j1, _j2 in sm.get_opcodes():
        if tag != "equal" or i2 <= i1:
            continue
        ch1 = _chunk_at_byte(c1, _line_byte_offset(lines1, i1))
        ch2 = _chunk_at_byte(c2, _line_byte_offset(lines2, j1))
        if ch1 is not None and ch2 is not None and ch1.content_hash != ch2.content_hash:
            drift += 1
    return drift


def dedup_ratio_archive(pairs_root: Path,
                        extra_patterns: list[str] | None = None) -> dict[str, float]:
    """Mean dedup ratio per asset family across its adjacent version pairs."""
    out: dict[str, float] = {}
    if not pairs_root.is_dir():
        return out
    for asset_dir in sorted(p for p in pairs_root.iterdir() if p.is_dir()):
        versions = sorted(asset_dir.glob("v*.ma"))
        ratios = [dedup_ratio(v1, v2, extra_patterns=extra_patterns)
                  for v1, v2 in zip(versions, versions[1:])]
        if ratios:
            out[asset_dir.name] = sum(ratios) / len(ratios)
    return out


def validate(rule: dict, anomaly: dict, baseline_patterns: list[str],
             pairs_root: Path, holdout_pairs: Iterable[tuple[Path, Path]]) -> Report:
    rule_id = rule.get("id", rule.get("target_node", "unknown"))
    stages: dict[str, tuple[bool, str]] = {}
    pattern = rule.get("recommended_regex")
    if not pattern:
        return Report(rule_id, False, {"syntax": (False, "recommended_regex missing")})
    
    all_patterns = list(baseline_patterns) + [pattern]

    # Stage 1 — syntactic compile
    try:
        re.compile(pattern)
        stages["syntactic"] = (True, "compiled")
    except re.error as e:
        return Report(rule_id, False, {"syntactic": (False, str(e))})

    # Stage 2 — boundary correctness on the anomaly file
    v1_path = Path(anomaly["v1_path"])
    if not v1_path.exists():
        stages["boundary"] = (False, f"v1 file not found: {v1_path}")
        return Report(rule_id, False, stages)

    try:
        canon = canonicalize(v1_path.read_bytes())
        text = canon.decode("utf-8", errors="replace")
        regex_cuts = _regex_forced_cuts(text, [pattern])
        if not regex_cuts:
            stages["boundary"] = (False, "regex matched 0 lines in canonical .ma")
            return Report(rule_id, False, stages)

        chunks = chunk_ma_with_regex(v1_path, all_patterns)
        ok = (
            len(chunks) > 1
            and all(c.size < MAX_CHUNK_BYTES for c in chunks)
        )
        stages["boundary"] = (
            ok,
            f"{len(chunks)} chunks, regex_hits={len(regex_cuts)}",
        )
        if not ok:
            return Report(rule_id, False, stages)
    except Exception as e:
        stages["boundary"] = (False, f"chunking failed: {e}")
        return Report(rule_id, False, stages)

    # Stage 3 — historical regression (no family may drop > 0.5%)
    try:
        baseline = dedup_ratio_archive(pairs_root, extra_patterns=baseline_patterns or None)
        with_rule = dedup_ratio_archive(pairs_root, extra_patterns=all_patterns)
        
        if not baseline:
            # If no archive pairs exist, we pass this step with warning
            stages["regression"] = (True, "no archive pairs found; skipped")
        else:
            deltas = {a: with_rule.get(a, 0.0) - baseline[a] for a in baseline}
            ok = all(d >= -0.005 for d in deltas.values())
            min_delta = min(deltas.values()) if deltas else 0.0
            stages["regression"] = (ok, f"min_delta={min_delta:.4f}")
            if not ok:
                return Report(rule_id, False, stages)
    except Exception as e:
        stages["regression"] = (False, f"regression check failed: {e}")
        return Report(rule_id, False, stages)

    # Stage 4 — hash stability on held-out pairs
    try:
        drift = 0
        for v1, v2 in holdout_pairs:
            drift += count_unchanged_regions_with_different_hashes(v1, v2, all_patterns)
        stages["stability"] = (drift == 0, f"drift={drift}")
        return Report(rule_id, drift == 0, stages)
    except Exception as e:
        stages["stability"] = (False, f"stability check failed: {e}")
        return Report(rule_id, False, stages)


def query_proposals_from_server(schema_window: str, timeout: int = 120) -> list[dict]:
    """Queries local FastAPI serve.py server for proposals."""
    if not has_urllib:
        return []
    url = "http://127.0.0.1:8000/propose"
    data = json.dumps({"schema_window": schema_window, "n": 3}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        # Unsloth first-token latency can exceed a few seconds on 8 GB GPUs.
        with urllib.request.urlopen(req, timeout=timeout) as response:
            res = response.read()
            return json.loads(res.decode("utf-8"))
    except Exception as e:
        log.warning("Could not query model server: %s", e)
        return []


def _is_stale_mock_proposal(path: Path) -> bool:
    try:
        rule = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    node = str(rule.get("target_node", ""))
    rationale = str(rule.get("rationale", ""))
    return node == "mockPluginNode" or "Mock rule generated" in rationale


def _fetch_proposals_from_server(proposals_dir: Path, anomalies_path: Path) -> list[Path]:
    log.info("Querying rules server using anomalies from %s ...", anomalies_path)
    rows = pq.read_table(str(anomalies_path)).to_pylist()
    # Prefer real Maya ASCII windows — skip configs/scripts without createNode.
    maya_rows = [r for r in rows if "createNode" in (r.get("schema_window") or "")]
    if not maya_rows:
        log.error(
            "No anomalies with createNode in schema_window. "
            "Check mine_anomalies / pairs — top rows may be non-.ma diffs."
        )
        return []
    log.info("Using %d/%d anomalies that contain createNode", len(maya_rows), len(rows))

    written: list[Path] = []
    for idx, r in enumerate(maya_rows[:5], 1):
        window = r.get("schema_window") or ""
        log.info("[%d/5] Querying rules server for anomaly in %s...", idx, r["v1_path"])
        rules = query_proposals_from_server(window)
        if not rules:
            log.warning("[%d/5] Server returned no rules", idx)
            continue
        for rule_idx, rule in enumerate(rules):
            node = rule.get("target_node", f"node_{idx}_{rule_idx}")
            if node == "mockPluginNode":
                log.warning("Skipping mockPluginNode proposal — serve.py is still in mock mode")
                continue
            rule["id"] = f"{node}-proposal"
            rule["anomaly"] = {
                "v1_path": r["v1_path"],
                "v2_path": r["v2_path"],
            }
            proposal_file = proposals_dir / f"{node}_{idx}_{rule_idx}.json"
            proposal_file.write_text(json.dumps(rule, indent=2), encoding="utf-8")
            written.append(proposal_file)
            log.info("  Wrote %s", proposal_file.name)
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description="Sandbox validator for chunker regex proposals.")
    ap.add_argument("--pairs-root", default="data/pairs", help="Path to historical version pairs directory.")
    ap.add_argument("--proposals", default="ruleset/proposals/", help="Directory with proposal JSON files.")
    ap.add_argument("--out", default="ruleset/sandbox_reports", help="Output directory for validation reports.")
    ap.add_argument("--anomalies", default="data/anomalies.parquet", help="Path to anomalies file (to query server).")
    ap.add_argument(
        "--refresh",
        action="store_true",
        help="Delete existing proposals and re-query the live serve.py server.",
    )
    args = ap.parse_args()

    proposals_dir = Path(args.proposals)
    proposals_dir.mkdir(parents=True, exist_ok=True)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    anomalies_path = Path(args.anomalies)
    pairs_root = Path(args.pairs_root)

    # 1. Load or (re)generate proposals
    proposals = list(proposals_dir.glob("*.json"))
    stale_mocks = [p for p in proposals if _is_stale_mock_proposal(p)]
    if stale_mocks and not args.refresh:
        log.warning(
            "Found %d stale mock proposal(s). Re-querying server "
            "(pass --refresh to force a clean wipe).",
            len(stale_mocks),
        )
        args.refresh = True

    if args.refresh:
        for p in proposals_dir.glob("*.json"):
            p.unlink()
        for sub in ("passed", "failed"):
            d = out_dir / sub
            if d.is_dir():
                for f in d.glob("*.json"):
                    f.unlink()
        proposals = []
        log.info("Cleared old proposals and reports.")

    if not proposals and anomalies_path.exists():
        try:
            _fetch_proposals_from_server(proposals_dir, anomalies_path)
            proposals = list(proposals_dir.glob("*.json"))
        except Exception as e:
            log.error("Failed to query serve API: %s", e)

    # Drop any remaining mocks so we never re-validate them.
    kept: list[Path] = []
    for p in proposals:
        if _is_stale_mock_proposal(p):
            log.warning("Ignoring stale mock proposal: %s", p.name)
            continue
        kept.append(p)
    proposals = kept

    if not proposals:
        log.warning(
            "No proposals to validate. Is serve.py running on :8000 with backend=unsloth? "
            "Check: curl -s http://127.0.0.1:8000/health"
        )
        return

    # 2. Setup baseline and holdout pairs
    baseline_patterns: list[str] = []  # Load from ruleset.json if exists
    ruleset_file = Path("ruleset/ruleset.json")
    if ruleset_file.exists():
        try:
            ruleset_data = json.loads(ruleset_file.read_text(encoding="utf-8"))
            baseline_patterns = [r["recommended_regex"] for r in ruleset_data if "recommended_regex" in r]
            log.info("Loaded %d baseline regexes from ruleset.json", len(baseline_patterns))
        except Exception as e:
            log.warning("Failed to load baseline ruleset: %s", e)

    # Holdout pairs from pairs root directory (first 3 pairs)
    holdout_pairs = []
    if pairs_root.is_dir():
        for asset_dir in sorted(p for p in pairs_root.iterdir() if p.is_dir()):
            versions = sorted(asset_dir.glob("v*.ma"))
            for v1, v2 in zip(versions, versions[1:]):
                holdout_pairs.append((v1, v2))
                if len(holdout_pairs) >= 3:
                    break
            if len(holdout_pairs) >= 3:
                break

    log.info("Starting validation of %d rules...", len(proposals))
    reports = []
    
    # Create subdirectories in the out folder
    passed_dir = out_dir / "passed"
    passed_dir.mkdir(exist_ok=True)
    failed_dir = out_dir / "failed"
    failed_dir.mkdir(exist_ok=True)

    for pfile in proposals:
        try:
            rule = json.loads(pfile.read_text(encoding="utf-8"))
        except Exception as e:
            log.error("Malformed proposal file %s: %s", pfile.name, e)
            continue

        # Check if anomaly context is embedded, otherwise extract a default
        anomaly = rule.get("anomaly", {})
        if not anomaly.get("v1_path") and anomalies_path.exists():
            try:
                rows = pq.read_table(str(anomalies_path)).to_pylist()
                if rows:
                    anomaly = {
                        "v1_path": rows[0]["v1_path"],
                        "v2_path": rows[0]["v2_path"]
                    }
            except Exception:
                pass

        report = validate(rule, anomaly, baseline_patterns, pairs_root, holdout_pairs)
        reports.append(report)
        
        # Write individual report to file
        report_data = {
            "rule_id": report.rule_id,
            "passed": report.passed,
            "rule": rule,
            "stages": {k: {"passed": v[0], "detail": v[1]} for k, v in report.stages.items()}
        }
        
        target_dir = passed_dir if report.passed else failed_dir
        report_file = target_dir / f"{report.rule_id}_report.json"
        report_file.write_text(json.dumps(report_data, indent=2), encoding="utf-8")
        
        status = "PASSED" if report.passed else "FAILED"
        log.info("Rule %s: %s", report.rule_id, status)
        for stage, (ok, msg) in report.stages.items():
            log.info("  - %s: %s (%s)", stage, "OK" if ok else "FAIL", msg)

    log.info("Validation complete. Reports written to %s", out_dir)


if __name__ == "__main__":
    main()
