"""Run inside Blender to generate controlled scene pairs from a supplied base.

Usage: blender -b --factory-startup --disable-autoexec --python-exit-code 1
       --python research/create_blender_pairs.py -- BASE.blend OUTPUT_DIR
OUTPUT_DIR must not exist. Scene files are artist data and are not committed.
"""
import json
import math
import sys
from pathlib import Path

import bpy


CASES = (
    ('01_resave', 'Save again without a deliberate edit.'),
    ('02_add_elements', 'Add an animated traffic light and roadside barrier.'),
    ('03_move_element', 'Move and rotate an existing tree trunk.'),
    ('04_remove_elements', 'Remove ten existing tree trunk objects.'),
    ('05_small_keyframe', 'Change the existing car X location key at frame 1 by 0.05.'),
    ('06_dense_animation', 'Insert animation keys throughout frames 1 to 240.'),
    ('07_material_change', 'Change the car paint material color.'),
    ('08_combined_edits', 'Add and remove objects, animate the car, and change paint.'),
)


def car():
    return bpy.data.objects['CAR RIG | animate forward motion']


def trunks():
    return sorted((o for o in bpy.data.objects if o.name.startswith('Tree trunk')), key=lambda o: o.name)


def add_elements():
    bpy.ops.mesh.primitive_cube_add(size=1, location=(3, 10, 1.5))
    light = bpy.context.object
    light.name = 'Experiment traffic light'
    light.scale = (0.3, 0.3, 3)
    for frame, x in ((1, 3), (120, 3.2), (240, 3)):
        light.location.x = x
        light.keyframe_insert(data_path='location', index=0, frame=frame)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(4.5, 10, 0.5))
    bpy.context.object.name = 'Experiment roadside barrier'
    bpy.context.object.scale = (0.3, 8, 1)


def small_key():
    bpy.context.scene.frame_set(1)
    obj = car()
    obj.location.x += 0.05
    obj.keyframe_insert(data_path='location', index=0, frame=1)


def dense_animation():
    obj = car()
    for frame in range(1, 241, 4):
        obj.location = (math.sin(frame * 0.09) * 1.2, -85 + frame * 0.7, math.sin(frame * 0.15) * 0.15)
        obj.rotation_euler.z = math.sin(frame * 0.06) * 0.18
        obj.keyframe_insert(data_path='location', frame=frame)
        obj.keyframe_insert(data_path='rotation_euler', index=2, frame=frame)


def paint():
    material = bpy.data.materials['Car paint | deep red']
    material.diffuse_color = (0.02, 0.12, 0.65, 1)
    material.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value = (0.02, 0.12, 0.65, 1)


def edit(case):
    if case == '01_resave':
        return
    if case == '02_add_elements':
        add_elements()
    elif case == '03_move_element':
        obj = trunks()[0]
        obj.location.x += 1.75
        obj.rotation_euler.z += 0.4
    elif case == '04_remove_elements':
        for obj in trunks()[:10]:
            bpy.data.objects.remove(obj, do_unlink=True)
    elif case == '05_small_keyframe':
        small_key()
    elif case == '06_dense_animation':
        dense_animation()
    elif case == '07_material_change':
        paint()
    elif case == '08_combined_edits':
        add_elements()
        for obj in trunks()[:5]:
            bpy.data.objects.remove(obj, do_unlink=True)
        dense_animation()
        paint()


def snapshot():
    scene = bpy.context.scene
    result = {'objects': len(bpy.data.objects), 'tree_trunks': len(trunks()),
              'traffic_light_present': 'Experiment traffic light' in bpy.data.objects,
              'barrier_present': 'Experiment roadside barrier' in bpy.data.objects,
              'material_blue': round(bpy.data.materials['Car paint | deep red'].diffuse_color[2], 4)}
    for frame in (1, 120, 240):
        scene.frame_set(frame)
        result['car_frame_' + str(frame)] = [round(x, 5) for x in car().location]
    tree = trunks()[0] if trunks() else None
    result['first_tree_location'] = [round(x, 5) for x in tree.location] if tree else None
    scene.frame_set(1)
    return result


def validate(case, before, after):
    assert (before == after) if case == '01_resave' else (before != after), case
    if case == '02_add_elements': assert after['objects'] == before['objects'] + 2 and after['traffic_light_present']
    if case == '03_move_element': assert before['first_tree_location'] != after['first_tree_location']
    if case == '04_remove_elements': assert after['tree_trunks'] == before['tree_trunks'] - 10
    if case == '05_small_keyframe': assert abs(after['car_frame_1'][0] - before['car_frame_1'][0] - 0.05) < 0.00001
    if case == '06_dense_animation': assert after['car_frame_120'] != before['car_frame_120']
    if case == '07_material_change': assert before['material_blue'] != after['material_blue']
    if case == '08_combined_edits': assert after['tree_trunks'] == before['tree_trunks'] - 5 and after['traffic_light_present'] and before['material_blue'] != after['material_blue']


def main():
    args = sys.argv[sys.argv.index('--') + 1:]
    source, output = (Path(x).resolve() for x in args)
    output.mkdir(parents=True, exist_ok=False)
    bpy.context.preferences.filepaths.save_version = 0
    records = []
    for case, description in CASES:
        bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False)
        base = output / (case + '_base.blend')
        target = output / (case + '_target.blend')
        before = snapshot()
        bpy.ops.wm.save_as_mainfile(filepath=str(base), compress=True)
        edit(case)
        bpy.context.scene.frame_set(1)
        bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=True)
        bpy.ops.wm.open_mainfile(filepath=str(target), load_ui=False)
        after = snapshot()
        validate(case, before, after)
        records.append({'case': case, 'description': description, 'base': base.name,
                        'target': target.name, 'before': before, 'after': after})
        print('CASE VERIFIED:', case, flush=True)
    (output / 'scene_manifest.json').write_text(json.dumps({'blender_version': bpy.app.version_string,
        'source_file': source.name, 'cases': records}, indent=2) + '\n')


if __name__ == '__main__':
    main()
