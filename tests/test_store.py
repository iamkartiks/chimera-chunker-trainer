import os
from pathlib import Path
import pytest

from dcc_chunker import (
    ChunkingConfig,
    DeduplicatedStore,
    compare_files,
)
from dcc_chunker.__main__ import main as cli_main


def test_compare_files(tmp_path: Path):
    base_data = os.urandom(256 * 1024)
    file_a = tmp_path / "asset_v001.bin"
    file_b = tmp_path / "asset_v002.bin"

    file_a.write_bytes(base_data)
    # Insert small edit near offset 1000
    file_b.write_bytes(base_data[:1000] + b"EDITED_BYTES" + base_data[1000:])

    cfg = ChunkingConfig(min=4 * 1024, avg=16 * 1024, max=32 * 1024)
    report = compare_files(file_a, file_b, cfg=cfg, dcc_aware=False)

    assert report.total_chunks_a > 1
    assert report.total_chunks_b > 1
    assert report.shared_chunks >= 1
    assert report.dedup_percentage > 50.0

    rdict = report.to_dict()
    assert rdict["file_a"] == "asset_v001.bin"
    assert rdict["file_b"] == "asset_v002.bin"


def test_deduplicated_store_multi_version(tmp_path: Path):
    store_dir = tmp_path / "entity_store"
    store = DeduplicatedStore(store_dir)

    base = b"Hero character base mesh data " * 4000
    v1_data = base
    v2_data = base[:2000] + b"UPDATED_RIG_MODIFIER" + base[2000:]

    v1_file = tmp_path / "hero_v001.ma"
    v2_file = tmp_path / "hero_v002.ma"
    v1_file.write_bytes(v1_data)
    v2_file.write_bytes(v2_data)

    cfg = ChunkingConfig(min=1024, avg=4096, max=8192)

    # Ingest v001
    res1 = store.ingest_file(
        input_path=v1_file,
        entity="hero_rig",
        version_name="v001",
        dcc_aware=False,
        cfg=cfg,
    )
    assert res1.new_chunks == res1.total_chunks
    assert res1.reused_chunks == 0
    assert res1.integrated_file_path.exists()
    assert res1.integrated_file_path.read_bytes() == v1_data

    # Ingest v002 (should reuse most chunks)
    res2 = store.ingest_file(
        input_path=v2_file,
        entity="hero_rig",
        version_name="v002",
        dcc_aware=False,
        cfg=cfg,
    )
    assert res2.reused_chunks > 0
    assert res2.new_chunks < res2.total_chunks
    assert res2.dedup_percentage > 50.0

    # Check store directory layout
    assert (store_dir / "chunks" / "hero_rig").exists()
    assert (store_dir / "manifests" / "hero_rig" / "v001.json").exists()
    assert (store_dir / "manifests" / "hero_rig" / "v002.json").exists()
    assert (store_dir / "integrated_files" / "hero_rig" / "hero_v001.ma").exists()

    # Rebuild v001 and v002 from store
    rebuilt_v1 = store.rebuild_file("hero_rig", "v001", tmp_path / "out_v1.ma")
    rebuilt_v2 = store.rebuild_file("hero_rig", "v002", tmp_path / "out_v2.ma")

    assert rebuilt_v1.read_bytes() == v1_data
    assert rebuilt_v2.read_bytes() == v2_data

    # Verify overall store stats
    stats = store.get_stats("hero_rig")
    assert stats["stored_versions_count"] == 2
    assert stats["space_saved_bytes"] > 0
    assert stats["dedup_percentage"] > 25.0


def test_dcc_store_rebuilds_original_maya_versions(tmp_path: Path):
    base = b'//Maya ASCII 2024 scene\nfileInfo "application" "Maya";\ncreateNode animCurveTL -n "curve";\n'
    newer = base + b'setAttr ".ktv[0]" 1 2;\n'
    a, b = tmp_path / 'v1.ma', tmp_path / 'v2.ma'
    a.write_bytes(base)
    b.write_bytes(newer)
    store = DeduplicatedStore(tmp_path / 'store')
    store.ingest_file(a, 'scene', 'v1', dcc_aware=True)
    store.ingest_file(b, 'scene', 'v2', dcc_aware=True)
    assert store.rebuild_file('scene', 'v1', tmp_path / 'rebuilt1.ma').read_bytes() == base
    assert store.rebuild_file('scene', 'v2', tmp_path / 'rebuilt2.ma').read_bytes() == newer


def test_global_stats_count_duplicate_chunks_in_separate_entity_directories(tmp_path: Path):
    source = tmp_path / 'same.bin'
    source.write_bytes(b'unchanged')
    store = DeduplicatedStore(tmp_path / 'store')
    store.ingest_file(source, 'one', 'v1', dcc_aware=False)
    store.ingest_file(source, 'two', 'v1', dcc_aware=False)
    stats = store.get_stats()
    assert stats['physical_unique_bytes'] == 2 * len(b'unchanged')
    assert stats['space_saved_bytes'] == 0


def test_cli_compare_and_store(tmp_path: Path):
    file_a = tmp_path / "cli_v1.bin"
    file_b = tmp_path / "cli_v2.bin"
    data = b"CLI Store test payload " * 1000
    file_a.write_bytes(data)
    file_b.write_bytes(data + b"_MODIFIED")

    store_dir = tmp_path / "cli_store"

    # Test compare
    code_comp = cli_main(["compare", str(file_a), str(file_b), "--avg", "2048", "--min", "512", "--max", "4096"])
    assert code_comp == 0

    # Test store ingest v1
    code_ingest1 = cli_main([
        "store", "ingest", str(file_a),
        "--store-dir", str(store_dir),
        "--entity", "vehicle_car",
        "--version", "v1",
        "--avg", "2048", "--min", "512", "--max", "4096",
    ])
    assert code_ingest1 == 0

    # Test store ingest v2
    code_ingest2 = cli_main([
        "store", "ingest", str(file_b),
        "--store-dir", str(store_dir),
        "--entity", "vehicle_car",
        "--version", "v2",
        "--avg", "2048", "--min", "512", "--max", "4096",
    ])
    assert code_ingest2 == 0

    # Test store stats
    code_stats = cli_main(["store", "stats", "--store-dir", str(store_dir), "--entity", "vehicle_car"])
    assert code_stats == 0

    # Test store build v2
    rebuilt_out = tmp_path / "rebuilt_cli_v2.bin"
    code_sbuild = cli_main([
        "store", "build",
        "--store-dir", str(store_dir),
        "--entity", "vehicle_car",
        "--version", "v2",
        "--output", str(rebuilt_out),
    ])
    assert code_sbuild == 0
    assert rebuilt_out.read_bytes() == (data + b"_MODIFIED")
