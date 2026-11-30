import gzip
import json
import subprocess
import sys
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / 'research' / 'maya_compare_standalone.py'


def test_standalone_compares_versions_and_gzip_without_leaking_content(tmp_path):
    a, b = tmp_path / 'private_a.ma', tmp_path / 'private_b.ma'
    first = b'//Maya ASCII scene\ncreateNode animCurveTL -n "private_asset";\n' + b'x' * 20000
    second = first[:-1] + b'y'
    a.write_bytes(gzip.compress(first, mtime=0))
    b.write_bytes(gzip.compress(second, mtime=0))
    proc = subprocess.run([sys.executable, str(SCRIPT), str(a), str(b)],
                          capture_output=True, text=True, check=True)
    result = json.loads(proc.stdout)
    assert 'private_asset' not in proc.stdout and 'private_a' not in proc.stdout
    assert result['files_in_argument_order'][0]['container'] == 'gzip'
    assert result['files_in_argument_order'][0]['line_counts']['animation_curve_node_lines'] == 1
    assert all(x['target_reconstruction_sha256_matches'] for x in result['adjacent_pairs'][0]['fixed_blocks'])


def test_fixed_blocks_and_repeated_target_chunks_count_unique_payload(tmp_path):
    a, b = tmp_path / 'a.ma', tmp_path / 'b.ma'
    a.write_bytes(b'A' * 16384)
    b.write_bytes(b'A' * 16384 + b'B' * 16384 * 2)
    result = json.loads(subprocess.check_output([sys.executable, str(SCRIPT), str(a), str(b)]))
    item = result['adjacent_pairs'][0]['fixed_blocks'][0]
    assert item['target_reused_from_base_bytes'] == 16384
    assert item['target_new_unique_payload_bytes'] == 16384
    assert item['target_reconstruction_sha256_matches'] is True
