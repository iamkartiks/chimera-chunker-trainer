from __future__ import annotations

from pathlib import Path

from dcc_chunker.chunk_core import Chunk, ChunkingConfig, chunk_file


def chunk_dcc_file(
    path: str | Path,
    cfg: ChunkingConfig | None = None,
    *,
    ruleset: str | Path | None = None,
    extra_patterns: list[str] | None = None,
) -> list[Chunk]:
    """
    DCC-aware chunking pipeline:
    1. If a registered canonicalizer exists, preprocess the file bytes.
    2. Extract semantic anchors (forced cuts) if supported by the DCC.
    3. Add production ruleset regex cuts (and any ``extra_patterns``).
    4. Run content-defined chunking (FastCDC) on the preprocessed bytes.
    """
    import re
    import tempfile

    from dcc_chunker.registry import canonicalize_file
    from dcc_chunker.ruleset import load_ruleset_patterns

    canon = canonicalize_file(path)
    if canon is None:
        # Fall back to raw chunking on the original file
        return chunk_file(path, cfg=cfg)

    p = Path(path)
    forced: set[int] = set()
    if p.suffix.lower() == ".ma":
        from dcc_chunker.maya.canonicalize import extract_semantic_anchors

        forced = set(extract_semantic_anchors(canon))
        patterns = list(load_ruleset_patterns(ruleset))
        if extra_patterns:
            patterns.extend(extra_patterns)
        if patterns:
            text = canon.decode("utf-8", errors="replace")
            compiled = []
            for pat in patterns:
                try:
                    compiled.append(re.compile(pat, re.MULTILINE))
                except re.error:
                    continue
            cursor = 0
            for line in text.split("\n"):
                if any(rx.match(line) for rx in compiled):
                    forced.add(cursor)
                cursor += len(line.encode("utf-8")) + 1
    elif p.suffix.lower() == ".blend":
        from dcc_chunker.blender.canonicalize import extract_semantic_anchors as blend_anchors

        try:
            forced = set(blend_anchors(canon))
        except ValueError:
            forced = set()

    with tempfile.NamedTemporaryFile(delete=False, suffix=p.suffix) as tmp:
        tmp.write(canon)
        tmp_path = Path(tmp.name)
    try:
        return chunk_file(tmp_path, cfg=cfg, forced_cuts=forced)
    finally:
        tmp_path.unlink(missing_ok=True)
