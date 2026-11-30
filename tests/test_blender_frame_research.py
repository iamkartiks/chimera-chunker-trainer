import json
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / 'research' / 'blender_frame_compare.py'


@pytest.mark.skipif(shutil.which('zstd') is None, reason='zstd command unavailable')
def test_frame_comparison_reconstructs_original_compressed_stream(tmp_path):
    def make(name, parts):
        compressed = []
        for i, part in enumerate(parts):
            source, out = tmp_path / f'{name}-{i}', tmp_path / f'{name}-{i}.zst'
            source.write_bytes(part)
            subprocess.run(['zstd', '-q', str(source), '-o', str(out)], check=True)
            compressed.append(out.read_bytes())
        entries = b''.join(struct.pack('<II', len(chunk), len(part)) for chunk, part in zip(compressed, parts))
        footer = struct.pack('<IBI', len(parts), 0, 0x8F92EAB1)
        table = struct.pack('<II', 0x184D2A5E, len(entries) + len(footer)) + entries + footer
        file = tmp_path / f'{name}.blend'
        file.write_bytes(b''.join(compressed) + table)
        return file
    base = make('a', [b'unchanged' * 1000, b'original' * 1000])
    target = make('b', [b'unchanged' * 1000, b'changed!' * 1000])
    output = subprocess.check_output([sys.executable, str(SCRIPT), '--zstd-patches',
                                      '--decoded-patches', str(base), str(target)])
    report = json.loads(output)
    assert report['target']['frames'][0]['matches_base_frame'] is True
    assert report['target']['frames'][1]['matches_base_frame'] is False
    assert report['target_reconstruction_sha256_matches'] is True
    assert report['same_index_frame_patches']['target_reconstruction_sha256_matches'] is True
    assert report['decoded_frame_patches_with_corrections']['target_reconstruction_sha256_matches'] is True
    assert report['adaptive_frame_patches']['target_reconstruction_sha256_matches'] is True
    from dcc_chunker import chunk_dcc_original_file, create_manifest, reintegrate_manifest, write_chunks
    chunks = chunk_dcc_original_file(target)
    manifest = create_manifest(target, chunks)
    chunks_dir = tmp_path / 'cas'
    write_chunks(target, chunks, chunks_dir)
    output_path = tmp_path / 'cas-restored.blend'
    reintegrate_manifest(manifest, chunks_dir, output_path)
    assert output_path.read_bytes() == target.read_bytes()
    assert len(chunks) == 3  # two source frames and the original seek table
    decoded_script = SCRIPT.parent / 'blender_whole_decoded_experiment.py'
    decoded = json.loads(subprocess.check_output([sys.executable, str(decoded_script), str(base), str(target)]))
    assert decoded['target_restored_exactly'] is True
    assert decoded['target_sha256'] == report['target']['sha256']


def test_frame_comparison_rejects_invalid_seek_table(tmp_path):
    bad = tmp_path / 'invalid.blend'
    bad.write_bytes(b'not a seekable file' * 3)
    process = subprocess.run([sys.executable, str(SCRIPT), str(bad), str(bad)], capture_output=True)
    assert process.returncode != 0


def test_selection_can_fall_back_to_whole_file_or_uncompressed_original():
    from research.benchmark_blender_pairs import choose_verified_representation

    frames = {'base': {'bytes': 100}, 'target': {'bytes': 80, 'sha256': 'test'},
              'adaptive_frame_patches': {'target_added_payload_bytes_including_table': 75}}
    generic = {'methods': {'zstd_cli_default': {'target_patch_bytes': 40}}}
    result = choose_verified_representation(frames, generic)
    assert result['selected'] == 'whole_file_zstd_patch'
    assert result['base_and_target_payload_bytes'] == 140
    frames['adaptive_frame_patches']['target_added_payload_bytes_including_table'] = 90
    generic['methods']['zstd_cli_default']['target_patch_bytes'] = 100
    assert choose_verified_representation(frames, generic)['selected'] == 'store_original'


@pytest.mark.skipif(shutil.which('zstd') is None, reason='zstd command unavailable')
def test_reversible_header_experiment_restores_original_compressed_bytes(tmp_path):
    def make(name, old_pointer, payload):
        header = b'BLENDER-v302'
        block = struct.pack('<4sIQII', b'DATA', len(payload), old_pointer, 0, 1) + payload
        end = struct.pack('<4sIQII', b'ENDB', 0, 0, 0, 0)
        raw = header + block + end
        plain, compressed = tmp_path / (name + '.raw'), tmp_path / (name + '.zst')
        plain.write_bytes(raw)
        subprocess.run(['zstd', '-q', str(plain), '-o', str(compressed)], check=True)
        content = compressed.read_bytes()
        entry = struct.pack('<II', len(content), len(raw))
        footer = struct.pack('<IBI', 1, 0, 0x8F92EAB1)
        output = tmp_path / (name + '.blend')
        output.write_bytes(content + struct.pack('<II', 0x184D2A5E, len(entry) + len(footer)) + entry + footer)
        return output
    base, target = make('base', 1234, b'payload-old'), make('target', 5678, b'payload-new')
    script = SCRIPT.parent / 'blender_reversible_headers.py'
    result = json.loads(subprocess.check_output([sys.executable, str(script), str(base), str(target)]))
    assert result['normalized_header_fields'] == 1
    assert result['decoded_target_restored_exactly'] is True
    assert result['original_target_restored_exactly'] is True
