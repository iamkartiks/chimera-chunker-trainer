"""In Blender: validate recorded public-scene properties after CAS restore."""
import json
import sys
from pathlib import Path
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from create_public_blender_pairs import snap

manifest_path, case_name = sys.argv[sys.argv.index('--') + 1:]
manifest = json.loads(Path(manifest_path).read_text())
record = next(x for x in manifest['cases'] if x['case'] == case_name)
names = record['selected_mesh'], record['animated_object'], record['material']
actual = snap(names, record['tested_frame'])
if actual != record['after']:
    raise RuntimeError('Restored scene does not match recorded properties')
print('RESTORED_SCENE_PROPERTIES_VERIFIED', case_name, json.dumps(actual), flush=True)
