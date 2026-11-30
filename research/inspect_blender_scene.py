"""Print scene inventory as JSON when run inside Blender in background mode."""
import json
from collections import Counter
import bpy

data = {'blender_version': bpy.app.version_string,
        'frame_range': [bpy.context.scene.frame_start, bpy.context.scene.frame_end],
        'objects_by_type': dict(Counter(o.type for o in bpy.data.objects)),
        'animated_objects': [{'name': o.name, 'type': o.type} for o in bpy.data.objects
                             if o.animation_data and o.animation_data.action][:20],
        'local_objects': [{'name': o.name, 'type': o.type} for o in bpy.data.objects
                          if o.library is None and o.type in {'MESH', 'GREASEPENCIL', 'GPENCIL'}][:20],
        'materials': [{'name': m.name, 'users': m.users, 'nodes': m.use_nodes} for m in bpy.data.materials
                      if m.library is None][:20],
        'actions': len(bpy.data.actions), 'images': len(bpy.data.images),
        'linked_libraries': len(bpy.data.libraries)}
print('SCENE_INVENTORY ' + json.dumps(data), flush=True)
