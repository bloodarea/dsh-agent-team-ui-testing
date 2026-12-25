"""R6-06: isolated UV island repair by native operators, not data restoration.

C3 fixture construction/fault injection is explicitly separate from C2 repair.
Three pinned corners constrain the target quad; unwrap must recover corner 2.
"""
import sys
sys.dont_write_bytecode = True
import bpy
import bmesh
import json
import math
import time
from pathlib import Path
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from tests.acceptance.v9._internal_tools import native_channel
OUT = ROOT / 'tests/acceptance/evidence/v9/r6/r6-06'
OUT.mkdir(parents=True, exist_ok=True)


def snapshot(mesh):
    return [[float(p.uv.x), float(p.uv.y)] for p in mesh.uv_layers.active.data]


def render(name):
    path = OUT / name
    bpy.context.scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(str(path), check_existing=False)
    rgba = list(image.pixels)
    rgb = [rgba[i+c] for i in range(0, len(rgba), 4) for c in range(3)]
    assert len(rgb) == 320 * 220 * 3
    stats = {'file': name, 'source': 'saved PNG decoded with bpy.data.images.load',
             'width': image.size[0], 'height': image.size[1],
             'meanRgb': sum(rgb)/len(rgb), 'minRgb': min(rgb), 'maxRgb': max(rgb)}
    bpy.data.images.remove(image)
    return stats, rgb


def difference(a, b):
    deltas = [abs(x-y) for x,y in zip(a,b)]
    return {'meanAbsoluteRgbDifference': sum(deltas)/len(deltas),
            'changedPixelRatio': sum(max(deltas[i:i+3]) > 1/255 for i in range(0,len(deltas),3))/(len(deltas)//3)}


def op(records, op_id, kwargs=None, obj=None):
    def live_uv():
        if obj.mode == 'EDIT':
            bm = bmesh.from_edit_mesh(obj.data)
            layer = bm.loops.layers.uv.active
            return [[float(loop[layer].uv.x),float(loop[layer].uv.y)] for face in bm.faces for loop in face.loops]
        return snapshot(obj.data)
    before_uv = live_uv()
    rec = native_channel.call_operator(op_id, kwargs, obj=obj)
    rec['uvBefore'] = before_uv
    rec['uvAfter'] = live_uv()
    rec['uvChanged'] = rec['uvBefore'] != rec['uvAfter']
    records.append(rec)
    assert rec['error'] is None and rec['result'] == ['FINISHED'], rec
    return rec


def bounds(points):
    return [min(p[0] for p in points), min(p[1] for p in points),
            max(p[0] for p in points), max(p[1] for p in points)]


def main():
    started = time.perf_counter()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 320
    scene.render.resolution_y = 220
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.world = bpy.data.worlds.new('UVWorld')
    scene.world.color = (0.04,0.04,0.04)
    mesh = bpy.data.meshes.new('TwoIslands')
    mesh.from_pydata([(-1.8,-1,0),(-.2,-1,0),(-.2,1,0),(-1.8,1,0),
                     (.2,-1,0),(1.8,-1,0),(1.8,1,0),(.2,1,0)], [], [(0,1,2,3),(4,5,6,7)])
    mesh.update()
    obj = bpy.data.objects.new('UVTarget',mesh)
    scene.collection.objects.link(obj)
    uv = mesh.uv_layers.new(name='UVMap')
    # Fixture-only C3: conformal target aspect matches the 1.6 x 2 quad.
    coords = [(.05,.1),(.45,.1),(.45,.6),(.05,.6),
              (.7,.1),(.9,.1),(.9,.35),(.7,.35)]
    for item,pair in zip(uv.data,coords):
        item.uv = pair
    baseline = snapshot(mesh)
    mat = bpy.data.materials.new('Checker')
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    output = nt.nodes.new('ShaderNodeOutputMaterial')
    emission = nt.nodes.new('ShaderNodeEmission')
    checker = nt.nodes.new('ShaderNodeTexChecker')
    checker.inputs['Color1'].default_value = (.03,.03,.03,1)
    checker.inputs['Color2'].default_value = (.95,.75,.08,1)
    checker.inputs['Scale'].default_value = 12
    texcoord = nt.nodes.new('ShaderNodeTexCoord')
    nt.links.new(texcoord.outputs['UV'],checker.inputs['Vector'])
    nt.links.new(checker.outputs['Color'],emission.inputs['Color'])
    nt.links.new(emission.outputs[0],output.inputs['Surface'])
    mesh.materials.append(mat)
    bpy.ops.object.camera_add(location=(0,0,6))
    cam = bpy.context.object
    cam.rotation_euler = (Vector((0,0,0))-cam.location).to_track_quat('-Z','Y').to_euler()
    cam.data.lens = 52
    scene.camera = cam
    before_render, before_pixels = render('before.png')
    # Fixture-only C3 fault injection: only unpinned target corner is displaced.
    uv.data[2].uv = (1.35,1.4)
    faulty = snapshot(mesh)
    faulty_render, faulty_pixels = render('misaligned.png')
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    scene.tool_settings.use_uv_select_sync = True
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(mesh)
    layer = bm.loops.layers.uv.active
    bm.faces.ensure_lookup_table()
    for face in bm.faces:
        face.select_set(face.index == 0)
        for loop in face.loops:
            lu = loop[layer]
            lu.pin_uv = face.index != 0 or loop.vert.index != 2
    bmesh.update_edit_mesh(mesh)
    # Repair starts here: no UV coordinate writes from this boundary onward.
    records = []
    op(records,'uv.select_linked',obj=obj)
    op(records,'uv.unwrap',{'method':'ANGLE_BASED','margin':0.001},obj=obj)
    op(records,'uv.pack_islands',{'rotate':False,'scale':False,'pin':False,'pin_method':'SCALE','margin':0.001},obj=obj)
    bpy.ops.object.mode_set(mode='OBJECT')
    after = snapshot(mesh)
    b0,b1 = bounds(after[:4]),bounds(after[4:])
    non_target_unchanged = after[4:] == baseline[4:]
    in_unit_square = all(0 <= c <= 1 for p in after for c in p)
    no_overlap = b0[2] <= b1[0] or b1[2] <= b0[0] or b0[3] <= b1[1] or b1[3] <= b0[1]
    error = max(math.dist(x,y) for x,y in zip(after[:4],baseline[:4]))
    after_render, after_pixels = render('after.png')
    checks = {'targetMaxError':error,'nonTargetUnchanged':non_target_unchanged,
              'allUvsInUnitSquare':in_unit_square,'islandBoundsNonOverlapping':no_overlap,
              'targetAspectError':abs((b0[2]-b0[0])/(b0[3]-b0[1])-.8),
              'targetAreaRatioToBaseline':(b0[2]-b0[0])*(b0[3]-b0[1])/(.4*.5)}
    report = {'schema':'v9_r6_06_g5_uv.v2','path':'C2','environment':native_channel.env_info(),
              'fixtureWrites':{'path':'C3','scope':'construction and fault injection only; no coordinate restoration after repair boundary',
                               'fault':'target loop 2 moved outside [0,1]; other target corners pinned'},
              'selection':'mesh/UV selection sync on; only target face selected; three corners pinned; reference island unselected',
              'packPolicy':'scale=False, rotate=False; pack translates only the selected target island, so exact baseline target position is not required',
              'operators':records,'before':{'uv':baseline,'render':before_render},
              'misaligned':{'uv':faulty,'render':faulty_render},'after':{'uv':after,'render':after_render},
              'pixelDifferences':{'beforeToMisaligned':difference(before_pixels,faulty_pixels),
                                  'misalignedToAfter':difference(faulty_pixels,after_pixels),
                                  'beforeToAfter':difference(before_pixels,after_pixels)},
              'readback':checks,'elapsedMs':round((time.perf_counter()-started)*1000,3)}
    (OUT/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    assert non_target_unchanged and in_unit_square and no_overlap and checks['targetAspectError'] < 0.01, checks
    assert abs(checks['targetAreaRatioToBaseline']-1) < 0.001
    assert any(r['uvChanged'] for r in records if r['opId'] == 'uv.unwrap')
    assert report['pixelDifferences']['misalignedToAfter']['meanAbsoluteRgbDifference'] > .001
    assert before_render['maxRgb']-before_render['minRgb'] > .1
    print('R6_06_OK',json.dumps(checks),json.dumps(report['pixelDifferences']))

if __name__ == '__main__':
    main()
