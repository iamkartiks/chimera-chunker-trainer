from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

from blake3 import blake3

@dataclass(frozen=True)
class ChunkingConfig:
    algo: str = "fastcdc"
    avg: int = 1024 * 1024
    min: int = 256 * 1024
    max: int = 4 * 1024 * 1024


@dataclass(frozen=True)
class Chunk:
    offset: int
    size: int
    content_hash: str

    @property
    def sha256(self) -> str:
        """
        Backward-compatible alias.

        Historically this field was named sha256; Chimera now uses BLAKE3
        content identifiers.
        """
        return self.content_hash


# Gear hash table (deterministic). 256 64-bit constants derived from BLAKE3(i).
_GEAR_TABLE = [int.from_bytes(blake3(bytes([i])).digest(length=8), "big") for i in range(256)]


def _mask_for_avg(avg: int) -> int:
    # avg ~ 2^n => mask = (1<<n)-1
    # clamp n to [8..24] ~ [256B..16MiB]
    n = max(8, min(24, int(round(avg).bit_length() - 1)))
    return (1 << n) - 1


def _normalize_masks(avg: int) -> tuple[int, int]:
    """
    FastCDC normalization:
    - Phase 1 (small region): rarer cut (larger mask), reduces tiny-front churn.
    - Phase 2 (large region): baseline cut frequency around avg.
    """
    base_mask = _mask_for_avg(avg)
    # 1 extra bit in phase-1 makes early cuts less likely.
    mask_small = ((base_mask << 1) | 1) & 0xFFFFFFFFFFFFFFFF
    mask_large = base_mask & 0xFFFFFFFFFFFFFFFF
    return mask_small, mask_large


def iter_chunks(
    path: str | Path,
    cfg: ChunkingConfig | None = None,
    *,
    forced_cuts: set[int] | None = None,
) -> Iterator[Chunk]:
    """
    Content-defined chunking (FastCDC-like gear hash).

    - Reads the file sequentially, decides cut points using a rolling gear hash.
    - Returns chunk metadata with BLAKE3 content hash over chunk bytes.
    """
    cfg = cfg or ChunkingConfig()
    p = Path(path)
    size_total = p.stat().st_size
    if size_total == 0:
        yield Chunk(offset=0, size=0, content_hash=blake3(b"").hexdigest())
        return

    # FastCDC-style normalized masks to improve boundary stability under small edits.
    mask_small, mask_large = _normalize_masks(cfg.avg)

    offset = 0
    with p.open("rb") as f:
        while offset < size_total:
            remaining = size_total - offset
            target_max = min(cfg.max, remaining)

            # Read up to max chunk into memory. For large DCC files, this is bounded by cfg.max (default 4MiB).
            buf = f.read(target_max)
            if not buf:
                break

            cut = _find_cut(
                buf,
                cfg.min,
                cfg.max,
                mask_small,
                mask_large,
                forced_cuts={fc - offset for fc in (forced_cuts or set()) if offset < fc <= (offset + len(buf))},
            )
            chunk_bytes = buf[:cut]

            h = blake3(chunk_bytes).hexdigest()
            yield Chunk(offset=offset, size=cut, content_hash=h)

            # Seek back the unread tail (if any)
            tail = len(buf) - cut
            if tail:
                f.seek(-tail, 1)
            offset += cut


def iter_chunks_in_range(
    path: str | Path,
    *,
    start: int,
    length: int,
    cfg: ChunkingConfig | None = None,
    base_offset: int = 0,
    forced_cuts: set[int] | None = None,
) -> Iterator[Chunk]:
    """
    Chunk only a byte-range within a file, preserving absolute offsets.
    """
    cfg = cfg or ChunkingConfig()
    p = Path(path)
    size_total = p.stat().st_size
    if length <= 0 or start >= size_total:
        return
    start = max(0, start)
    end = min(size_total, start + length)
    offset = start
    mask_small, mask_large = _normalize_masks(cfg.avg)
    with p.open("rb") as f:
        f.seek(start)
        while offset < end:
            remaining = end - offset
            target_max = min(cfg.max, remaining)
            buf = f.read(target_max)
            if not buf:
                break
            absolute_window_start = offset + base_offset
            cut = _find_cut(
                buf,
                cfg.min,
                cfg.max,
                mask_small,
                mask_large,
                forced_cuts={
                    fc - absolute_window_start
                    for fc in (forced_cuts or set())
                    if absolute_window_start < fc <= (absolute_window_start + len(buf))
                },
            )
            chunk_bytes = buf[:cut]
            h = blake3(chunk_bytes).hexdigest()
            yield Chunk(offset=offset + base_offset, size=cut, content_hash=h)
            tail = len(buf) - cut
            if tail:
                f.seek(-tail, 1)
            offset += cut


def _find_cut(
    buf: bytes,
    min_size: int,
    max_size: int,
    mask_small: int,
    mask_large: int,
    forced_cuts: set[int] | None = None,
) -> int:
    """
    Pick a cut point in buf. Returns cut length (1..len(buf)).

    This is a simplified FastCDC variant:
    - forced semantic/regex cuts override min_size (they are intentional boundaries)
    - no gear-hash cut before min_size
    - between min and mid: use stricter mask_small
    - between mid and max: use mask_large
    - if no cut found: cut at len(buf)
    """
    n = len(buf)
    if n == 0:
        return 0

    forced = forced_cuts or set()
    # Forced cuts must win even early in the file / on small remaining buffers.
    # Exclude 0 (empty leading chunk). Allow any offset in (0, n].
    candidate_forced = [c for c in forced if 0 < c <= n]
    if candidate_forced:
        forced_cut = min(candidate_forced)
        return forced_cut

    if n <= min_size:
        return n

    mid = min(n, (min_size + max_size) // 2)
    h = 0

    # Phase 1: min..mid with mask_small
    for i in range(min_size, mid):
        h = ((h << 1) + _GEAR_TABLE[buf[i]]) & 0xFFFFFFFFFFFFFFFF
        if (h & mask_small) == 0:
            return i + 1

    # Phase 2: mid..n with mask_large
    for i in range(mid, n):
        h = ((h << 1) + _GEAR_TABLE[buf[i]]) & 0xFFFFFFFFFFFFFFFF
        if (h & mask_large) == 0:
            return i + 1

    # If no anchor found, cut at the best deterministic fallback point.
    return n


def chunk_file(
    path: str | Path,
    cfg: ChunkingConfig | None = None,
    *,
    forced_cuts: set[int] | None = None,
) -> list[Chunk]:
    return list(iter_chunks(path, cfg=cfg, forced_cuts=forced_cuts))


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
