import json
import os
from pathlib import Path
import pytest
from blake3 import blake3

from dcc_chunker import (
    ChunkCorruptedError,
    ChunkManifest,
    ChunkNotFoundError,
    ChunkingConfig,
    ReassemblyError,
    build_file_from_chunks,
    chunk_dcc_file,
    chunk_file,
    create_manifest,
    reintegrate_chunks,
    reintegrate_manifest,
    write_chunks,
)
from dcc_chunker.__main__ import main as cli_main


def test_roundtrip_bytes_dict(tmp_path: Path):
    data = os.urandom(128 * 1024)
    cfg = ChunkingConfig(min=4 * 1024, avg=16 * 1024, max=32 * 1024)

    src_file = tmp_path / "input.bin"
    src_file.write_bytes(data)

    chunks = chunk_file(src_file, cfg=cfg)
    assert len(chunks) > 1

    store: dict[str, bytes] = {}
    written = write_chunks(data, chunks, store)
    assert len(written) == len(chunks)

    out_file = tmp_path / "output.bin"
    res_path = reintegrate_chunks(chunks, store, out_file)

    assert res_path.exists()
    assert res_path.read_bytes() == data


def test_manifest_file_directory_store(tmp_path: Path):
    data = b"Hello Chimera Chunker! " * 5000
    src_file = tmp_path / "model.bin"
    src_file.write_bytes(data)

    cfg = ChunkingConfig(min=1024, avg=4096, max=8192)
    chunks = chunk_file(src_file, cfg=cfg)

    manifest = create_manifest(src_file, chunks, filename="model.bin")

    json_str = manifest.to_json()
    manifest_reconstructed = ChunkManifest.from_json(json_str)
    assert manifest_reconstructed.filename == "model.bin"
    assert manifest_reconstructed.total_size == len(data)

    chunks_dir = tmp_path / "chunk_store"
    write_chunks(src_file, chunks, chunks_dir)

    out_file = tmp_path / "rebuilt_model.bin"
    reintegrate_manifest(manifest_reconstructed, chunks_dir, out_file)

    assert out_file.read_bytes() == data
    assert blake3(out_file.read_bytes()).hexdigest() == manifest.whole_file_hash


def test_missing_chunk_raises(tmp_path: Path):
    data = b"Some sample bytes for missing chunk test" * 100
    src_file = tmp_path / "sample.bin"
    src_file.write_bytes(data)

    chunks = chunk_file(src_file, cfg=ChunkingConfig(min=64, avg=128, max=256))
    store: dict[str, bytes] = {}
    write_chunks(data, chunks, store)

    # Remove one chunk from store
    bad_hash = chunks[0].content_hash
    del store[bad_hash]

    out_file = tmp_path / "fail.bin"
    with pytest.raises(ChunkNotFoundError) as exc_info:
        reintegrate_chunks(chunks, store, out_file)
    assert exc_info.value.content_hash == bad_hash


def test_corrupted_chunk_raises(tmp_path: Path):
    data = b"Data to be corrupted" * 200
    src_file = tmp_path / "corrupt.bin"
    src_file.write_bytes(data)

    chunks = chunk_file(src_file, cfg=ChunkingConfig(min=64, avg=128, max=256))
    store: dict[str, bytes] = {}
    write_chunks(data, chunks, store)

    # Corrupt a chunk byte
    target_hash = chunks[0].content_hash
    corrupted_payload = bytearray(store[target_hash])
    corrupted_payload[0] ^= 0xFF
    store[target_hash] = bytes(corrupted_payload)

    out_file = tmp_path / "fail_corrupt.bin"
    with pytest.raises(ChunkCorruptedError) as exc_info:
        reintegrate_chunks(chunks, store, out_file, verify_hashes=True)
    assert exc_info.value.content_hash == target_hash


def test_hash_mismatch_raises(tmp_path: Path):
    data = b"Sample payload"
    src_file = tmp_path / "sample2.bin"
    src_file.write_bytes(data)

    chunks = chunk_file(src_file)
    store: dict[str, bytes] = {}
    write_chunks(data, chunks, store)

    out_file = tmp_path / "fail_hash.bin"
    fake_hash = "0" * 64
    with pytest.raises(ReassemblyError, match="Whole-file BLAKE3 hash mismatch"):
        build_file_from_chunks(
            chunks,
            store,
            out_file,
            expected_whole_hash=fake_hash,
        )


def test_maya_dcc_roundtrip(tmp_path: Path):
    maya_text = (
        "//Maya ASCII 2024 scene\n"
        "fileInfo \"application\" \"Maya\";\n"
        "createNode transform -n \"pSphere1\";\n"
        "createNode mesh -n \"pSphereShape1\" -p \"pSphere1\";\n"
    )
    src_file = tmp_path / "sphere.ma"
    src_file.write_text(maya_text, encoding="utf-8")

    chunks = chunk_dcc_file(src_file)
    chunks_dir = tmp_path / "maya_chunks"
    
    # We slice canonicalized bytes (or original file)
    from dcc_chunker.maya.canonicalize import canonicalize
    canon_bytes = canonicalize(maya_text.encode("utf-8"))
    write_chunks(canon_bytes, chunks, chunks_dir)

    out_file = tmp_path / "rebuilt_sphere.ma"
    reintegrate_chunks(chunks, chunks_dir, out_file)
    assert out_file.read_bytes() == canon_bytes


def test_cli_chunk_and_build(tmp_path: Path):
    input_file = tmp_path / "test_cli.bin"
    input_data = b"CLI integration test data payload " * 100
    input_file.write_bytes(input_data)

    chunks_dir = tmp_path / "cli_chunks"
    manifest_file = tmp_path / "cli_manifest.json"
    rebuilt_file = tmp_path / "rebuilt_cli.bin"

    # Run CLI chunk
    res_code = cli_main([
        "chunk",
        str(input_file),
        "--out-dir", str(chunks_dir),
        "--manifest", str(manifest_file),
        "--avg", "512",
        "--min", "128",
        "--max", "1024",
    ])
    assert res_code == 0
    assert chunks_dir.exists()
    assert manifest_file.exists()

    # Run CLI build
    res_code_build = cli_main([
        "build",
        "--manifest", str(manifest_file),
        "--chunks-dir", str(chunks_dir),
        "--output", str(rebuilt_file),
    ])
    assert res_code_build == 0
    assert rebuilt_file.exists()
    assert rebuilt_file.read_bytes() == input_data


def test_dcc_cas_stores_and_restores_original_maya_bytes(tmp_path: Path):
    data = (b'//Maya ASCII 2024 scene\r\n'
            b'fileInfo "application" "Maya";\r\n'
            b'rename -uid "original-uuid";\r\n'
            b'createNode animCurveTL -n "curve";\r\n'
            b'  setAttr ".ktv[0:1]" 1 1.0 2 2.0;\r\n')
    source = tmp_path / 'source.ma'
    source.write_bytes(data)
    chunks_dir, manifest, rebuilt = tmp_path / 'chunks', tmp_path / 'manifest.json', tmp_path / 'out.ma'
    assert cli_main(['chunk', str(source), '--dcc', '--out-dir', str(chunks_dir), '--manifest', str(manifest)]) == 0
    assert cli_main(['build', '--manifest', str(manifest), '--chunks-dir', str(chunks_dir), '--output', str(rebuilt)]) == 0
    assert rebuilt.read_bytes() == data


def test_bad_manifest_preserves_existing_output(tmp_path: Path):
    data = b'content'
    path = tmp_path / 'source'
    path.write_bytes(data)
    chunks = chunk_file(path)
    manifest = create_manifest(path, chunks).to_dict()
    manifest['chunks'][0]['offset'] = 1
    output = tmp_path / 'output'
    output.write_bytes(b'existing')
    with pytest.raises(ReassemblyError, match='contiguous'):
        reintegrate_manifest(manifest, {chunks[0].content_hash: data}, output)
    assert output.read_bytes() == b'existing'


def test_existing_corrupt_chunk_is_not_silently_reused(tmp_path: Path):
    source = tmp_path / 'input'
    source.write_bytes(b'original')
    chunks = chunk_file(source)
    store = tmp_path / 'chunks'
    store.mkdir()
    (store / chunks[0].content_hash).write_bytes(b'corrupt')
    with pytest.raises(ChunkCorruptedError):
        write_chunks(source, chunks, store)
