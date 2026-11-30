from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from dcc_chunker.builder import (
    ChunkManifest,
    create_manifest,
    reintegrate_manifest,
    write_chunks,
)
from dcc_chunker.chunking import Chunk, ChunkingConfig, chunk_dcc_original_file, chunk_file


@dataclass(frozen=True)
class DeltaReport:
    """
    Comparison statistics between two files.
    """
    file_a: str
    file_b: str
    total_chunks_a: int
    total_chunks_b: int
    shared_chunks: int
    unique_chunks_a: int
    unique_chunks_b: int
    total_bytes_a: int
    total_bytes_b: int
    shared_bytes: int
    new_bytes_b: int
    dedup_percentage: float

    def to_dict(self) -> dict:
        return {
            "file_a": self.file_a,
            "file_b": self.file_b,
            "total_chunks_a": self.total_chunks_a,
            "total_chunks_b": self.total_chunks_b,
            "shared_chunks": self.shared_chunks,
            "unique_chunks_a": self.unique_chunks_a,
            "unique_chunks_b": self.unique_chunks_b,
            "total_bytes_a": self.total_bytes_a,
            "total_bytes_b": self.total_bytes_b,
            "shared_bytes": self.shared_bytes,
            "new_bytes_b": self.new_bytes_b,
            "dedup_percentage": round(self.dedup_percentage, 2),
        }

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)


def compare_files(
    file_a: str | Path,
    file_b: str | Path,
    cfg: ChunkingConfig | None = None,
    *,
    dcc_aware: bool = True,
) -> DeltaReport:
    """
    Compare two files and calculate chunk overlap and deduplication metrics.

    Args:
        file_a: Baseline file path.
        file_b: Target file path (e.g. newer version).
        cfg: Optional chunking configuration.
        dcc_aware: If True, uses DCC-aware boundaries on original bytes when available.

    Returns:
        DeltaReport detailing shared chunks and byte deduplication ratio.
    """
    pa, pb = Path(file_a), Path(file_b)
    chunker = chunk_dcc_original_file if dcc_aware else chunk_file

    ca = chunker(pa, cfg=cfg)
    cb = chunker(pb, cfg=cfg)

    set_a = {c.content_hash: c for c in ca}
    set_b = {c.content_hash: c for c in cb}

    hashes_a = set(set_a.keys())
    hashes_b = set(set_b.keys())

    shared_hashes = hashes_a.intersection(hashes_b)
    unique_a = hashes_a - shared_hashes
    unique_b = hashes_b - shared_hashes

    total_bytes_a = pa.stat().st_size
    total_bytes_b = pb.stat().st_size

    # Calculate shared bytes from target file B
    shared_bytes = sum(c.size for c in cb if c.content_hash in shared_hashes)
    new_bytes = sum(c.size for c in cb if c.content_hash in unique_b)

    dedup_pct = (shared_bytes / total_bytes_b * 100.0) if total_bytes_b > 0 else 0.0

    return DeltaReport(
        file_a=pa.name,
        file_b=pb.name,
        total_chunks_a=len(ca),
        total_chunks_b=len(cb),
        shared_chunks=len(shared_hashes),
        unique_chunks_a=len(unique_a),
        unique_chunks_b=len(unique_b),
        total_bytes_a=total_bytes_a,
        total_bytes_b=total_bytes_b,
        shared_bytes=shared_bytes,
        new_bytes_b=new_bytes,
        dedup_percentage=dedup_pct,
    )


@dataclass(frozen=True)
class IngestResult:
    """
    Result metrics returned after ingesting a file version into DeduplicatedStore.
    """
    entity: str
    version_name: str
    filename: str
    total_chunks: int
    reused_chunks: int
    new_chunks: int
    total_bytes: int
    reused_bytes: int
    new_bytes: int
    dedup_percentage: float
    manifest_path: Path
    integrated_file_path: Path

    def to_dict(self) -> dict:
        return {
            "entity": self.entity,
            "version_name": self.version_name,
            "filename": self.filename,
            "total_chunks": self.total_chunks,
            "reused_chunks": self.reused_chunks,
            "new_chunks": self.new_chunks,
            "total_bytes": self.total_bytes,
            "reused_bytes": self.reused_bytes,
            "new_bytes": self.new_bytes,
            "dedup_percentage": round(self.dedup_percentage, 2),
            "manifest_path": str(self.manifest_path),
            "integrated_file_path": str(self.integrated_file_path),
        }

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)


class DeduplicatedStore:
    """
    Deduplicated entity storage manager.

    Directory Layout:
    root_dir/
      chunks/<entity>/<chunk_hash>
      manifests/<entity>/<version_name>.json
      integrated_files/<entity>/<filename>
    """

    def __init__(self, root_dir: str | Path):
        self.root_dir = Path(root_dir).resolve()
        self.chunks_dir = self.root_dir / "chunks"
        self.manifests_dir = self.root_dir / "manifests"
        self.integrated_dir = self.root_dir / "integrated_files"

        self.chunks_dir.mkdir(parents=True, exist_ok=True)
        self.manifests_dir.mkdir(parents=True, exist_ok=True)
        self.integrated_dir.mkdir(parents=True, exist_ok=True)

    def ingest_file(
        self,
        input_path: str | Path,
        entity: str,
        version_name: str | None = None,
        *,
        dcc_aware: bool = True,
        cfg: ChunkingConfig | None = None,
    ) -> IngestResult:
        """
        Ingest a file version into the entity store:
          1. Chunks the file (DCC-aware or raw).
          2. Saves only missing/unused chunks to chunks/<entity>/.
          3. Creates and saves manifest to manifests/<entity>/<version_name>.json.
          4. Reintegrates chunks into integrated_files/<entity>/<filename>.

        Returns:
            IngestResult detailing reused chunks and byte deduplication ratio.
        """
        inp = Path(input_path).resolve()
        if not inp.exists():
            raise FileNotFoundError(f"Input file not found: {inp}")

        vname = version_name or inp.stem
        entity_chunk_dir = self.chunks_dir / entity
        entity_manifest_dir = self.manifests_dir / entity
        entity_integrated_dir = self.integrated_dir / entity

        entity_chunk_dir.mkdir(parents=True, exist_ok=True)
        entity_manifest_dir.mkdir(parents=True, exist_ok=True)
        entity_integrated_dir.mkdir(parents=True, exist_ok=True)

        chunker = chunk_dcc_original_file if dcc_aware else chunk_file
        chunks = chunker(inp, cfg=cfg)

        total_bytes = inp.stat().st_size
        reused_chunks = 0
        new_chunks = 0
        reused_bytes = 0
        new_bytes = 0

        # Pre-check existing chunks in entity store
        for c in chunks:
            cpath = entity_chunk_dir / c.content_hash
            if cpath.exists():
                reused_chunks += 1
                reused_bytes += c.size
            else:
                new_chunks += 1
                new_bytes += c.size

        # Write only missing chunks
        write_chunks(inp, chunks, entity_chunk_dir)

        # Build and save manifest
        manifest = create_manifest(inp, chunks, filename=inp.name)
        manifest_path = entity_manifest_dir / f"{vname}.json"
        manifest_path.write_text(manifest.to_json(), encoding="utf-8")

        # Reintegrate into integrated_files/<entity>/<filename>
        integrated_path = entity_integrated_dir / inp.name
        reintegrate_manifest(
            manifest=manifest_path,
            chunk_provider=entity_chunk_dir,
            output_path=integrated_path,
        )

        dedup_pct = (reused_bytes / total_bytes * 100.0) if total_bytes > 0 else 0.0

        return IngestResult(
            entity=entity,
            version_name=vname,
            filename=inp.name,
            total_chunks=len(chunks),
            reused_chunks=reused_chunks,
            new_chunks=new_chunks,
            total_bytes=total_bytes,
            reused_bytes=reused_bytes,
            new_bytes=new_bytes,
            dedup_percentage=dedup_pct,
            manifest_path=manifest_path,
            integrated_file_path=integrated_path,
        )

    def rebuild_file(
        self,
        entity: str,
        version_name: str,
        output_path: str | Path | None = None,
    ) -> Path:
        """
        Reassemble an entity file version from its stored chunks and manifest.
        """
        manifest_path = self.manifests_dir / entity / f"{version_name}.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"Manifest not found for entity '{entity}' version '{version_name}'")

        entity_chunk_dir = self.chunks_dir / entity
        manifest = ChunkManifest.from_json(manifest_path.read_text(encoding="utf-8"))

        if output_path is None:
            out_path = self.integrated_dir / entity / manifest.filename
        else:
            out_path = Path(output_path)

        return reintegrate_manifest(
            manifest=manifest,
            chunk_provider=entity_chunk_dir,
            output_path=out_path,
        )

    def get_stats(self, entity: str | None = None) -> dict:
        """
        Summarize storage stats and deduplication savings for an entity or entire store.
        """
        if entity:
            entities = [entity] if (self.manifests_dir / entity).exists() else []
        else:
            entities = [d.name for d in self.manifests_dir.iterdir() if d.is_dir()]

        total_versions = 0
        logical_total_bytes = 0
        unique_chunk_hashes: set[tuple[str, str]] = set()
        physical_unique_bytes = 0

        for ent in entities:
            ent_manifest_dir = self.manifests_dir / ent
            ent_chunk_dir = self.chunks_dir / ent

            for mfile in ent_manifest_dir.glob("*.json"):
                try:
                    m = ChunkManifest.from_json(mfile.read_text(encoding="utf-8"))
                    total_versions += 1
                    logical_total_bytes += m.total_size
                except Exception:
                    continue

            if ent_chunk_dir.exists():
                for cfile in ent_chunk_dir.iterdir():
                    if cfile.is_file():
                        key = (ent, cfile.name)
                        if key not in unique_chunk_hashes:
                            unique_chunk_hashes.add(key)
                            physical_unique_bytes += cfile.stat().st_size

        saved_bytes = max(0, logical_total_bytes - physical_unique_bytes)
        dedup_pct = (saved_bytes / logical_total_bytes * 100.0) if logical_total_bytes > 0 else 0.0

        return {
            "entity": entity or "global",
            "stored_versions_count": total_versions,
            "logical_total_bytes": logical_total_bytes,
            "physical_unique_bytes": physical_unique_bytes,
            "space_saved_bytes": saved_bytes,
            "dedup_percentage": round(dedup_pct, 2),
        }
