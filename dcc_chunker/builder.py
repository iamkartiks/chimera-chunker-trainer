from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO, Callable, Iterable, Sequence, Union

from blake3 import blake3

from dcc_chunker.chunking import Chunk, ChunkingConfig, chunk_file, chunk_dcc_file


class ReassemblyError(Exception):
    """Base exception for chunk reassembly failures."""
    pass


class ChunkNotFoundError(ReassemblyError):
    """Raised when a required chunk cannot be found in the chunk provider."""
    def __init__(self, content_hash: str):
        super().__init__(f"Chunk missing from store: {content_hash}")
        self.content_hash = content_hash


class ChunkCorruptedError(ReassemblyError):
    """Raised when a chunk fails BLAKE3 integrity verification."""
    def __init__(self, content_hash: str, expected_hash: str, actual_hash: str):
        super().__init__(
            f"Chunk hash mismatch for {content_hash}: expected {expected_hash}, got {actual_hash}"
        )
        self.content_hash = content_hash
        self.expected_hash = expected_hash
        self.actual_hash = actual_hash


@dataclass(frozen=True)
class ChunkManifest:
    """
    Manifest describing how a file is constructed from ordered chunks.
    """
    filename: str
    total_size: int
    whole_file_hash: str
    chunks: tuple[Chunk, ...]
    algo: str = "fastcdc"

    def to_dict(self) -> dict:
        return {
            "filename": self.filename,
            "total_size": self.total_size,
            "whole_file_hash": self.whole_file_hash,
            "algo": self.algo,
            "chunks": [
                {
                    "offset": c.offset,
                    "size": c.size,
                    "content_hash": c.content_hash,
                }
                for c in self.chunks
            ],
        }

    @classmethod
    def from_dict(cls, data: dict) -> ChunkManifest:
        chunks = tuple(
            Chunk(
                offset=c["offset"],
                size=c["size"],
                content_hash=c["content_hash"],
            )
            for c in data.get("chunks", [])
        )
        return cls(
            filename=data.get("filename", "file.bin"),
            total_size=int(data.get("total_size", 0)),
            whole_file_hash=data.get("whole_file_hash", ""),
            chunks=chunks,
            algo=data.get("algo", "fastcdc"),
        )

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    @classmethod
    def from_json(cls, json_str: str) -> ChunkManifest:
        return cls.from_dict(json.loads(json_str))


def create_manifest(
    source: str | Path | bytes,
    chunks: Sequence[Chunk],
    *,
    filename: str | None = None,
    algo: str = "fastcdc",
) -> ChunkManifest:
    """
    Create a ChunkManifest for the given source file or raw bytes and chunk list.
    """
    if isinstance(source, bytes):
        fname = filename or "file.bin"
        size = len(source)
        whole_hash = blake3(source).hexdigest()
    else:
        p = Path(source)
        fname = filename or p.name
        size = p.stat().st_size
        h = blake3()
        with p.open("rb") as f:
            while chunk := f.read(1024 * 1024):
                h.update(chunk)
        whole_hash = h.hexdigest()

    return ChunkManifest(
        filename=fname,
        total_size=size,
        whole_file_hash=whole_hash,
        chunks=tuple(chunks),
        algo=algo,
    )


def write_chunks(
    source: str | Path | bytes,
    chunks: Sequence[Chunk],
    store: str | Path | dict[str, bytes],
) -> dict[str, int]:
    """
    Extract chunk payloads from source and write them into a chunk store.

    Args:
        source: Source file path or raw bytes.
        chunks: Sequence of Chunk metadata objects.
        store: Directory path or dict to store chunk bytes mapped by content hash.

    Returns:
        Dict mapping chunk content_hash to byte size written.
    """
    written: dict[str, int] = {}

    if isinstance(store, (str, Path)):
        out_dir = Path(store)
        out_dir.mkdir(parents=True, exist_ok=True)
        is_dir = True
    elif isinstance(store, dict):
        is_dir = False
    else:
        raise TypeError("store must be a directory path or a dict")

    def store_chunk(c: Chunk, chunk_bytes: bytes) -> None:
        actual = blake3(chunk_bytes).hexdigest()
        if len(chunk_bytes) != c.size or actual != c.content_hash:
            raise ChunkCorruptedError(c.content_hash, c.content_hash, actual)
        if is_dir:
            chunk_file_path = out_dir / c.content_hash
            if chunk_file_path.exists():
                existing_hash = blake3(chunk_file_path.read_bytes()).hexdigest()
                if existing_hash != c.content_hash:
                    raise ChunkCorruptedError(c.content_hash, c.content_hash, existing_hash)
            else:
                chunk_file_path.write_bytes(chunk_bytes)
        else:
            store[c.content_hash] = chunk_bytes
        written[c.content_hash] = len(chunk_bytes)

    if isinstance(source, bytes):
        for c in chunks:
            chunk_bytes = source[c.offset : c.offset + c.size]
            store_chunk(c, chunk_bytes)
    else:
        p = Path(source)
        with p.open("rb") as f:
            for c in chunks:
                f.seek(c.offset)
                chunk_bytes = f.read(c.size)
                store_chunk(c, chunk_bytes)

    return written


ChunkProvider = Union[
    str, Path, dict[str, Union[bytes, Path]],
    Callable[[str], Union[bytes, Path, BinaryIO]], Sequence[bytes],
]


def _get_chunk_bytes(
    chunk_ref: Chunk | str | bytes,
    provider: ChunkProvider,
    index: int = 0,
) -> tuple[str | None, bytes]:
    """
    Resolve and retrieve raw bytes for a chunk reference using the given provider.
    """
    expected_hash: str | None = None
    if isinstance(chunk_ref, Chunk):
        expected_hash = chunk_ref.content_hash
    elif isinstance(chunk_ref, str):
        expected_hash = chunk_ref
    elif isinstance(chunk_ref, bytes):
        # Direct raw bytes passed
        return None, chunk_ref

    # Provider resolves expected_hash
    if isinstance(provider, (str, Path)):
        pdir = Path(provider)
        cpath = pdir / expected_hash
        if not cpath.exists():
            # Try with .chk extension if plain hash doesn't exist
            cpath = pdir / f"{expected_hash}.chk"
        if not cpath.exists():
            raise ChunkNotFoundError(expected_hash)
        return expected_hash, cpath.read_bytes()

    if isinstance(provider, dict):
        if expected_hash not in provider:
            raise ChunkNotFoundError(expected_hash)
        val = provider[expected_hash]
        if isinstance(val, bytes):
            return expected_hash, val
        elif isinstance(val, (str, Path)):
            return expected_hash, Path(val).read_bytes()

    if callable(provider):
        try:
            res = provider(expected_hash)
        except Exception as e:
            raise ChunkNotFoundError(expected_hash) from e
        if isinstance(res, bytes):
            return expected_hash, res
        elif isinstance(res, (str, Path)):
            return expected_hash, Path(res).read_bytes()
        elif hasattr(res, "read"):
            return expected_hash, res.read()

    if isinstance(provider, (list, tuple)):
        if index < len(provider):
            return expected_hash, provider[index]
        raise ChunkNotFoundError(expected_hash or str(index))

    raise TypeError(f"Unsupported chunk provider type: {type(provider)}")


def reintegrate_chunks(
    chunks_or_manifest: Sequence[Chunk | str] | ChunkManifest | dict,
    chunk_provider: ChunkProvider,
    output_path: str | Path,
    *,
    verify_hashes: bool = True,
    expected_total_size: int | None = None,
    expected_whole_hash: str | None = None,
) -> Path:
    """
    Reassemble a file from ordered chunks provided by chunk_provider.

    Args:
        chunks_or_manifest: Sequence of Chunk objects / content hashes, or a ChunkManifest.
        chunk_provider: Storage location or resolver for chunk bytes.
        output_path: Destination path for the reassembled file.
        verify_hashes: If True, validates BLAKE3 hash of each chunk before writing.
        expected_total_size: Optional expected total byte count.
        expected_whole_hash: Optional expected BLAKE3 hash of the combined file.

    Returns:
        Path object pointing to the output file.

    Raises:
        ChunkNotFoundError: If a chunk is missing.
        ChunkCorruptedError: If chunk BLAKE3 hash verification fails.
        ReassemblyError: If total size or whole-file hash mismatch occurs.
    """
    out_p = Path(output_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    chunks_list: Sequence[Chunk | str | bytes]
    if isinstance(chunks_or_manifest, ChunkManifest):
        chunks_list = chunks_or_manifest.chunks
        _validate_manifest(chunks_or_manifest)
        if expected_total_size is None:
            expected_total_size = chunks_or_manifest.total_size
        if expected_whole_hash is None:
            expected_whole_hash = chunks_or_manifest.whole_file_hash
    elif isinstance(chunks_or_manifest, dict):
        manifest = ChunkManifest.from_dict(chunks_or_manifest)
        _validate_manifest(manifest)
        chunks_list = manifest.chunks
        if expected_total_size is None:
            expected_total_size = manifest.total_size
        if expected_whole_hash is None:
            expected_whole_hash = manifest.whole_file_hash
    else:
        chunks_list = chunks_or_manifest

    # Write to temp file in same directory for atomic replace
    tmp_fd, tmp_path_str = tempfile.mkstemp(dir=out_p.parent, prefix=".tmp_dcc_")
    tmp_path = Path(tmp_path_str)

    total_bytes_written = 0
    file_blake3 = blake3()

    try:
        with os.fdopen(tmp_fd, "wb") as f_out:
            for idx, c_ref in enumerate(chunks_list):
                expected_hash, c_bytes = _get_chunk_bytes(c_ref, chunk_provider, index=idx)

                if verify_hashes and expected_hash:
                    actual_hash = blake3(c_bytes).hexdigest()
                    if actual_hash != expected_hash:
                        raise ChunkCorruptedError(expected_hash, expected_hash, actual_hash)

                f_out.write(c_bytes)
                total_bytes_written += len(c_bytes)
                if expected_whole_hash:
                    file_blake3.update(c_bytes)

        if expected_total_size is not None and total_bytes_written != expected_total_size:
            raise ReassemblyError(
                f"Total size mismatch: expected {expected_total_size} bytes, wrote {total_bytes_written} bytes"
            )

        if expected_whole_hash:
            final_hash = file_blake3.hexdigest()
            if final_hash != expected_whole_hash:
                raise ReassemblyError(
                    f"Whole-file BLAKE3 hash mismatch: expected {expected_whole_hash}, got {final_hash}"
                )

        # Atomic replace
        tmp_path.replace(out_p)
        return out_p
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _validate_manifest(manifest: ChunkManifest) -> None:
    """Reject malformed ordering and size metadata before writing output."""
    offset = 0
    for chunk in manifest.chunks:
        if chunk.offset != offset or chunk.size < 0:
            raise ReassemblyError("Invalid manifest: chunks must be ordered and contiguous")
        if chunk.size == 0 and (manifest.total_size != 0 or len(manifest.chunks) != 1):
            raise ReassemblyError("Invalid manifest: unexpected empty chunk")
        if len(chunk.content_hash) != 64 or any(c not in '0123456789abcdef' for c in chunk.content_hash):
            raise ReassemblyError("Invalid manifest: malformed BLAKE3 chunk hash")
        offset += chunk.size
    if manifest.total_size < 0 or offset != manifest.total_size:
        raise ReassemblyError("Invalid manifest: chunk sizes do not match total size")


def build_file_from_chunks(
    chunks_or_manifest: Sequence[Chunk | str] | ChunkManifest | dict,
    chunk_provider: ChunkProvider,
    output_path: str | Path,
    *,
    verify_hashes: bool = True,
    expected_total_size: int | None = None,
    expected_whole_hash: str | None = None,
) -> Path:
    """
    Alias for reintegrate_chunks.
    """
    return reintegrate_chunks(
        chunks_or_manifest=chunks_or_manifest,
        chunk_provider=chunk_provider,
        output_path=output_path,
        verify_hashes=verify_hashes,
        expected_total_size=expected_total_size,
        expected_whole_hash=expected_whole_hash,
    )


def reintegrate_manifest(
    manifest: ChunkManifest | dict | str | Path,
    chunk_provider: ChunkProvider,
    output_path: str | Path,
    *,
    verify_hashes: bool = True,
) -> Path:
    """
    Reassemble a file directly from a ChunkManifest object, JSON dict, or manifest JSON file path.
    """
    if isinstance(manifest, (str, Path)):
        p = Path(manifest)
        if p.exists() and p.is_file():
            manifest = ChunkManifest.from_json(p.read_text(encoding="utf-8"))
        elif isinstance(manifest, str) and manifest.strip().startswith("{"):
            manifest = ChunkManifest.from_json(manifest)
        else:
            raise ValueError(f"Invalid manifest string or file path: {manifest}")

    return reintegrate_chunks(
        chunks_or_manifest=manifest,
        chunk_provider=chunk_provider,
        output_path=output_path,
        verify_hashes=verify_hashes,
    )
