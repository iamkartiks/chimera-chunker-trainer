"""Tests for ruleset loading."""
from __future__ import annotations

import json
from pathlib import Path

from dcc_chunker.ruleset import load_ruleset_patterns


def test_load_ruleset_list_and_wrapped(tmp_path: Path):
    p = tmp_path / "ruleset.json"
    p.write_text(
        json.dumps(
            {
                "version": "0.1.0",
                "rules": [
                    {"recommended_regex": r"^\s*createNode\s+transform\b"},
                    {"id": "x", "regex": r"^\s*createNode\s+mesh\b"},
                ],
            }
        ),
        encoding="utf-8",
    )
    pats = load_ruleset_patterns(p)
    assert len(pats) == 2
    assert "transform" in pats[0]


def test_missing_ruleset_returns_empty(tmp_path: Path):
    assert load_ruleset_patterns(tmp_path / "missing.json") == []
