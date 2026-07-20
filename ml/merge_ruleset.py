"""
merge_ruleset.py
================
Merge sandbox-passed proposals into ruleset/ruleset.json.

Usage:
    python merge_ruleset.py --passed ruleset/sandbox_reports/passed/
    python merge_ruleset.py --passed ruleset/sandbox_reports/passed/ --dry-run
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


def _load_ruleset(path: Path) -> dict:
    if not path.exists():
        return {
            "version": "0.1.0",
            "updated_at": None,
            "rules": [],
        }
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"version": "0.1.0", "updated_at": None, "rules": data}
    data.setdefault("rules", [])
    data.setdefault("version", "0.1.0")
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description="Merge passed sandbox rules into ruleset.json")
    ap.add_argument(
        "--passed",
        default="ruleset/sandbox_reports/passed/",
        help="Directory of passed *_report.json files.",
    )
    ap.add_argument(
        "--ruleset",
        default="ruleset/ruleset.json",
        help="Output ruleset path.",
    )
    ap.add_argument(
        "--approved-by",
        default="local",
        help="Reviewer name stored in provenance.",
    )
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    passed_dir = Path(args.passed)
    reports = sorted(passed_dir.glob("*_report.json"))
    if not reports:
        print(f"No passed reports under {passed_dir}")
        print("Run sandbox until rules land in passed/, then merge.")
        return

    ruleset_path = Path(args.ruleset)
    ruleset = _load_ruleset(ruleset_path)
    existing = {
        r.get("recommended_regex")
        for r in ruleset["rules"]
        if isinstance(r, dict) and r.get("recommended_regex")
    }

    added = 0
    for report_path in reports:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if not report.get("passed"):
            continue
        rule = report.get("rule") or {}
        pattern = rule.get("recommended_regex")
        if not pattern:
            print(f"skip {report_path.name}: no recommended_regex")
            continue
        if pattern in existing:
            print(f"skip {report_path.name}: regex already in ruleset")
            continue

        entry = {
            "id": rule.get("id") or f"{rule.get('target_node', 'rule')}-merged",
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "approved_by": args.approved_by,
            "validation_report_id": report_path.stem,
            "target_node": rule.get("target_node"),
            "recommended_regex": pattern,
            "rationale": rule.get("rationale", ""),
        }
        print(f"+ {entry['id']}: {pattern}")
        if not args.dry_run:
            ruleset["rules"].append(entry)
            existing.add(pattern)
        added += 1

    if args.dry_run:
        print(f"Dry run: would add {added} rule(s)")
        return

    if added == 0:
        print("Nothing new to merge.")
        return

    ruleset["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ruleset_path.parent.mkdir(parents=True, exist_ok=True)
    ruleset_path.write_text(json.dumps(ruleset, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {added} rule(s) → {ruleset_path} (total={len(ruleset['rules'])})")


if __name__ == "__main__":
    main()
