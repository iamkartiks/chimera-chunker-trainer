"""Benchmark generated Blender pairs; report payload sizes and verified restores."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path


def choose_verified_representation(frames, generic):
    """Select among independently reconstructed candidates by payload size."""
    target_bytes = frames['target']['bytes']
    candidates = {
        'store_original': target_bytes,
        'whole_file_zstd_patch': generic['methods']['zstd_cli_default']['target_patch_bytes'],
        'adaptive_frames': frames['adaptive_frame_patches']['target_added_payload_bytes_including_table'],
    }
    selected = min(candidates, key=candidates.get)
    return {'selected': selected, 'candidate_payload_bytes': candidates,
            'target_added_payload_bytes': candidates[selected],
            'base_and_target_payload_bytes': frames['base']['bytes'] + candidates[selected],
            'target_original_bytes': target_bytes,
            'verified_original_sha256': frames['target']['sha256'],
            'excludes': 'manifest, index, filesystem overhead and candidate-selection cost'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', type=Path, required=True, help='new JSON report path')
    args = parser.parse_args()
    root = args.directory.resolve()
    scripts = Path(__file__).resolve().parent
    manifest = json.loads((root / 'scene_manifest.json').read_text())
    cases = []
    for entry in manifest['cases']:
        base, target = root / entry['base'], root / entry['target']
        start = time.perf_counter()
        frames = json.loads(subprocess.check_output([sys.executable, str(scripts / 'blender_frame_compare.py'),
            '--zstd-patches', '--decoded-patches', str(base), str(target)]))
        frame_elapsed = time.perf_counter() - start
        start = time.perf_counter()
        generic = json.loads(subprocess.check_output([sys.executable, str(scripts / 'compare_pair.py'), str(base), str(target)]))
        generic_elapsed = time.perf_counter() - start
        checks = [frames['target_reconstruction_sha256_matches'],
                  frames['same_index_frame_patches']['target_reconstruction_sha256_matches'],
                  frames['decoded_frame_patches_with_corrections']['target_reconstruction_sha256_matches'],
                  frames['adaptive_frame_patches']['target_reconstruction_sha256_matches'],
                  generic['methods']['cdc_default']['target_restore_matches'],
                  generic['methods']['cdc_16k']['target_restore_matches'],
                  generic['methods']['zstd_cli_default']['target_restore_matches']]
        if not all(checks):
            raise RuntimeError('reconstruction failed for ' + entry['case'])
        cases.append({'case': entry['case'], 'description': entry['description'],
                      'frames': frames, 'generic': generic,
                      'benchmark_wall_seconds': {'all_frame_candidates': round(frame_elapsed, 3),
                                                 'generic_comparisons_and_restores': round(generic_elapsed, 3)},
                      'best_verified_pair': choose_verified_representation(frames, generic)})
        print('Benchmarked', entry['case'], file=sys.stderr, flush=True)
    report = {'blender_version': manifest['blender_version'],
              'zstd_version': subprocess.check_output(['zstd', '--version'], text=True).strip(),
              'notes': 'Incremental payload only; excludes base, index, manifests and filesystem overhead.',
              'cases': cases}
    with args.output.open('x') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')


if __name__ == '__main__':
    main()
