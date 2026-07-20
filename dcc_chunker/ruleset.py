"""Load production regex patterns from ruleset.json."""
from __future__ import annotations

import json
from pathlib import Path


def load_ruleset_patterns(path: str | Path | None = None) -> list[str]:
    """
    Return ``recommended_regex`` strings from a ruleset JSON file.

    Accepts either a list of rule objects or ``{"rules": [...], "version": ...}``.
    Missing / empty files yield an empty list (anchors-only chunking).
    """
    if path is None:
        return []
    p = Path(path)
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        rules = data.get("rules", data.get("entries", []))
    elif isinstance(data, list):
        rules = data
    else:
        return []
    out: list[str] = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        pattern = rule.get("recommended_regex") or rule.get("regex")
        if pattern:
            out.append(str(pattern))
    return out
