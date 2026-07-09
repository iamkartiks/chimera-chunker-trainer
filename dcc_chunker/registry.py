from __future__ import annotations

from pathlib import Path


def canonicalize_file(path: str | Path, dcc_hint: str | None = None) -> bytes | None:
    """
    Return canonical bytes for the given file, or None if the file type
    has no registered DCC canonicalizer.

    Args:
        path:      Path to the source file on disk
        dcc_hint:  Optional explicit DCC name (e.g. "blender"). When omitted,
                   the extension is used for routing.

    Returns:
        Canonical bytes ready for FastCDC chunking, or None to use raw bytes.
    """
    p = Path(path)
    ext = p.suffix.lower()
    hint = (dcc_hint or "").lower()

    # ── Blender ──────────────────────────────────────────────────────────────
    if ext == ".blend" or hint == "blender":
        from dcc_chunker.blender.canonicalize import canonicalize
        return canonicalize(p.read_bytes())

    # ── Maya (ASCII only for now; .mb is binary — no canonicalizer yet) ────
    if ext == ".ma":
        from dcc_chunker.maya.canonicalize import canonicalize
        return canonicalize(p.read_bytes())

    # ── OpenUSD ───────────────────────────────────────────────────────────────
    if ext in (".usd", ".usda", ".usdc", ".usdz") or hint == "usd":
        from dcc_chunker.usd.canonicalize import canonicalize
        return canonicalize(p.read_bytes())

    return None  # Unknown / unsupported — caller uses raw bytes
