"""Generate nine controlled pairs across three independent synthetic scenes.

Run in Blender with -- OUTPUT_DIR. Output directory must not already exist.
"""
import json
import math
import random
import sys
from pathlib import Path

import bpy


CASES = {
    'terrain': [('no_change', 'Unchanged re-save'), ('mesh_edit', 'Move 100 terrain vertices'),
                ('add_objects', 'Add ten animated rocks')],
    'rig': [('single_key', 'Edit one pose-bone keyframe'), ('dense_keys', 'Animate 12 bones throughout the timeline'),
            ('remove_objects', 'Remove 20 mesh objects')],
    'crowd': [('move_objects', 'Reposition 25 animated objects'), ('material_edit', 'Change a material color'),
              ('add_mesh', 'Add a high-resolution animated mesh')],
}


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.context.scene.frame_end = 240


def mesh_grid(name, width, seed):
    rng = random.Random(seed)
    verts = [(x / 8, y / 8, rng.uniform(-0.2, 0.2) + math.sin(x / 12) * 0.5)
             for y in range(width) for x in range(width)]
    faces = [(y*width+x, y*width+x+1, (y+1)*width+x+1, (y+1)*width+x)
             for y in range(width - 1) for x in range(width - 1)]
    mesh = bpy.data.meshes.new(name + '_mesh')
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


def cube(name, loc):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    obj = bpy.context.object
    obj.name = name
    return obj


def animate(obj, stride=30):
    start = obj.location.copy()
    for frame in range(1, 242, stride):
        obj.location = (start.x + math.sin(frame * .07), start.y + frame * .01, start.z)
        obj.keyframe_insert(data_path='location', frame=frame)


def build_terrain():
    terrain = mesh_grid('Landscape', 256, 22)
    terrain.shape_key_add(name='Basis')
    shape = terrain.shape_key_add(name='Wind')
    for i in range(0, len(shape.data), 17):
        shape.data[i].co.z += .2
    for f, value in ((1, 0), (120, 1), (240, 0)):
        shape.value = value
        shape.keyframe_insert(data_path='value', frame=f)
    for i in range(40):
        obj = cube('Terrain prop %03d' % i, (i % 10 * 3, i // 10 * 4, 1))
        animate(obj, 60)


def build_rig():
    mesh_grid('Character geometry', 230, 17)
    bpy.ops.object.armature_add()
    arm = bpy.context.object
    arm.name = 'Character rig'
    bpy.ops.object.mode_set(mode='EDIT')
    bones = arm.data.edit_bones
    bones.remove(bones[0])
    for i in range(24):
        bone = bones.new('Bone_%02d' % i)
        bone.head = (0, 0, i * .2)
        bone.tail = (0, 0, i * .2 + .2)
    bpy.ops.object.mode_set(mode='OBJECT')
    for bone in arm.pose.bones:
        for frame in (1, 60, 120, 180, 240):
            bone.rotation_mode = 'XYZ'
            bone.rotation_euler.x = math.sin(frame * .02) * .3
            bone.keyframe_insert(data_path='rotation_euler', index=0, frame=frame)
    for i in range(60):
        obj = cube('Rig prop %03d' % i, (i % 10, i // 10, 2))
        animate(obj, 60)


def build_crowd():
    mesh_grid('Environment', 200, 51)
    material = bpy.data.materials.new('Crowd material')
    material.diffuse_color = (.1, .2, .3, 1)
    for i in range(200):
        obj = cube('Actor %03d' % i, (i % 20, i // 20, 1))
        obj.data.materials.append(material)
        animate(obj, 30)


def edit(workload, case):
    if case == 'no_change':
        return
    if case == 'mesh_edit':
        vertices = bpy.data.objects['Landscape'].data.vertices
        for i in range(100): vertices[i].co.z += .5
    elif case == 'add_objects':
        for i in range(10): animate(cube('New rock %02d' % i, (i, 0, 2)), 60)
    elif case == 'single_key':
        bone = bpy.data.objects['Character rig'].pose.bones['Bone_00']
        bpy.context.scene.frame_set(120)
        bone.rotation_euler.x += .1
        bone.keyframe_insert(data_path='rotation_euler', index=0, frame=120)
    elif case == 'dense_keys':
        arm = bpy.data.objects['Character rig']
        for bone in list(arm.pose.bones)[:12]:
            for frame in range(1, 241, 4):
                bone.rotation_euler.x = math.sin(frame * .1) * .7
                bone.keyframe_insert(data_path='rotation_euler', index=0, frame=frame)
    elif case == 'remove_objects':
        for i in range(20): bpy.data.objects.remove(bpy.data.objects['Rig prop %03d' % i], do_unlink=True)
    elif case == 'move_objects':
        bpy.context.scene.frame_set(120)
        for i in range(25):
            obj = bpy.data.objects['Actor %03d' % i]
            obj.location.z += 1
            obj.keyframe_insert(data_path='location', index=2, frame=120)
    elif case == 'material_edit':
        bpy.data.materials['Crowd material'].diffuse_color = (.7, .15, .05, 1)
    elif case == 'add_mesh':
        animate(mesh_grid('New animated mesh', 160, 91), 30)


def snapshot(workload):
    scene = bpy.context.scene
    scene.frame_set(120)
    result = {'objects': len(bpy.data.objects), 'meshes': len(bpy.data.meshes)}
    if workload == 'terrain':
        result['sample_vertex_z'] = round(bpy.data.objects['Landscape'].data.vertices[0].co.z, 5)
    if workload == 'rig':
        result['bone_00_frame_120'] = round(bpy.data.objects['Character rig'].pose.bones['Bone_00'].rotation_euler.x, 5)
        scene.frame_set(17)
        result['bone_01_frame_17'] = round(bpy.data.objects['Character rig'].pose.bones['Bone_01'].rotation_euler.x, 5)
    if workload == 'crowd':
        result['actor_000_z'] = round(bpy.data.objects['Actor 000'].location.z, 5)
        result['material'] = [round(x, 4) for x in bpy.data.materials['Crowd material'].diffuse_color]
    scene.frame_set(1)
    return result


def main():
    output = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
    output.mkdir(parents=True, exist_ok=False)
    cases = []
    for workload, builder in (('terrain', build_terrain), ('rig', build_rig), ('crowd', build_crowd)):
        reset()
        builder()
        scene = bpy.context.scene
        scene.frame_set(1)
        seed = output / (workload + '_source.blend')
        bpy.ops.wm.save_as_mainfile(filepath=str(seed), compress=True)
        for case, description in CASES[workload]:
            bpy.ops.wm.open_mainfile(filepath=str(seed), load_ui=False)
            before = snapshot(workload)
            name = workload + '_' + case
            base, target = output / (name + '_base.blend'), output / (name + '_target.blend')
            bpy.ops.wm.save_as_mainfile(filepath=str(base), compress=True)
            edit(workload, case)
            bpy.context.scene.frame_set(1)
            bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=True)
            bpy.ops.wm.open_mainfile(filepath=str(target), load_ui=False)
            after = snapshot(workload)
            assert (before == after) if case == 'no_change' else (before != after), name
            if case == 'single_key': assert abs(after['bone_00_frame_120'] - before['bone_00_frame_120'] - .1) < .0001
            if case == 'remove_objects': assert after['objects'] == before['objects'] - 20
            if case == 'add_objects': assert after['objects'] == before['objects'] + 10
            cases.append({'case': name, 'description': description, 'base': base.name, 'target': target.name,
                          'before': before, 'after': after})
            print('CASE VERIFIED:', name, flush=True)
    (output / 'scene_manifest.json').write_text(json.dumps({'blender_version': bpy.app.version_string,
                                                             'cases': cases}, indent=2) + '\n')


if __name__ == '__main__':
    main()
