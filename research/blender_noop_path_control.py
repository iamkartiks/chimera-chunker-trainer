"""Run in Blender: controlled saves at same path vs Save As, from identical bytes."""
import json
import shutil
import sys
from pathlib import Path
import bpy

source, output = (Path(p).resolve() for p in sys.argv[sys.argv.index('--') + 1:])
output.mkdir(parents=True, exist_ok=False)
working = output / 'working.blend'
same = output / 'same_path.blend'
different = output / 'save_as.blend'
bpy.context.preferences.filepaths.save_version = 0
shutil.copyfile(source, working)
bpy.ops.wm.open_mainfile(filepath=str(working), load_ui=False)
bpy.ops.wm.save_as_mainfile(filepath=str(working), compress=True)
shutil.copyfile(working, same)
shutil.copyfile(source, working)
bpy.ops.wm.open_mainfile(filepath=str(working), load_ui=False)
bpy.ops.wm.save_as_mainfile(filepath=str(different), compress=True)
(output / 'control.json').write_text(json.dumps({'base':str(source), 'same_path':same.name,
    'save_as':different.name, 'blender_version':bpy.app.version_string}, indent=2)+'\n')
