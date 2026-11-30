"""Make controlled copies of public scenes; run in Blender with -- SRC OUT.

OUT must not exist. Embedded source scripts should be disabled on the command line.
"""
import json
import math
import sys
from pathlib import Path
import bpy

CASES = [('resave', 'Unchanged re-save'), ('add_asset', 'Add animated mesh object'),
         ('remove_asset', 'Remove an existing local mesh object'),
         ('material_color', 'Change an existing local material color'),
         ('small_animation', 'Change one location key on an already animated object'),
         ('large_animation', 'Add location keys across the scene frame range')]


def choices():
    scene = bpy.context.scene
    candidates = sorted((o for o in scene.objects if o.type == 'MESH' and o.library is None
                         and o.override_library is None and not o.children), key=lambda o: o.name)
    animated = sorted((o for o in scene.objects if o.animation_data and o.animation_data.action
                       and o.library is None and o.override_library is None), key=lambda o: o.name)
    materials = sorted((m for m in bpy.data.materials if m.library is None and m.users > 0), key=lambda m: m.name)
    if not candidates or not animated or not materials:
        raise RuntimeError('scene lacks a local mesh, animated object, or used local material')
    return candidates[0].name, animated[0].name, materials[0].name


def snap(names, frame):
    mesh, animated, material = names
    bpy.context.scene.frame_set(frame)
    obj = bpy.data.objects.get(animated)
    result = {'objects': len(bpy.data.objects), 'removed_candidate_exists': bpy.data.objects.get(mesh) is not None,
              'new_asset_exists': bpy.data.objects.get('Chimera added asset') is not None,
              'animated_location': [round(v, 5) for v in obj.location],
              'material_color': [round(v, 5) for v in bpy.data.materials[material].diffuse_color]}
    return result


def edit(case, names, frame):
    mesh, animated, material = names
    scene = bpy.context.scene
    if case == 'add_asset':
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, location=(0, 0, 2))
        obj = bpy.context.object
        obj.name = 'Chimera added asset'
        for f, value in ((scene.frame_start, 0), (frame, 2), (scene.frame_end, 0)):
            obj.location.x = value
            obj.keyframe_insert(data_path='location', index=0, frame=f)
    elif case == 'remove_asset':
        bpy.data.objects.remove(bpy.data.objects[mesh], do_unlink=True)
    elif case == 'material_color':
        mat = bpy.data.materials[material]
        mat.diffuse_color = (0.87, 0.12, 0.31, 1)
        if mat.use_nodes and mat.node_tree:
            node = mat.node_tree.nodes.get('Principled BSDF')
            if node: node.inputs['Base Color'].default_value = (0.87, 0.12, 0.31, 1)
    elif case in ('small_animation', 'large_animation'):
        obj = bpy.data.objects[animated]
        points = [frame] if case == 'small_animation' else list(range(scene.frame_start, scene.frame_end + 1, 10))
        for f in points:
            scene.frame_set(f)
            obj.location.x += 0.2 if case == 'small_animation' else 0.2 + math.sin(f * .1)
            obj.keyframe_insert(data_path='location', index=0, frame=f)


def main():
    args = sys.argv[sys.argv.index('--') + 1:]
    source, output = (Path(x).resolve() for x in args)
    output.mkdir(parents=True, exist_ok=False)
    bpy.context.preferences.filepaths.save_version = 0
    records = []
    for case, description in CASES:
        bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False)
        names = choices()
        frame = (bpy.context.scene.frame_start + bpy.context.scene.frame_end) // 2
        before = snap(names, frame)
        base, target = output / (case + '_base.blend'), output / (case + '_target.blend')
        bpy.ops.wm.save_as_mainfile(filepath=str(base), compress=True)
        edit(case, names, frame)
        bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=True)
        bpy.ops.wm.open_mainfile(filepath=str(target), load_ui=False)
        after = snap(names, frame)
        if case == 'resave': assert before == after
        if case == 'add_asset': assert after['new_asset_exists'] and not before['new_asset_exists']
        if case == 'remove_asset': assert not after['removed_candidate_exists']
        if case == 'material_color': assert before['material_color'] != after['material_color']
        if case in ('small_animation', 'large_animation'): assert before['animated_location'] != after['animated_location']
        records.append({'case': case, 'description': description, 'base': base.name, 'target': target.name,
                        'tested_frame': frame, 'selected_mesh': names[0], 'animated_object': names[1],
                        'material': names[2], 'before': before, 'after': after})
        print('VERIFIED', case, flush=True)
    (output / 'scene_manifest.json').write_text(json.dumps({'blender_version': bpy.app.version_string,
                                                             'source': source.name, 'cases': records}, indent=2) + '\n')


if __name__ == '__main__':
    main()
