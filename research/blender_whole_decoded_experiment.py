"""Experimental decoded whole-stream delta plus exact compressed-frame corrections.

Requires seekable Zstandard inputs and zstd CLI. In-memory prototype; no archive.
"""
import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from blender_frame_compare import parse


def run(*args):
    subprocess.run(['zstd', '-q', *map(str, args)], check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('base', type=Path)
    p.add_argument('target', type=Path)
    args = p.parse_args()
    base, base_frames, base_table = parse(args.base)
    target, target_frames, target_table = parse(args.target)
    base_frame_bytes = {f for f, _ in base_frames}
    with tempfile.TemporaryDirectory(prefix='chimera-decoded-whole-') as tmp:
        root = Path(tmp)
        old, new, patch, restored = [root/x for x in ('old', 'new', 'delta', 'restored')]
        run('-d', args.base, '-o', old)
        run('-d', args.target, '-o', new)
        run('--patch-from=' + str(old), new, '-o', patch)
        run('-d', '--patch-from=' + str(old), patch, '-o', restored)
        decoded = restored.read_bytes()
        if decoded != new.read_bytes():
            raise ValueError('decoded whole-stream reconstruction mismatch')
        added = patch.stat().st_size + (0 if target_table == base_table else len(target_table))
        output = []
        rows = []
        offset = 0
        for i, (frame, length) in enumerate(target_frames):
            part = decoded[offset:offset+length]
            if len(part) != length:
                raise ValueError('decoded stream shorter than seek table')
            offset += length
            if frame in base_frame_bytes:
                output.append(frame)
                rows.append({'index':i, 'encoding':'shared', 'added_bytes':0})
                continue
            raw, recompressed, original, correction, final = [root / (str(i)+'-'+n) for n in ('raw','re','orig','correction','final')]
            raw.write_bytes(part)
            original.write_bytes(frame)
            run('-3', '--no-check', raw, '-o', recompressed)
            run('--patch-from='+str(recompressed), original, '-o', correction)
            if correction.stat().st_size < len(frame):
                run('-d', '--patch-from='+str(recompressed), correction, '-o', final)
                restored_frame = final.read_bytes()
                if restored_frame != frame:
                    raise ValueError('frame correction did not restore original bytes')
                size = correction.stat().st_size
                encoding = 'correction'
            else:
                restored_frame = frame
                size = len(frame)
                encoding = 'raw'
            output.append(restored_frame)
            added += size
            rows.append({'index':i, 'encoding':encoding, 'added_bytes':size})
        if offset != len(decoded):
            raise ValueError('seek table does not cover full decoded stream')
        rebuilt = b''.join(output) + target_table
        print(json.dumps({'base_original_bytes':len(base), 'target_original_bytes':len(target),
            'decoded_target_bytes':len(decoded), 'whole_decoded_patch_bytes':patch.stat().st_size,
            'target_added_payload_bytes':added, 'frame_corrections_or_raw':rows,
            'target_restored_exactly':rebuilt == target,
            'target_sha256':hashlib.sha256(target).hexdigest(),
            'excludes':'base, metadata, index, filesystem overhead, codec and restoration costs'}, indent=2))


if __name__ == '__main__':
    main()
