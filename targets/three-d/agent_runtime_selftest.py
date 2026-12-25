"""AST-isolated kernel tests. Does not import bpy, start Blender, or claim GUI evidence."""
import ast
import array
import builtins
import hashlib
import importlib
import inspect
import json
import math
from pathlib import Path
from queue import Empty, Queue
from types import SimpleNamespace
import sys
import time
import tempfile
import unittest
import uuid
from unittest.mock import Mock, patch

SOURCE = Path(__file__).with_name('agent_runtime.py')
# unittest loads this file from the repository root; sibling runtime modules live here.
sys.path.insert(0, str(SOURCE.parent))


class Vec(list):
    def dot(self, other):
        return sum(a*b for a, b in zip(self, other))

    def cross(self, other):
        a, b, c = self
        x, y, z = other
        return Vec([b*z-c*y, c*x-a*z, a*y-b*x])


class Matrix:
    translation = [10, 20, 30]

    def __matmul__(self, point):
        x, y, z = point
        return Vec([10-2*y, 20+3*x, 30+4*z])


class Euler:
    def __init__(self, angles, order):
        self.angles = angles

    def to_quaternion(self):
        x, y, z = (angle/2 for angle in self.angles)
        cx, cy, cz, sx, sy, sz = math.cos(x), math.cos(y), math.cos(z), math.sin(x), math.sin(y), math.sin(z)
        return [cx*cy*cz+sx*sy*sz, sx*cy*cz-cx*sy*sz,
                cx*sy*cz+sx*cy*sz, cx*cy*sz-sx*sy*cz]


class Object(dict):
    def __init__(self, name, managed=False):
        super().__init__({'dsh.managed_by': 'dsh-agent', 'dsh.stable_id': 'part_managed'} if managed else {})
        self.name, self.type, self.parent = name, 'MESH', None
        self.location, self.scale = [0, 0, 0], [1, 1, 1]
        self.rotation_mode, self.rotation_quaternion = 'QUATERNION', [1, 0, 0, 0]
        self.matrix_world, self.matrix_basis = Matrix(), [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
        self.bound_box = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
        self.dimensions = [99, 99, 99]  # A bbox implementation using dimensions must fail.
        self.users_collection = [SimpleNamespace(name='Collection')]
        self.modifiers, self.material_slots = [], []
        layers = type('Layers', (list,), {'active': None})()
        self.data = SimpleNamespace(vertices=[], edges=[], polygons=[], loop_triangles=[], uv_layers=layers,
                                    materials=[], calc_loop_triangles=lambda: None)

    def as_pointer(self):
        return id(self)


class Vertices(list):
    """Minimal vertex sequence with Blender's foreach_get('co', buffer) contract."""
    def foreach_get(self, field, buffer):
        for index, vertex in enumerate(self):
            co = vertex.co
            buffer[index * 3] = co[0]
            buffer[index * 3 + 1] = co[1]
            buffer[index * 3 + 2] = co[2]


class Pixels(list):
    """Minimal image pixel buffer with Blender's foreach_get contract."""
    def foreach_get(self, buffer):
        for index, value in enumerate(self):
            buffer[index] = value


def kernel():
    tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
    # Keep definitions/constants, omit Blender and optional dependency import effects.
    body = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Assign))]
    objects = [Object('Cube'), Object('Managed', True)]
    bpy = SimpleNamespace(context=SimpleNamespace(scene=SimpleNamespace(objects=objects),
                                                  view_layer=SimpleNamespace(update=lambda: None)),
                          data=SimpleNamespace(objects=objects))
    namespace = dict(bpy=bpy, math=math, hashlib=hashlib, json=json, Path=Path, Quaternion=list, array=array,
                     Vector=Vec, Euler=Euler, kit=None, check_script=None, SandboxError=None,
                     time=time, sys=sys, uuid=uuid, builtins=builtins, importlib=importlib, inspect=inspect)
    exec(compile(ast.Module(body=body, type_ignores=[]), str(SOURCE), 'exec'), namespace)
    return namespace


def finish(generator):
    while True:
        try:
            next(generator)
        except StopIteration as result:
            return result.value


class QueryTests(unittest.TestCase):
    def test_default_full_scene_and_bbox_world(self):
        ns = kernel()
        result = ns['_query']({})
        self.assertEqual([obj['managedBy'] for obj in result['objects']], ['external', 'dsh-agent'])
        external = result['objects'][0]
        required = {'name', 'stableId', 'managedBy', 'type', 'parentName', 'parentId', 'collection',
                    'location', 'rotationWxyz', 'scale', 'bboxWorld', 'vertices', 'edges', 'faces',
                    'triangles', 'nonManifoldEdges', 'looseParts', 'hasNormalsFlipped', 'modifierStack', 'modifiers',
                    'materialSlots', 'uvLayers', 'activeUvLayer'}
        self.assertTrue(required <= external.keys())
        self.assertEqual(external['bboxWorld'], {'min': [8, 17, 26], 'max': [12, 23, 34],
                                               'center': [10, 20, 30], 'dimensions': [4, 6, 8]})

    def test_modifier_stack_shape_order_and_empty_nonmesh(self):
        ns = kernel()
        obj = ns['bpy'].context.scene.objects[0]
        obj.modifiers = [
            SimpleNamespace(name='Edge bevel', type='BEVEL', show_viewport=True, show_render=False,
                            width=0.25, segments=3, limit_method='ANGLE', unrelated='excluded'),
            SimpleNamespace(name='Geometry nodes', type='NODES', show_viewport=False, show_render=True),
        ]
        result = ns['_query']({'ids': ['Cube']})['objects'][0]
        self.assertEqual(result['modifierStack'], [
            {'name': 'Edge bevel', 'type': 'BEVEL', 'showViewport': True, 'showRender': False,
             'paramsSummary': {'width': 0.25, 'segments': 3, 'limit_method': 'ANGLE'}},
            {'name': 'Geometry nodes', 'type': 'NODES', 'showViewport': False, 'showRender': True,
             'paramsSummary': {}},
        ])
        self.assertEqual(result['modifiers'], result['modifierStack'])
        obj.type, obj.modifiers = 'EMPTY', []
        self.assertEqual(ns['_query']({'ids': ['Cube']})['objects'][0]['modifierStack'], [])
        json.dumps(result, allow_nan=False)

    def test_name_stable_id_filter_and_limit(self):
        ns = kernel()
        self.assertEqual(len(ns['_query']({'includeUnmanaged': False})['objects']), 1)
        self.assertEqual(ns['_query']({'ids': ['Cube']})['objects'][0]['name'], 'Cube')
        self.assertEqual(ns['_query']({'ids': ['part_managed']})['objects'][0]['name'], 'Managed')
        result = ns['_query']({'limit': 1})
        self.assertTrue(result['truncated'])
        self.assertEqual(result['total'], 2)
        with self.assertRaises(ValueError):
            ns['_query']({'limit': True})

    def test_cursor_paginates_beyond_runtime_page_limit(self):
        ns = kernel()
        objects = [Object(f'Object {index:04}') for index in range(1500)]
        ns['bpy'].context.scene.objects = objects
        ns['_object_info'] = lambda obj, evaluated=False: {'name': obj.name}
        first = ns['_query']({'limit': 1000})
        self.assertEqual(len(first['objects']), 1000)
        self.assertEqual(first['objects'][0]['name'], 'Object 0000')
        self.assertEqual(first['objects'][-1]['name'], 'Object 0999')
        self.assertTrue(first['truncated'])
        self.assertEqual(first['nextCursor'], '1000')
        second = ns['_query']({'limit': 1000, 'cursor': first['nextCursor']})
        self.assertEqual(len(second['objects']), 500)
        self.assertEqual(second['objects'][0]['name'], 'Object 1000')
        self.assertEqual(second['objects'][-1]['name'], 'Object 1499')
        self.assertFalse(second['truncated'])
        self.assertIsNone(second['nextCursor'])
        with self.assertRaises(ValueError):
            ns['_query']({'cursor': '100x'})

    def test_evaluated_mesh_cleared_even_after_read_error(self):
        ns = kernel()
        obj = ns['bpy'].context.scene.objects[0]
        clear = Mock()
        evaluated = SimpleNamespace(to_mesh=lambda: obj.data, to_mesh_clear=clear, matrix_world=obj.matrix_world,
                                    bound_box=obj.bound_box, type='MESH')
        obj.evaluated_get = lambda _: evaluated
        ns['bpy'].context.evaluated_depsgraph_get = lambda: None
        result = ns['_object_info'](obj, True)
        self.assertEqual(result['triangles'], 0)
        clear.assert_called_once()


class ViewTests(unittest.TestCase):
    def test_preset_quaternion_directions(self):
        ns = kernel()
        expected = {'front': [0, -1, 0], 'back': [0, 1, 0], 'left': [-1, 0, 0],
                    'right': [1, 0, 0], 'top': [0, 0, 1], 'bottom': [0, 0, -1]}
        for name, direction in expected.items():
            w, x, y, z = ns['_preset_rotation'](name)
            actual = [2*(x*z+w*y), 2*(y*z-w*x), 1-2*(x*x+y*y)]
            for a, b in zip(actual, direction):
                self.assertAlmostEqual(a, b)
        iso = ns['_preset_rotation']('iso_3_4')
        self.assertAlmostEqual(sum(v*v for v in iso), 1)
        with self.assertRaises(ValueError):
            ns['_preset_rotation']('sideways')

    def test_view_set_lens_and_camera_match_schema(self):
        ns = kernel()
        previous = sys.modules.get('workspaces')
        sys.modules['workspaces'] = SimpleNamespace(WORKSPACES={})
        camera = ns['bpy'].context.scene.objects[1]
        camera.type = 'CAMERA'
        space = SimpleNamespace(lens=50, camera=None,
                    region_3d=SimpleNamespace(view_rotation=[1, 0, 0, 0], view_location=[0, 0, 0],
                                             view_distance=10, view_perspective='PERSP'),
                    shading=SimpleNamespace(type='SOLID'),
                    overlay=SimpleNamespace(show_wireframes=False, show_face_orientation=False, show_overlays=True,
                                            show_axis_x=True, show_axis_y=True, show_axis_z=True, show_stats=False))
        vp = SimpleNamespace(space=space, workspaces=SimpleNamespace(current='layout'),
                             find_main_view=Mock(), redraw=Mock())
        runtime = ns['AgentRuntime'](vp)
        self.assertEqual(runtime._view()['humanControlState'], 'idle')
        state_request = lambda paused: runtime.execute({'channel': 'command', 'id': 'control', 'targetId': 'target',
                    'generation': 1, 'runtimeGeneration': 'a'*32, 'op': 'control.state', 'payload': {'paused': paused}})
        runtime.last_input_ts = time.monotonic()
        self.assertEqual(runtime._view()['humanControlState'], 'interacting')
        with self.assertRaises(ns['CommandError']) as busy_error:
            runtime.execute({'channel': 'command', 'id': 'apply', 'targetId': 'target', 'generation': 1,
                             'runtimeGeneration': 'a'*32, 'op': 'scene.apply', 'payload': {'ops': []}})
        self.assertEqual(busy_error.exception.code, 'BLENDER_BUSY')
        self.assertEqual(busy_error.exception.details, {'retryable': True, 'effectState': 'none'})
        runtime.last_input_ts = 0.0
        self.assertEqual(runtime._view()['humanControlState'], 'idle')
        self.assertEqual(state_request(True), {'paused': True})
        self.assertEqual(runtime._view()['humanControlState'], 'paused')
        with self.assertRaises(ns['CommandError']) as paused_error:
            runtime.execute({'channel': 'command', 'id': 'script', 'targetId': 'target', 'generation': 1,
                             'runtimeGeneration': 'a'*32, 'op': 'script.exec', 'payload': {'code': 'x = 1'}})
        self.assertEqual(paused_error.exception.code, 'CONTROL_PAUSED')
        self.assertEqual(paused_error.exception.details, {'retryable': False, 'effectState': 'none'})
        self.assertEqual(state_request(False), {'paused': False})
        self.assertEqual(runtime._view()['humanControlState'], 'idle')
        request = lambda changes: runtime.execute({'channel': 'command', 'id': 'view', 'targetId': 'target',
                    'generation': 1, 'runtimeGeneration': 'a'*32, 'op': 'view.set', 'payload': {'changes': changes}})
        try:
            self.assertEqual(runtime._view()['overlays'], {'showWireframes': False, 'showFaceOrientation': False,
                             'showOverlays': True, 'showAxis': True, 'showStats': False})
            overlay_result = finish(request({'overlays': {'showAxis': False, 'showStats': True}}))
            self.assertEqual(overlay_result['overlays'], {'showWireframes': False, 'showFaceOrientation': False,
                             'showOverlays': True, 'showAxis': False, 'showStats': True})
            for attr in ('show_axis_x', 'show_axis_y', 'show_axis_z'):
                self.assertFalse(getattr(space.overlay, attr))
            self.assertTrue(space.overlay.show_stats)
            overlay_result = finish(request({'overlays': {'showAxis': True, 'showStats': False}}))
            self.assertTrue(overlay_result['overlays']['showAxis'])
            for attr in ('show_axis_x', 'show_axis_y', 'show_axis_z'):
                self.assertTrue(getattr(space.overlay, attr))
            self.assertFalse(space.overlay.show_stats)
            for attr in ('show_axis_x', 'show_axis_y', 'show_axis_z'):
                setattr(space.overlay, attr, False)
                self.assertFalse(runtime._view()['overlays']['showAxis'])
                setattr(space.overlay, attr, True)
            for lens in (1, 35, 10000):
                result = finish(request({'lens': lens, 'cameraId': 'part_managed', 'projection': 'CAMERA'}))
                self.assertEqual(space.lens, lens)
                self.assertIs(space.camera, camera)
                self.assertTrue(space.use_local_camera)
                self.assertEqual(result['projection'], 'CAMERA')
            for changes in ({'lens': True}, {'lens': 0}, {'lens': 10001}, {'lens': math.nan},
                            {'cameraId': ''}, {'cameraId': 'missing'}, {'cameraId': 'Cube'}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    finish(request(changes))
            self.assertEqual(space.lens, 10000)
            self.assertIs(space.camera, camera)
        finally:
            if previous is None:
                sys.modules.pop('workspaces', None)
            else:
                sys.modules['workspaces'] = previous

    def test_workspace_without_view_degrades_and_rebinds(self):
        ns = kernel()
        previous = sys.modules.get('workspaces')
        sys.modules['workspaces'] = SimpleNamespace(WORKSPACES={'rendering': ()})
        calls = []
        def activate(key):
            calls.append(key)
            yield
        vp = SimpleNamespace(workspaces=SimpleNamespace(current='rendering'), space=None,
                             activate_workspace=activate, find_main_view=lambda: calls.append('find'),
                             redraw=lambda: None)
        runtime = ns['AgentRuntime'](vp)
        try:
            result = finish(runtime._set_view({'workspace': 'rendering', 'shading': 'MATERIAL'}))
            self.assertFalse(result['viewAvailable'])
            self.assertIn('VIEW_3D', result['viewWarning'])
            self.assertNotIn('rotation', result)
            self.assertNotIn('location', result)
            self.assertNotIn('distance', result)
            self.assertNotIn('shading', result)
            self.assertNotIn('overlays', result)
            json.dumps(result, allow_nan=False)
            self.assertIn('rendering', calls)
            self.assertGreaterEqual(calls.count('find'), 2)
        finally:
            if previous is None:
                sys.modules.pop('workspaces', None)
            else:
                sys.modules['workspaces'] = previous


class SandboxTests(unittest.TestCase):
    def test_script_rejected_before_checkpoint(self):
        ns = kernel()
        class Rejected(Exception):
            code, lineno = 'SANDBOX_REJECTED', 1
        def reject(_):
            raise Rejected('blocked import os')
        ns['check_script'] = reject
        runtime = ns['AgentRuntime'](SimpleNamespace())
        runtime._checkpoint = Mock(side_effect=AssertionError('must not checkpoint rejected script'))
        with self.assertRaises(ns['CommandError']) as result:
            runtime._script({'code': 'import os'})
        self.assertEqual(result.exception.code, 'SANDBOX_REJECTED')
        self.assertEqual(result.exception.details['lineno'], 1)
        runtime._checkpoint.assert_not_called()

    def test_missing_sandbox_is_capability_unavailable(self):
        ns = kernel()
        with self.assertRaises(ns['CommandError']) as result:
            ns['AgentRuntime'](SimpleNamespace())._script({'code': 'x=1'})
        self.assertEqual(result.exception.code, 'CAPABILITY_UNAVAILABLE')

    def test_namespace_is_explicit_builtin_whitelist(self):
        ns = kernel()
        ns['importlib'] = SimpleNamespace(import_module=lambda name: math if name == 'math' else SimpleNamespace())
        namespace = ns['_script_namespace']({'count': 3})
        self.assertIsInstance(namespace['__builtins__'], dict)
        for forbidden in ('open', 'eval', 'exec', 'compile', 'globals', 'locals', 'vars', 'input'):
            self.assertNotIn(forbidden, namespace['__builtins__'])
        self.assertIsNot(namespace['__builtins__']['__import__'], builtins.__import__)
        with self.assertRaises(ImportError):
            namespace['__builtins__']['__import__']('os')
        exec('import math\nresult=sum(range(params["count"]))', namespace, namespace)
        self.assertEqual(namespace['result'], 3)


class MacroTests(unittest.TestCase):
    def test_macro_closed_parameters_rejected_before_mutation(self):
        ns = kernel()
        cases = [
            ('modifier.ensure', {'sceneId': 'scn_test', 'target': {'name': 'Cube'}, 'modifier': {'type': 'EXPLODE'}}),
            ('modifier.ensure', {'sceneId': 'scn_test', 'target': {'name': 'Cube'}, 'modifier': {'type': 'BEVEL', 'params': {'levels': 3}}}),
            ('uv.unwrap', {'sceneId': 'scn_test', 'target': {'name': 'Cube'}, 'method': 'bad'}),
            ('uv.unwrap', {'sceneId': 'scn_test', 'target': {'name': 'Cube'}, 'method': 'smart_project', 'angleLimit': 90}),
            ('light.ensure', {'sceneId': 'scn_test', 'stableId': 'lig_key', 'lightType': 'bad'}),
            ('camera.ensure', {'sceneId': 'scn_test', 'stableId': 'cam_main', 'lens': -1}),
            ('material.preset', {'sceneId': 'scn_test', 'stableId': 'mat_test', 'preset': 'bad'}),
        ]
        for op, args in cases:
            with self.subTest(op=op, args=args), self.assertRaises(ValueError):
                ns['_macro'](op, args)

    def test_extended_primitive_dimension_validation(self):
        ns = kernel()
        for shape in ({'kind': 'sphere', 'radius': -1}, {'kind': 'icosphere', 'radius': 1, 'subdivisions': 9},
                      {'kind': 'torus', 'majorRadius': 1, 'minorRadius': 0},
                      {'kind': 'cone', 'radius1': -1, 'radius2': 0, 'depth': 1},
                      {'kind': 'plane', 'size': [1, -1]}, {'kind': 'grid', 'size': [1, 1], 'xSegments': 0, 'ySegments': 4}):
            with self.subTest(shape=shape), self.assertRaises(ValueError):
                ns['_primitive']({'sceneId': 'scn_test', 'stableId': 'part_test', 'shape': shape})

    def test_target_selector_is_exclusive(self):
        ns = kernel()
        with self.assertRaises(ValueError):
            ns['_targets']({'name': 'Cube', 'stableId': 'part_managed'})
        self.assertEqual(ns['_targets']({'name': 'Cube'})[0].name, 'Cube')


class SchemaPayloadTests(unittest.TestCase):
    """Run real dispatch/validation against native API fakes, never claim GUI evidence."""
    ROOT = SOURCE.parents[2]
    SCHEMAS = ROOT / 'schemas/blender/operations/v1'
    COMMON = json.loads((ROOT / 'schemas/blender/tools/v1/common.schema.json').read_text(encoding='utf-8'))['$defs']

    def fixture(self):
        ns = kernel()
        calls = []
        class Store(list):
            def get(self, name):
                return next((item for item in self if item.name == name), None)
            def new(self, *args, **kwargs):
                item = self.factory(*args, **kwargs)
                self.append(item)
                return item
            def remove(self, item, **kwargs):
                super().remove(item)
            def link(self, item):
                self.append(item)
            def unlink(self, item):
                self.remove(item)
            def move(self, before, after):
                self.insert(after, self.pop(before))
        objects, meshes, materials, collections = Store(), Store(), Store(), Store()
        def mesh(name):
            result = Object('mesh fixture').data
            result.name, result.users = name, 1
            result.vertices = Vertices()
            def from_pydata(vertices, edges, faces):
                result.vertices = Vertices(SimpleNamespace(co=Vec(point), groups=[]) for point in vertices)
                result.polygons = [SimpleNamespace(vertices=face, material_index=0) for face in faces]
            result.from_pydata = from_pydata
            return result
        meshes.factory = mesh
        def new_object(name, data):
            obj = Object(name)
            obj.type = getattr(data, 'object_type', 'MESH') if data is not None else 'EMPTY'
            obj.data, obj.children_recursive = data, []
            obj.matrix_parent_inverse = SimpleNamespace(identity=Mock())
            obj.modifiers = Store()
            obj.modifiers.factory = lambda name, kind: SimpleNamespace(name=name, type=kind, show_viewport=True,
                                                                       show_render=True, use_axis=[True, False, False])
            return obj
        objects.factory = new_object
        collections.factory = lambda name: SimpleNamespace(name=name, objects=Store())
        collection = collections.new('fixture')
        ns['_collection'] = lambda scene_id: collection
        def stamp(obj):
            obj['dsh.content_hash'] = 'a'*64
            return 'a'*64
        ns['_stamp_content_hash'], ns['_content_hash'] = stamp, lambda obj: 'a'*64
        target = objects.new('Cube', meshes.new('cube'))
        target.update({'dsh.stable_id': 'part_body', 'dsh.scene_id': 'scn_main', 'dsh.managed_by': 'dsh-agent'})
        stamp(target)
        ns['bpy'].context.scene.objects = objects
        def material(name):
            result = Object(name)
            result.use_nodes = True
            sockets = [SimpleNamespace(identifier=key, default_value=0, is_linked=False) for key in
                       ('Base Color', 'Metallic', 'Roughness', 'Alpha', 'IOR', 'Transmission Weight', 'Emission Color', 'Emission Strength')]
            shader = SimpleNamespace(name='Principled', bl_idname='ShaderNodeBsdfPrincipled', inputs=sockets)
            result.node_tree = SimpleNamespace(nodes=[shader], links=[])
            return result
        materials.factory = material
        def recipe(name, base_color=None, roughness=0.5, image=None):
            return materials.new(name)
        ns['kit'] = SimpleNamespace(qa=SimpleNamespace(world_bbox=lambda obj: ns['_bounds'](obj.matrix_world @ Vec(corner) for corner in obj.bound_box)),
                    material=SimpleNamespace(**{name: recipe for name in
                    ('pbr_metal', 'pbr_wood', 'pbr_fabric', 'pbr_glass', 'pbr_skin', 'pbr_painted', 'pbr_emissive', 'from_image_texture')}))
        ns['_material_info'] = lambda item: {'name': item.name, 'stableId': item.get('dsh.stable_id')}
        light_data, camera_data = Store(), Store()
        light_data.factory = lambda name, kind: SimpleNamespace(name=name, object_type='LIGHT', type=kind,
                        energy=0, color=[1, 1, 1], size=1, size_y=1, spot_size=1, spot_blend=0)
        camera_data.factory = lambda name: SimpleNamespace(name=name, object_type='CAMERA', lens=50,
                        sensor_width=36, clip_start=0.1, clip_end=1000)
        images, brushes = Store(), Store()
        images.factory = lambda name: SimpleNamespace(name=name, size=[2, 2], pixels=Pixels([0.0] * 16),
                                                      update=lambda: None, filepath_raw='', file_format='PNG')
        brushes.factory = lambda name, mode=None: SimpleNamespace(
            name=name, mode=mode, sculpt_brush_type='DRAW', size=10.0, strength=0.5,
            color=[0.0, 0.0, 0.0], secondary_color=[0.0, 0.0, 0.0], blend='MIX',
            use_pressure_strength=False, use_pressure_size=False)
        images.new('registered')
        ns['bpy'].data = SimpleNamespace(objects=objects, meshes=meshes, materials=materials, collections=collections,
                                        lights=light_data, cameras=camera_data,
                                        images=images, brushes=brushes)
        region = SimpleNamespace(type='WINDOW', width=960, height=540)
        area = SimpleNamespace(type='VIEW_3D', regions=[region], width=960, height=540,
                               spaces=SimpleNamespace(active=SimpleNamespace(region_3d=SimpleNamespace())))
        window = SimpleNamespace(screen=SimpleNamespace(areas=[area]))
        ns['bpy'].context.window_manager = SimpleNamespace(windows=[window])
        ns['bpy'].context.tool_settings = SimpleNamespace(
            sculpt=SimpleNamespace(brush=None, use_symmetry_x=True, use_symmetry_y=True, use_symmetry_z=True))
        ns['bpy'].context.scene.tool_settings = SimpleNamespace(
            image_paint=SimpleNamespace(canvas=None, brush=None,
                                        unified_paint_settings=SimpleNamespace(use_unified_color=True, color=[0.0, 0.0, 0.0])))
        class Override:
            def __init__(self, **kwargs): pass
            def __enter__(self): return None
            def __exit__(self, *args): pass
        ns['bpy'].context.temp_override = Override
        class Selection:
            def __init__(self, *args): pass
            def __enter__(self): return self
            def __exit__(self, *args): pass
        ns['_selection'] = Selection
        def native(name, factory=False):
            def invoke(**kwargs):
                calls.append((name, kwargs))
                if factory:
                    ns['bpy'].context.object = objects.new('Factory', meshes.new('factory'))
                    ns['bpy'].context.object.users_collection = []
                return {'FINISHED'}
            invoke.get_rna_type = lambda: SimpleNamespace(properties={})
            invoke.poll = lambda: True
            return invoke
        ns['bpy'].ops = SimpleNamespace(
            mesh=SimpleNamespace(**{name: native(name, True) for name in ('primitive_uv_sphere_add', 'primitive_ico_sphere_add',
                        'primitive_cone_add', 'primitive_torus_add', 'primitive_grid_add')}, select_all=native('select_all')),
            object=SimpleNamespace(mode_set=native('mode_set'), modifier_apply=native('modifier_apply')),
            uv=SimpleNamespace(**{name: native(name) for name in ('smart_project', 'cube_project', 'unwrap', 'pack_islands')}),
            sculpt=SimpleNamespace(brush_stroke=native('brush_stroke')),
            paint=SimpleNamespace(image_paint=native('image_paint')),
            ed=SimpleNamespace(undo_push=native('undo_push')))
        return ns, target, calls

    def examples(self):
        target = {'name': 'Cube'}
        basic = {'sceneId': 'scn_main'}
        yield 'collection.ensure', basic
        for kind in ('empty', 'mesh'):
            yield 'object.ensure', {**basic, 'stableId': 'obj_new', 'label': 'Created', 'kind': kind}
        yield 'object.parent', {**basic, 'childId': 'part_body', 'parentId': None}
        yield 'object.transform', {**basic, 'stableId': 'part_body', 'translation': [0, 0, 0], 'rotation': [1, 0, 0, 0], 'scale': [1, 1, 1]}
        yield 'object.remove', {**basic, 'stableId': 'part_body', 'expectedManagedHash': 'a'*64, 'cascadeIds': []}
        yield 'material.ensure', {**basic, 'stableId': 'mat_new', 'label': 'New', 'roughness': 0.5, 'metallic': 0.5, 'opacity': 1, 'baseColorLinear': [0.5]*3}
        yield 'material.assign', {**basic, 'targetStableId': 'part_body', 'materialId': 'mat_ready', 'slot': 0}
        shapes = [
            {'kind': 'box', 'size': [1, 1, 1]}, {'kind': 'cylinder', 'radius': 1, 'height': 1},
            {'kind': 'frustum', 'bottomRadius': 1, 'topRadius': 0, 'height': 1},
            {'kind': 'sphere', 'radius': 1, 'segments': 3, 'rings': 3},
            {'kind': 'icosphere', 'radius': 1, 'subdivisions': 1},
            {'kind': 'cone', 'radius1': 1, 'radius2': 0, 'depth': 1, 'segments': 3},
            {'kind': 'torus', 'majorRadius': 1, 'minorRadius': 1, 'majorSegments': 3, 'minorSegments': 3},
            {'kind': 'plane', 'size': [1, 1], 'segments': 1},
            {'kind': 'grid', 'size': [1, 1, 1], 'xSegments': 2, 'ySegments': 2}]
        for shape in shapes:
            yield 'mesh.primitive', {**basic, 'stableId': 'part_new', 'shape': shape}
        parameters = {'SUBSURF': {'levels': 1, 'renderLevels': 1}, 'BEVEL': {'width': 1, 'segments': 1, 'limitMethod': 'ANGLE'},
                      'MIRROR': {'useAxisX': True, 'useAxisY': False, 'useAxisZ': False, 'useClipping': True},
                      'SOLIDIFY': {'thickness': 1, 'offset': 0}, 'ARRAY': {'count': 1, 'useRelativeOffset': True, 'relativeOffset': [1, 0, 0]},
                      'BOOLEAN': {'operation': 'DIFFERENCE', 'solver': 'EXACT', 'objectName': 'Cube'},
                      'SHRINKWRAP': {'targetName': 'Cube', 'wrapMethod': 'PROJECT', 'offset': 0},
                      'WEIGHTED_NORMAL': {'keepSharp': True, 'weight': 1}}
        for kind, params in parameters.items():
            yield 'modifier.ensure', {**basic, 'target': target, 'index': 0,
                       'modifier': {'type': kind, 'params': params, 'showViewport': True, 'showRender': True}}
        yield 'modifier.apply', {**basic, 'target': target, 'modifierName': 'Ready'}
        for method in ('SMART_PROJECT', 'CUBE_PROJECT', 'ANGLE_BASED'):
            yield 'uv.unwrap', {**basic, 'target': target, 'method': method, 'angleLimit': 66, 'islandMargin': 0.02, 'packIslands': True}
        for preset in ('pbr_metal', 'pbr_wood', 'pbr_fabric', 'pbr_glass', 'pbr_skin', 'pbr_painted', 'pbr_emissive', 'from_image_texture'):
            params = {'baseColor': [0.5]*3, 'metallic': 0.5, 'roughness': 0.5, 'ior': 1.5,
                      'transmission': 0.5, 'emissionColor': [0.5]*3, 'emissionStrength': 1}
            if preset == 'from_image_texture': params['imageName'] = 'registered'
            yield 'material.preset', {**basic, 'stableId': 'mat_new', 'preset': preset, 'params': params, 'assignTo': target}
        yield 'light.ensure', {**basic, 'stableId': 'lig_new', 'lightType': 'AREA', 'location': [0, 0, 0], 'rotation': [1, 0, 0, 0],
                    'energy': 1, 'color': [1]*3, 'size': 1, 'sizeY': 1, 'spotSize': 45, 'spotBlend': 0.5, 'strength': 1}
        yield 'camera.ensure', {**basic, 'stableId': 'cam_new', 'location': [0, 0, 0], 'rotation': [1, 0, 0, 0],
                    'lens': 50, 'sensorWidth': 36, 'clipStart': 0.1, 'clipEnd': 1000, 'makeActive': True}
        yield 'sculpt.stroke', {**basic, 'target': target, 'stroke': [[0.5, 0.5], [0.5, 0.6]]}
        yield 'paint.image_stroke', {**basic, 'target': target, 'image': 'registered', 'stroke': [[0.5, 0.5]]}

    def apply(self, op, args):
        ns, target, calls = self.fixture()
        ready = ns['bpy'].data.materials.new('Ready')
        ready.update({'dsh.stable_id': 'mat_ready', 'dsh.scene_id': 'scn_main', 'dsh.managed_by': 'dsh-agent'})
        target.modifiers.new('Ready', 'BEVEL')
        result = ns['_op'](op, args)
        return ns, result, calls

    def test_all_operation_branches_and_mesh_readback(self):
        seen = set()
        for op, args in self.examples():
            with self.subTest(op=op, args=args):
                ns, result, calls = self.apply(op, args)
                seen.add(op)
                if op == 'object.ensure' and args['kind'] == 'mesh':
                    created = ns['_query']({'ids': ['obj_new']})['objects'][0]
                    self.assertEqual((created['type'], created['vertices'], created['modifierStack']), ('MESH', 0, []))
                if op == 'mesh.primitive' and args['shape']['kind'] in {'cylinder', 'frustum'}:
                    self.assertEqual(result['vertices'], 64)  # omitted segments defaults to 32
        ns = kernel()
        self.assertEqual(seen, ns['SUPPORTED_OPS'] | ns['MACRO_OPS'])

    def numeric_leaves(self, schema, value, path=()):
        if '$ref' in schema:
            schema = self.COMMON[schema['$ref'].split('/')[-1]]
        alternatives = schema.get('oneOf', schema.get('anyOf'))
        if alternatives:
            def matches(candidate):
                if '$ref' in candidate: candidate = self.COMMON[candidate['$ref'].split('/')[-1]]
                if isinstance(value, dict):
                    return candidate.get('type') == 'object' and all('const' not in sub or value.get(key) == sub['const'] for key, sub in candidate.get('properties', {}).items())
                if isinstance(value, list):
                    return candidate.get('type') == 'array' and candidate.get('minItems', 0) <= len(value) <= candidate.get('maxItems', math.inf)
                return candidate.get('type') == 'null' and value is None
            schema = next(candidate for candidate in alternatives if matches(candidate))
            yield from self.numeric_leaves(schema, value, path)
        elif schema.get('type') in {'number', 'integer'}:
            if not schema.get('unitQuaternion'):
                yield path, schema
        elif isinstance(value, dict):
            for key, child in schema.get('properties', {}).items():
                if key in value: yield from self.numeric_leaves(child, value[key], path + (key,))
        elif isinstance(value, list) and not schema.get('unitQuaternion'):
            for index, child in enumerate(value):
                yield from self.numeric_leaves(schema['items'], child, path + (index,))

    def test_schema_numeric_boundaries_through_native_branches(self):
        for op, example in self.examples():
            schema = json.loads((self.SCHEMAS / (op + '.schema.json')).read_text(encoding='utf-8'))
            for path, leaf in self.numeric_leaves(schema, example):
                integer = leaf['type'] == 'integer'
                low = leaf.get('minimum', -1000000000000)
                if 'exclusiveMinimum' in leaf:
                    low = leaf['exclusiveMinimum'] + 1 if integer else math.nextafter(leaf['exclusiveMinimum'], math.inf)
                high = leaf.get('maximum', 1000000000000)
                accepted = [low, high]
                rejected = [math.inf, -math.inf, math.nan]
                if 'minimum' in leaf: rejected.append(leaf['minimum'] - 1)
                if 'exclusiveMinimum' in leaf: rejected.append(leaf['exclusiveMinimum'])
                if 'maximum' in leaf: rejected.append(leaf['maximum'] + 1)
                for value, valid in [(item, True) for item in accepted] + [(item, False) for item in rejected]:
                    args = json.loads(json.dumps(example))
                    cursor = args
                    for key in path[:-1]: cursor = cursor[key]
                    cursor[path[-1]] = value
                    with self.subTest(op=op, path=path, value=value, valid=valid):
                        if valid:
                            self.apply(op, args)
                        else:
                            with self.assertRaises(ValueError) as error:
                                self.apply(op, args)
                            self.assertFalse(hasattr(error.exception, 'code'), 'must fail payload validation, not a native command')

    def test_degenerate_cones_are_reported_without_payload_rejection(self):
        for shape in ({'kind': 'cone', 'radius1': 0, 'radius2': 0, 'depth': 1},
                      {'kind': 'frustum', 'bottomRadius': 0, 'topRadius': 0, 'height': 1}):
            with self.subTest(shape=shape):
                _, result, _ = self.apply('mesh.primitive', {'sceneId': 'scn_main', 'stableId': 'part_new', 'shape': shape})
                self.assertTrue(result['degenerate'])


class ExecutionTests(unittest.TestCase):
    def fixture(self):
        ns = kernel()
        ns['check_script'] = lambda code: None
        ns['_total_triangles'] = lambda: 12
        viewport = SimpleNamespace(redraw=Mock())
        runtime = ns['AgentRuntime'](viewport)
        runtime._checkpoint = Mock(return_value={'checkpointId': 'cp_test'})
        runtime.rollback = Mock(return_value={'restored': True})
        ns['_script_namespace'] = lambda params: {'params': params, 'objects': ns['bpy'].context.scene.objects,
                                                  'make': lambda: ns['bpy'].context.scene.objects.append(Object('Created')),
                                                  '__builtins__': {'ValueError': ValueError}}
        return ns, runtime

    def test_script_success_assigns_identity_and_injects_params(self):
        ns, runtime = self.fixture()
        ns['uuid'] = SimpleNamespace(uuid4=lambda: SimpleNamespace(hex='0'*32))
        result = runtime._script({'code': 'make()\nobjects[-1].location = params["position"]', 'params': {'position': [1, 2, 3]}})
        created = result['createdObjects'][0]
        self.assertEqual(created['location'], [1, 2, 3])
        self.assertRegex(created['stableId'], r'^obj_[a-z][a-z0-9_]{0,47}$')
        self.assertEqual(created['managedBy'], 'dsh-agent')
        self.assertEqual(result['totalTriangles'], 12)
        self.assertEqual(result['modifiedObjects'], [])
        self.assertEqual(result['deletedObjects'], [])
        self.assertIsNone(result['bboxChanges'][0]['before'])
        runtime.rollback.assert_not_called()

    def test_unmanaged_mutation_and_budget_roll_back(self):
        for payload, expected in (({'code': 'objects[0].location = [1,2,3]'}, 'UNMANAGED_WRITE'),
                                  ({'code': 'make()', 'limits': {'maxTriangles': 1}}, 'OUTPUT_LIMIT')):
            ns, runtime = self.fixture()
            with self.subTest(expected=expected), self.assertRaises(ns['CommandError']) as error:
                runtime._script(payload)
            self.assertEqual(error.exception.code, expected)
            self.assertTrue(error.exception.details['rolledBack'])
            runtime.rollback.assert_called_once_with('cp_test')

    def test_allow_unmanaged_and_target_audit(self):
        ns, runtime = self.fixture()
        result = runtime._script({'code': 'objects[0].location = [1,2,3]', 'allowUnmanaged': True, 'targetObjects': ['Cube']})
        self.assertEqual(result['modifiedObjects'][0]['name'], 'Cube')
        ns, runtime = self.fixture()
        with self.assertRaises(ns['CommandError']) as error:
            runtime._script({'code': 'objects[0].location = [1,2,3]', 'allowUnmanaged': True, 'targetObjects': ['Managed']})
        self.assertEqual(error.exception.code, 'TARGET_MISMATCH')
        runtime.rollback.assert_called_once()

    def test_exception_default_rollback_and_opt_out(self):
        for rollback in (True, False):
            ns, runtime = self.fixture()
            with self.assertRaises(ns['CommandError']) as error:
                runtime._script({'code': 'raise ValueError("test failure")', 'rollbackOnError': rollback})
            self.assertEqual(error.exception.code, 'SCRIPT_ERROR')
            self.assertEqual(error.exception.details['rolledBack'], rollback)
            self.assertEqual(runtime.rollback.call_count, int(rollback))

    def rollback_fixture(self, fail=False):
        ns = kernel()
        state = {'restored': False, 'override': False}
        class Override:
            def __enter__(self): state['override'] = True
            def __exit__(self, *_): state['override'] = False
        area = SimpleNamespace(type='VIEW_3D', regions=[SimpleNamespace(type='WINDOW')])
        window = SimpleNamespace(screen=SimpleNamespace(areas=[area]))
        context = ns['bpy'].context
        context.scene, context.window, context.area, context.mode = {'dsh.checkpoint': 'cp_test'}, window, None, 'OBJECT'
        context.screen = None
        context.preferences = SimpleNamespace(edit=SimpleNamespace(undo_steps=32))
        def override(**kwargs):
            self.assertIs(kwargs['screen'], window.screen)
            self.assertIs(kwargs['window'], window)
            self.assertIs(kwargs['area'], area)
            self.assertIs(kwargs['region'], area.regions[0])
            return Override()
        context.temp_override = Mock(side_effect=override)
        def command(restore=False, **kwargs):
            self.assertTrue(state['override'])
            if restore and fail:
                raise RuntimeError('undo context is incorrect')
            state['restored'] = restore
            return {'FINISHED'}
        push, undo = Mock(side_effect=command), Mock(side_effect=lambda: command(restore=True))
        push.poll = undo.poll = lambda: state['override']
        ns['bpy'].ops = SimpleNamespace(ed=SimpleNamespace(undo_push=push, undo=undo))
        ns['_scene_snapshot'] = lambda: 'before' if state['restored'] else 'after'
        ns['_snapshot_digest'] = lambda snapshot: snapshot
        runtime = ns['AgentRuntime'](SimpleNamespace(window=window, find_main_view=Mock(), redraw=Mock()))
        runtime.checkpoints = [{'checkpointId': 'cp_test', 'digest': 'before'}]
        return ns, runtime, context.temp_override

    def test_script_error_survives_rollback_failure(self):
        message = 'Operator bpy.ops.object.select_all.poll() failed, context is incorrect'
        for original_code in ('SCRIPT_ERROR', 'TIMEOUT'):
            ns, runtime = self.fixture()
            original = ValueError(message) if original_code == 'SCRIPT_ERROR' else ns['CommandError']('TIMEOUT', message, lineno=7)
            def fail():
                raise original
            ns['_script_namespace'] = lambda params: {'fail': fail}
            runtime.rollback.side_effect = ns['CommandError']('ROLLBACK_FAILED', 'undo context is incorrect')
            previous_trace = sys.gettrace()
            with self.subTest(code=original_code), self.assertRaises(ns['CommandError']) as error:
                runtime._script({'code': 'fail()'})
            self.assertEqual(error.exception.code, original_code)
            self.assertEqual(str(error.exception), message)
            self.assertFalse(error.exception.details['rolledBack'])
            self.assertEqual(error.exception.details['checkpointId'], 'cp_test')
            self.assertEqual(error.exception.details['rollbackFailure'], {
                'code': 'ROLLBACK_FAILED', 'message': 'undo context is incorrect', 'effectState': 'unknown'})
            self.assertIs(error.exception.__cause__, original)
            self.assertIs(sys.gettrace(), previous_trace)
            if original_code == 'TIMEOUT':
                self.assertEqual(error.exception.details['lineno'], 7)
            runtime.rollback.assert_called_once_with('cp_test')
        ns, runtime, override = self.rollback_fixture(fail=True)
        with self.assertRaises(ns['CommandError']) as error:
            runtime.rollback('cp_test')
        self.assertEqual(error.exception.code, 'ROLLBACK_FAILED')
        self.assertEqual(error.exception.details, {'areaType': None, 'mode': 'OBJECT',
                         'undoStackDepth': None, 'undoAttempts': 1, 'undoCompleted': 0, 'undoStepLimit': 32,
                         'sceneBefore': {'objectCount': 5, 'digest': 'after'},
                         'sceneAfter': {'objectCount': 5, 'digest': 'after'},
                         'retainedCheckpointCount': 1, 'effectState': 'unknown'})
        self.assertEqual(override.call_count, 2)
        self.assertEqual(len(runtime.checkpoints), 1)

    def test_script_error_with_successful_rollback_has_no_failure(self):
        ns, runtime = self.fixture()
        with self.assertRaises(ns['CommandError']) as error:
            runtime._script({'code': 'raise ValueError("test failure")'})
        self.assertEqual(error.exception.code, 'SCRIPT_ERROR')
        self.assertEqual(str(error.exception), 'test failure')
        self.assertTrue(error.exception.details['rolledBack'])
        self.assertNotIn('rollbackFailure', error.exception.details)
        runtime.rollback.assert_called_once_with('cp_test')
        ns, runtime, override = self.rollback_fixture()
        self.assertEqual(runtime.rollback('cp_test'), {'restored': True, 'checkpointId': 'cp_test', 'undoAttempts': 1})
        self.assertEqual(override.call_count, 2)
        runtime.viewport.redraw.assert_called_once()

    def test_rollback_matches_content_despite_different_checkpoint_label(self):
        ns, runtime, override = self.rollback_fixture()
        ns['bpy'].context.scene['dsh.checkpoint'] = 'another_checkpoint'
        result = runtime.rollback('cp_test')
        self.assertEqual(result['undoAttempts'], 1)
        self.assertEqual(ns['bpy'].context.scene['dsh.checkpoint'], 'cp_test')
        ns['bpy'].ops.ed.undo.assert_called_once()
        self.assertEqual(override.call_count, 2)
        # Identical content with a different label also needs no undo at entry.
        ns['bpy'].context.scene['dsh.checkpoint'] = 'another_checkpoint'
        self.assertEqual(runtime.rollback('cp_test')['undoAttempts'], 0)
        ns['bpy'].ops.ed.undo.assert_called_once()

    def test_rollback_unavailable_before_dispatch_is_unchanged(self):
        ns, runtime, override = self.rollback_fixture()
        ns['bpy'].ops.ed.undo_push.poll = lambda: False
        with self.assertRaises(ns['CommandError']) as error:
            runtime.rollback('cp_test')
        self.assertEqual(error.exception.code, 'CAPABILITY_UNAVAILABLE')
        self.assertEqual(error.exception.details['effectState'], 'none')
        self.assertEqual(error.exception.details['sceneBefore'], error.exception.details['sceneAfter'])
        ns['bpy'].ops.ed.undo_push.assert_not_called()
        ns['bpy'].ops.ed.undo.assert_not_called()
        self.assertEqual(override.call_count, 1)

    def test_rollback_poll_failure_after_undo_reports_changed_scene(self):
        ns, runtime, override = self.rollback_fixture()
        undo = ns['bpy'].ops.ed.undo
        undo.poll = lambda: undo.call_count < 2 and override.call_count >= undo.call_count + 2
        runtime.checkpoints[0]['digest'] = 'unreachable'
        with self.assertRaises(ns['CommandError']) as error:
            runtime.rollback('cp_test')
        self.assertEqual(error.exception.code, 'ROLLBACK_FAILED')
        self.assertEqual(error.exception.details['effectState'], 'unknown')
        self.assertEqual(error.exception.details['undoCompleted'], 2)
        self.assertEqual(error.exception.details['undoAttempts'], 3)
        self.assertNotEqual(error.exception.details['sceneBefore'], error.exception.details['sceneAfter'])
        self.assertIn('changed the scene', str(error.exception))
        self.assertEqual(undo.call_count, 2)

    def test_rollback_stops_on_object_count_overshoot(self):
        ns, runtime, _ = self.rollback_fixture()
        undo = ns['bpy'].ops.ed.undo
        runtime.checkpoints[0].update(digest='unreachable', objectCount=9)
        ns['_scene_snapshot'] = lambda: 'lost' if undo.call_count else 'current_state'
        with self.assertRaises(ns['CommandError']) as error:
            runtime.rollback('cp_test')
        self.assertEqual(error.exception.details['undoAttempts'], 1)
        self.assertEqual(error.exception.details['sceneAfter']['objectCount'], 4)
        self.assertEqual(error.exception.details['effectState'], 'unknown')
        self.assertIn('checkpoint object-count boundary', str(error.exception))
        undo.assert_called_once()

    def test_rollback_never_exceeds_configured_undo_window(self):
        ns, runtime, _ = self.rollback_fixture()
        runtime.checkpoints[0]['digest'] = 'unreachable'
        with self.assertRaises(ns['CommandError']) as error:
            runtime.rollback('cp_test')
        self.assertEqual(error.exception.details['undoAttempts'], 32)
        self.assertEqual(ns['bpy'].ops.ed.undo.call_count, 32)
        self.assertEqual(error.exception.details['effectState'], 'unknown')

    def test_script_schema_limit_boundaries(self):
        for key, accepted, rejected in (
                ('maxTriangles', (1, 9007199254740991, 100000001.5), (0, 9007199254740992, math.inf, math.nan)),
                ('timeoutMs', (100, 3600000, 100.5), (0, 3600001, math.inf, math.nan))):
            for value in accepted:
                with self.subTest(key=key, value=value, accepted=True):
                    ns, runtime = self.fixture()
                    ns['_total_triangles'] = lambda: 0
                    result = runtime._script({'code': 'x=1', 'limits': {key: value}})
                    self.assertEqual(result['totalTriangles'], 0)
            for value in rejected:
                with self.subTest(key=key, value=value, accepted=False):
                    ns, runtime = self.fixture()
                    with self.assertRaises(ValueError):
                        runtime._script({'code': 'x=1', 'limits': {key: value}})
                    runtime._checkpoint.assert_not_called()
        ns, runtime = self.fixture()
        ns['_total_triangles'] = lambda: 0
        result = runtime.execute({'channel': 'command', 'id': 'id', 'targetId': 'target', 'generation': 1,
                   'runtimeGeneration': 'a'*32, 'op': 'scene.apply',
                   'payload': {'ops': [{'opId': 'script.exec', 'args': {'code': 'x=1', 'limits': {'maxTriangles': 9007199254740991}}}]}})
        self.assertEqual(len(result['results']), 1)

    def test_python_loop_timeout_restores_prior_trace(self):
        ns, runtime = self.fixture()
        previous = sys.gettrace()
        with self.assertRaises(ns['CommandError']) as error:
            runtime._script({'code': 'while True:\n    x=1', 'limits': {'timeoutMs': 2}})
        self.assertEqual(error.exception.code, 'TIMEOUT')
        self.assertIs(sys.gettrace(), previous)
        runtime.rollback.assert_called_once()


class ProjectAndCheckpointTests(unittest.TestCase):
    def test_project_save_as_hash_and_bound_save(self):
        ns = kernel()
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory, 'fixture.blend').resolve())
            def save(**kwargs):
                ns['bpy'].data.filepath = kwargs['filepath']
                Path(kwargs['filepath']).write_bytes(b'BLENDER fixture')
                return {'FINISHED'}
            ns['bpy'].ops = SimpleNamespace(wm=SimpleNamespace(save_as_mainfile=save))
            ns['bpy'].data.filepath = ''
            runtime = ns['AgentRuntime'](SimpleNamespace(project_path=None))
            result = finish(runtime._project({'action': 'saveAs', 'path': path}))
            self.assertEqual(result['sha256'], hashlib.sha256(b'BLENDER fixture').hexdigest())
            self.assertEqual(runtime.viewport.project_path, path)
            self.assertTrue(finish(runtime._project({'action': 'save'}))['saved'])
            with self.assertRaises(ns['CommandError']) as error:
                finish(runtime._project({'action': 'saveAs', 'path': path}))
            self.assertEqual(error.exception.code, 'OVERWRITE_REQUIRED')

    def test_save_or_export_stales_checkpoints_and_rollback_stops_before_undo(self):
        for action in ('saveAs', 'export'):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as directory:
                ns = kernel()
                scene = {'dsh.checkpoint': 'cp_fixture'}
                ns['bpy'].context.scene = scene
                undo_push, undo = Mock(), Mock()
                wm = SimpleNamespace(save_as_mainfile=Mock())
                export = Mock()
                ns['bpy'].ops = SimpleNamespace(ed=SimpleNamespace(undo_push=undo_push, undo=undo), wm=wm,
                                                export_scene=SimpleNamespace(gltf=export))
                runtime = ns['AgentRuntime'](SimpleNamespace(project_path=None))
                checkpoint = {'checkpointId': 'cp_fixture', 'digest': 'before'}
                runtime.checkpoints = [checkpoint]
                if action == 'saveAs':
                    path = str(Path(directory, 'fixture.blend').resolve())
                    def save(**kwargs):
                        ns['bpy'].data.filepath = kwargs['filepath']
                        Path(kwargs['filepath']).write_bytes(b'BLENDER fixture')
                        return {'FINISHED'}
                    wm.save_as_mainfile = save
                    finish(runtime._project({'action': 'saveAs', 'path': path}))
                    stale_reason = 'saveAs'
                else:
                    path = str(Path(directory, 'fixture.glb').resolve())
                    export.side_effect = lambda **kwargs: (Path(kwargs['filepath']).write_bytes(b'GLB fixture'), {'FINISHED'})[1]
                    export.get_rna_type.return_value = SimpleNamespace(properties={
                        'export_format': SimpleNamespace(enum_items=[SimpleNamespace(identifier='GLB')])})
                    runtime._asset({'action': 'export', 'path': path, 'format': 'glb'})
                    stale_reason = 'export'
                self.assertEqual(checkpoint['staleReason'], stale_reason)
                scene_before = dict(scene)
                with self.assertRaises(ns['CommandError']) as error:
                    runtime.rollback('cp_fixture')
                self.assertEqual(error.exception.code, 'CHECKPOINT_UNREACHABLE')
                self.assertEqual(error.exception.details, {'checkpointId': 'cp_fixture', 'staleReason': stale_reason, 'effectState': 'none'})
                self.assertEqual(scene, scene_before, 'unreachable checkpoint rejection must not mutate the scene')
                undo_push.assert_not_called()
                undo.assert_not_called()

    def test_open_disables_scripts_and_rebinds_project(self):
        ns = kernel()
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory, 'fixture.blend').resolve())
            Path(path).write_bytes(b'fixture')
            open_file = Mock(return_value={'FINISHED'})
            ns['bpy'].ops = SimpleNamespace(wm=SimpleNamespace(open_mainfile=open_file))
            ns['_query'] = lambda payload: {'objects': []}
            runtime = ns['AgentRuntime'](SimpleNamespace(project_path=None))
            rebound = []
            def rebind(value):
                runtime.viewport.project_path = value
                rebound.append(value)
                yield
            runtime._rebind = rebind
            result = finish(runtime._project({'action': 'open', 'path': path}))
            open_file.assert_called_once_with(filepath=path, load_ui=False, use_scripts=False)
            self.assertEqual(rebound, [path])
            self.assertEqual(result['projectPath'], path)

    def test_rebind_reconstructs_workspace_deck(self):
        ns = kernel()
        modules = {name: sys.modules.get(name) for name in ('workspaces', 'editor_windows')}
        deck = Mock(side_effect=lambda window: SimpleNamespace(window=window))
        sys.modules['workspaces'] = SimpleNamespace(WorkspaceDeck=deck)
        sys.modules['editor_windows'] = SimpleNamespace(EditorWindows=lambda window: 'new-editors', WindowPointer=lambda window: 'new-pointer')
        ns['bpy'].context.window_manager = SimpleNamespace(windows=['new-window'])
        activated = []
        def activate(key):
            activated.append(key)
            yield
        viewport = SimpleNamespace(offscreen=None, base_rotation=[1, 0, 0, 0], activate_workspace=activate,
                                   find_main_view=Mock(), redraw=Mock())
        runtime = ns['AgentRuntime'](viewport)
        try:
            finish(runtime._rebind('project.blend'))
            deck.assert_called_once_with('new-window')
            self.assertEqual(viewport.project_path, 'project.blend')
            self.assertEqual(viewport.editors, 'new-editors')
            self.assertFalse(hasattr(viewport, 'base_rotation'))
            self.assertEqual(activated, ['layout'])
        finally:
            for name, value in modules.items():
                if value is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = value

    def test_import_identity_can_be_reused_by_schema_operation(self):
        ns = kernel()
        ns['uuid'] = SimpleNamespace(uuid4=lambda: SimpleNamespace(hex='0'*32))
        def import_asset(**kwargs):
            ns['bpy'].data.objects.append(Object('Imported'))
            return {'FINISHED'}
        ns['bpy'].ops = SimpleNamespace(import_scene=SimpleNamespace(gltf=import_asset))
        runtime = ns['AgentRuntime'](SimpleNamespace(project_path=None, redraw=Mock()))
        runtime._checkpoint = Mock(return_value={'checkpointId': 'cp_import'})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'asset.glb')
            path.write_bytes(b'fixture; native importer is stubbed')
            result = runtime._asset({'action': 'import', 'path': str(path.resolve())})
        imported = result['importedObjects'][0]
        self.assertRegex(imported['stableId'], r'^obj_[a-z][a-z0-9_]{0,47}$')
        self.assertEqual(imported['managedBy'], 'external')
        self.assertEqual(ns['_targets']({'stableId': imported['stableId']})[0].name, 'Imported')

    def test_checkpoint_keeps_ten_and_undo_preserves_project_path(self):
        ns = kernel()
        scene = type('Scene', (dict,), {'objects': [None]})()
        state, history = {'value': 0}, []
        ns['bpy'].context.scene = scene
        ns['_scene_snapshot'] = lambda: {'value': state['value']}
        ns['_snapshot_digest'] = lambda snapshot: snapshot['value']
        def push(**kwargs):
            history.append((dict(scene), state['value']))
            return {'FINISHED'}
        def undo():
            history.pop()
            if not history:
                return {'CANCELLED'}
            marker, value = history[-1]
            scene.clear()
            scene.update(marker)
            state['value'] = value
            return {'FINISHED'}
        push.poll = undo.poll = lambda: True
        ns['bpy'].ops = SimpleNamespace(ed=SimpleNamespace(undo_push=push, undo=undo))
        ns['bpy'].data.filepath = 'unchanged.blend'
        vp = SimpleNamespace(find_main_view=Mock(), redraw=Mock(), project_path='unchanged.blend')
        runtime = ns['AgentRuntime'](vp)
        for index in range(12):
            state['value'] = index
            checkpoint = runtime._checkpoint(str(index))
        self.assertEqual(len(runtime.checkpoints), 10)
        self.assertTrue(all(cp['objectCount'] == 1 for cp in runtime.checkpoints))
        state['value'] = 99
        # Simulate an operator-generated intermediate state sharing the checkpoint marker.
        push(message='operator intermediate')
        state['value'] = 100
        self.assertTrue(runtime.rollback(checkpoint['checkpointId'])['restored'])
        self.assertEqual(state['value'], 11)
        self.assertEqual(ns['bpy'].data.filepath, 'unchanged.blend')
        self.assertEqual(vp.project_path, 'unchanged.blend')


class IntegrationBoundaryTests(unittest.TestCase):
    def test_real_sandbox_refuses_before_runtime_mutation(self):
        sandbox = importlib.import_module('ast_sandbox')
        ns = kernel()
        ns['check_script'] = sandbox.check_script
        runtime = ns['AgentRuntime'](SimpleNamespace())
        runtime._checkpoint = Mock()
        with self.assertRaises(ns['CommandError']) as error:
            runtime._script({'code': 'import os'})
        self.assertEqual(error.exception.code, 'SANDBOX_VIOLATION')
        self.assertEqual(error.exception.details['lineno'], 1)
        runtime._checkpoint.assert_not_called()

    def test_exponential_modifier_guard_precedes_evaluated_allocation(self):
        ns = kernel()
        obj = ns['bpy'].context.scene.objects[0]
        obj.data.loop_triangles = [None]*12
        obj.modifiers = [SimpleNamespace(type='SUBSURF', levels=12, show_viewport=True)]
        with self.assertRaises(ns['CommandError']) as error:
            ns['_guard_triangle_estimate'](2000000)
        self.assertEqual(error.exception.code, 'OUTPUT_LIMIT')
        self.assertGreater(error.exception.details['estimatedTriangles'], 2000000)

    def test_hello_advertises_exact_command_and_macro_union(self):
        ns = kernel()
        ns['bpy'].app = SimpleNamespace(version_string='5.3.0')
        request = {'channel': 'command', 'id': 'id', 'targetId': 'target', 'generation': 1,
                   'runtimeGeneration': 'a'*32, 'op': 'hello', 'payload': {}}
        result = ns['AgentRuntime'](SimpleNamespace()).execute(request)
        expected = ns['SUPPORTED_OPS'] | ns['MACRO_OPS'] | ns['COMMAND_OPS']
        self.assertEqual(set(result['supportedOps']), expected)
        # Derive the count from the live constants so adding an op cannot leave a stale literal behind.
        self.assertEqual(len(result['supportedOps']), len(expected))


class CommandDispatchTests(unittest.TestCase):
    def test_generator_command_waits_until_complete(self):
        path = SOURCE.with_name('viewport.py')
        tree = ast.parse(path.read_text(encoding='utf-8'))
        viewport = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Viewport')
        tick_node = next(n for n in viewport.body if isinstance(n, ast.FunctionDef) and n.name == 'tick')
        replies, requests = [], Queue()
        ns = {'requests': requests, 'Empty': Empty, 'json': json, 'reply': replies.append}
        exec(compile(ast.Module(body=[tick_node], type_ignores=[]), str(path), 'exec'), ns)
        request = {'channel': 'command', 'id': 'id', 'targetId': 'target', 'generation': 1, 'runtimeGeneration': 'a'*32}
        requests.put(request)
        def execute(_):
            yield
            return {'workspace': 'shading'}
        vp = SimpleNamespace(setup=None, pending=None, area=None, drawn=False,
                             agent_runtime=SimpleNamespace(execute=execute))
        ns['tick'](vp)
        self.assertEqual(replies, [])
        ns['tick'](vp)
        self.assertEqual(replies, [])
        ns['tick'](vp)
        response = json.loads(replies[0].removeprefix('command '))
        self.assertTrue(response['ok'])
        self.assertEqual(response['result'], {'workspace': 'shading'})
        self.assertIsNone(vp.command)


class V6KernelTests(unittest.TestCase):
    @staticmethod
    def space():
        return SimpleNamespace(region_3d=SimpleNamespace(view_rotation=[1, 0, 0, 0],
            view_location=[0, 0, 0], view_distance=10, view_perspective='PERSP'),
            shading=SimpleNamespace(type='SOLID'), overlay=SimpleNamespace(show_wireframes=False,
            show_face_orientation=False, show_overlays=True, show_axis_x=True, show_axis_y=True,
            show_axis_z=True, show_stats=False))

    def test_view_all_workspaces_and_nonfinite_vectors(self):
        ns = kernel()
        for key in ('layout', 'modeling', 'sculpting', 'uv-editing', 'texture-paint', 'shading',
                    'animation', 'rendering', 'compositing'):
            space = self.space() if key not in ('rendering', 'compositing') else None
            vp = SimpleNamespace(space=space, workspaces=SimpleNamespace(current=key), find_main_view=lambda: None)
            runtime = ns['AgentRuntime'](vp)
            result = runtime._view()
            self.assertEqual(result['viewAvailable'], space is not None)
            json.dumps(result, allow_nan=False)
            if space is None:
                self.assertNotIn('rotation', result)
                self.assertIn('VIEW_3D', result['viewWarning'])
        for attribute, value in (('view_rotation', [1, math.nan, 0, 0]),
                                 ('view_location', [0, math.inf, 0]), ('view_distance', -math.inf)):
            with self.subTest(attribute=attribute):
                space = self.space()
                setattr(space.region_3d, attribute, value)
                vp.space = space
                result = runtime._view()
                self.assertFalse(result['viewAvailable'])
                for field in ('rotation', 'location', 'distance'):
                    self.assertNotIn(field, result)
                json.dumps(result, allow_nan=False)
        vp.space = SimpleNamespace(region_3d=None)
        self.assertFalse(runtime._view()['viewAvailable'])

    def test_workspace_switch_pumps_before_readback(self):
        ns = kernel()
        previous = sys.modules.get('workspaces')
        sys.modules['workspaces'] = SimpleNamespace(WORKSPACES={'uv-editing': (), 'rendering': ()})
        state = {'pumped': False}
        vp = SimpleNamespace(space=None, workspaces=SimpleNamespace(current='layout'), redraw=lambda: None)
        def activate(key):
            vp.workspaces.current = key
            yield
        vp.activate_workspace = activate
        def bind():
            self.assertTrue(state['pumped'])
            vp.space = self.space() if vp.workspaces.current == 'uv-editing' else None
        vp.find_main_view = bind
        runtime = ns['AgentRuntime'](vp)
        try:
            iterator = runtime._set_view({'workspace': 'uv-editing'})
            next(iterator)  # workspace switch pending
            next(iterator)  # explicit pump after workspace completion
            state['pumped'] = True
            self.assertTrue(finish(iterator)['viewAvailable'])
            result = finish(runtime._set_view({'workspace': 'rendering'}))
            self.assertFalse(result['viewAvailable'])
            self.assertEqual(result['workspace'], 'rendering')
        finally:
            if previous is None:
                sys.modules.pop('workspaces', None)
            else:
                sys.modules['workspaces'] = previous

    def test_find_main_view_rebinds_and_prefers_ready_region(self):
        tree = ast.parse(SOURCE.with_name('viewport.py').read_text(encoding='utf-8'))
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'Viewport')
        method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == 'find_main_view')
        namespace = {}
        exec(compile(ast.Module(body=[method], type_ignores=[]), '<viewport-view-test>', 'exec'), namespace)
        ready = SimpleNamespace(type='VIEW_3D', width=10, height=10, spaces=SimpleNamespace(active=self.space()))
        stale = SimpleNamespace(type='VIEW_3D', width=100, height=100, spaces=SimpleNamespace(active=SimpleNamespace(region_3d=None)))
        vp = SimpleNamespace(window=SimpleNamespace(screen=SimpleNamespace(areas=[stale, ready])),
                             editors=SimpleNamespace(settings=SimpleNamespace()))
        namespace['find_main_view'](vp)
        self.assertIs(vp.area, ready)
        vp.window.screen.areas = []
        namespace['find_main_view'](vp)
        self.assertIsNone(vp.area)
        self.assertIsNone(vp.space)
        self.assertIsNone(vp.editors.settings.area)

    @staticmethod
    def modifier(kind, **kwargs):
        class Modifier(dict):
            pass
        item = Modifier()
        item.name, item.type, item.show_viewport, item.show_render = kind, kind, True, True
        for key, value in kwargs.items():
            setattr(item, key, value)
        return item

    def test_nodes_socket_values_truncate_and_ignore_noninputs(self):
        ns = kernel()
        obj = ns['bpy'].context.scene.objects[0]
        sockets = [SimpleNamespace(name='Values', identifier='Socket_1', socket_type='NodeSocketVector',
                                   item_type='SOCKET', in_out='INPUT', default_value=[0, 0, 0]),
                   SimpleNamespace(name='Output', item_type='SOCKET', in_out='OUTPUT')]
        modifier = self.modifier('NODES', node_group=SimpleNamespace(name='Grid', interface=SimpleNamespace(items_tree=sockets)))
        modifier.get = Mock(side_effect=AssertionError('modifier.get must not be used for node inputs'))
        sockets[0].default_value = list(range(100000))
        obj.modifiers = [modifier]
        item = ns['_query']({'kind': 'nodes', 'ids': ['Cube']})['objects'][0]
        inputs = item['geometryNodes'][0]['inputs']
        self.assertEqual(len(inputs), 1)
        self.assertEqual(inputs[0]['value'], list(range(8)))
        self.assertEqual(inputs[0]['type'], 'NodeSocketVector')
        self.assertTrue(inputs[0]['truncated'])
        self.assertEqual(item['geometryNodes'][0]['nodeInputSource'], 'interface-default')
        self.assertEqual(item['geometryNodes'][0]['nodeInputFallbackReason'], 'AttributeError')
        modifier.get.assert_not_called()
        self.assertTrue(item['nodesTruncated'])
        sockets[:] = [SimpleNamespace(name=str(i), identifier=str(i), in_out='INPUT', default_value=0) for i in range(70)]
        item = ns['_query']({'kind': 'nodes', 'ids': ['Cube']})['objects'][0]
        self.assertEqual(len(item['geometryNodes'][0]['inputs']), 64)
        self.assertTrue(item['nodesTruncated'])
        modifier.node_group = None
        item = ns['_query']({'kind': 'nodes', 'ids': ['Cube']})['objects'][0]
        self.assertIsNone(item['geometryNodes'][0]['nodeGroupName'])
        self.assertEqual(item['geometryNodes'][0]['inputs'], [])
        json.dumps(item, allow_nan=False)

    def test_nodes_pointer_value_is_summarized_without_leaking_object(self):
        ns = kernel()
        obj = ns['bpy'].context.scene.objects[0]
        sockets = [SimpleNamespace(name='Instance Collection', identifier='Socket_0',
                                   socket_type='NodeSocketCollection', item_type='SOCKET', in_out='INPUT')]
        modifier = self.modifier('NODES', node_group=SimpleNamespace(name='Scatter', interface=SimpleNamespace(items_tree=sockets)))
        modifier.get = Mock(side_effect=AssertionError('modifier.get must not be used for node inputs'))
        target = SimpleNamespace(name='Assets')
        socket_value = SimpleNamespace(value=target,
                                       bl_rna=SimpleNamespace(properties={'value': SimpleNamespace(type='POINTER')}))
        resolved_paths = []
        modifier.properties = SimpleNamespace(inputs=SimpleNamespace(
            path_resolve=lambda identifier: (resolved_paths.append(identifier), socket_value)[1]))
        obj.modifiers = [modifier]
        item = ns['_query']({'kind': 'nodes', 'ids': ['Cube']})['objects'][0]
        self.assertEqual(resolved_paths, ['Socket_0'])
        self.assertEqual(item['geometryNodes'][0]['inputs'][0]['value'],
                         {'kind': 'pointer', 'identifier': 'Assets'})
        modifier.get.assert_not_called()
        json.dumps(item, allow_nan=False)

    def test_nodes_geometry_value_without_rna_value_is_marked(self):
        ns = kernel()
        obj = ns['bpy'].context.scene.objects[0]
        sockets = [SimpleNamespace(name='Geometry', identifier='Socket_0',
                                   socket_type='NodeSocketGeometry', item_type='SOCKET', in_out='INPUT')]
        modifier = self.modifier('NODES', node_group=SimpleNamespace(name='Grid', interface=SimpleNamespace(items_tree=sockets)))
        modifier.get = Mock(side_effect=AssertionError('modifier.get must not be used for node inputs'))
        socket_value = SimpleNamespace(bl_rna=SimpleNamespace(properties={}))
        modifier.properties = SimpleNamespace(inputs=SimpleNamespace(path_resolve=lambda identifier: socket_value))
        obj.modifiers = [modifier]
        item = ns['_query']({'kind': 'nodes', 'ids': ['Cube']})['objects'][0]
        inputs = item['geometryNodes'][0]['inputs']
        self.assertEqual(len(inputs), 1)
        self.assertEqual(inputs[0]['name'], 'Geometry')
        self.assertEqual(inputs[0]['value'], {'kind': 'geometry'})
        self.assertFalse(inputs[0]['truncated'])
        modifier.get.assert_not_called()
        json.dumps(item, allow_nan=False)

    def test_material_truth_missing_images_links_and_smooth_ratio(self):
        ns = kernel()
        obj = ns['bpy'].context.scene.objects[0]
        def socket(name, value):
            return SimpleNamespace(identifier=name, default_value=value, is_linked=False)
        shader = SimpleNamespace(name='Principled', bl_idname='ShaderNodeBsdfPrincipled', inputs=[
            socket('Base Color', [0.2, 0.3, 0.4, 1]), socket('Roughness', 0.4), socket('Metallic', 0.8)])
        image = SimpleNamespace(name='Packed', filepath='', packed_file=object())
        texture = SimpleNamespace(name='Image', bl_idname='ShaderNodeTexImage', inputs=[], image=image)
        empty = SimpleNamespace(name='Empty image', bl_idname='ShaderNodeTexImage', inputs=[], image=None)
        output = SimpleNamespace(name='Output', bl_idname='ShaderNodeOutputMaterial', inputs=[])
        def link(a, b):
            return SimpleNamespace(from_node=a, to_node=b, from_socket=socket('Color', 0), to_socket=socket('Surface', 0))
        class Material(dict):
            pass
        material = Material()
        material.name, material.use_nodes = 'Wood', True
        material.node_tree = SimpleNamespace(nodes=[shader, texture, empty, output], links=[link(texture, shader), link(shader, output)])
        obj.material_slots = [SimpleNamespace(material=material), SimpleNamespace(material=None)]
        obj.data.polygons = [SimpleNamespace(vertices=[], use_smooth=True), SimpleNamespace(vertices=[], use_smooth=False)]
        item = ns['_query']({'kind': 'material', 'ids': ['Cube']})['objects'][0]
        self.assertEqual(item['smoothRatio'], 0.5)
        self.assertEqual(item['smoothRatioMethod'], 'face-count')
        self.assertEqual(item['materialSlotCount'], 2)
        self.assertEqual(item['emptyMaterialSlotCount'], 1)
        self.assertFalse(item['materialSlots'][1]['hasMaterial'])
        self.assertFalse(item['principledPresent'])
        info = item['materialSlots'][0]
        self.assertEqual(info['principled']['baseColorLinear'], [0.2, 0.3, 0.4])
        self.assertEqual(info['principled']['roughness'], 0.4)
        self.assertEqual(info['nodeCount'], 4)
        self.assertTrue(info['principledConnected'])
        self.assertTrue(info['imageTextures'][0]['imageExists'])
        self.assertTrue(info['imageTextures'][0]['connectedToPrincipled'])
        self.assertTrue(info['imageTextures'][0]['connectedToOutput'])
        self.assertFalse(info['imageTextures'][1]['imageExists'])
        self.assertIsNone(info['imageTextures'][1]['imageDatablockName'])
        image.packed_file, image.filepath = None, '//missing.png'
        ns['bpy'].path = SimpleNamespace(abspath=lambda path, library=None: '/definitely-missing-v6-texture.png')
        self.assertFalse(ns['_material_info'](material)['imageTextures'][0]['imageExists'])
        material.node_tree.links = []
        self.assertFalse(ns['_material_info'](material)['principledConnected'])
        material.node_tree.nodes = [empty] * 300
        info = ns['_material_info'](material)
        self.assertEqual(len(info['nodes']), 256)
        self.assertTrue(info['truncated'])
        self.assertFalse(info['principledPresent'])

    def test_physics_positive_missing_cache_and_truncation(self):
        ns = kernel()
        obj = ns['bpy'].context.scene.objects[0]
        obj.rigid_body = SimpleNamespace(type='ACTIVE', mass=2.5, collision_shape='CONVEX_HULL')
        cache = SimpleNamespace(frame_start=2, frame_end=40, is_baked=True)
        ns['bpy'].context.scene.rigidbody_world = SimpleNamespace(point_cache=cache)
        obj.modifiers = [self.modifier('CLOTH', settings=SimpleNamespace(mass=0.7), point_cache=cache), self.modifier('COLLISION')]
        item = ns['_query']({'kind': 'physics', 'ids': ['Cube']})['objects'][0]
        rigid, cloth, collision = item['physics']
        self.assertEqual((rigid['type'], rigid['mass'], rigid['collisionShape']), ('RIGID_BODY', 2.5, 'CONVEX_HULL'))
        self.assertEqual((cloth['frameStart'], cloth['frameEnd'], cloth['isBaked']), (2, 40, True))
        self.assertIsNone(collision['isBaked'])
        self.assertIsNone(collision['mass'])
        obj.rigid_body = None
        obj.modifiers = [self.modifier('COLLISION') for _ in range(70)]
        item = ns['_query']({'kind': 'physics', 'ids': ['Cube']})['objects'][0]
        self.assertEqual(len(item['physics']), 64)
        self.assertTrue(item['physicsTruncated'])
        self.assertEqual(ns['_query']({'kind': 'physics', 'ids': ['Managed']})['objects'][0]['physics'], [])
        json.dumps(item, allow_nan=False)

    def test_animation_timeline_keyframes_layered_action_and_missing_data(self):
        ns = kernel()
        scene = ns['bpy'].context.scene
        scene.frame_current, scene.frame_start, scene.frame_end = 4, 1, 20
        scene.render = SimpleNamespace(fps=30, fps_base=1.25)
        obj = scene.objects[0]
        obj.animation_data = SimpleNamespace(action=SimpleNamespace(name='Move', fcurves=[SimpleNamespace(keyframe_points=[1, 2, 3])]))
        obj.pose = SimpleNamespace(bones=[SimpleNamespace(constraints=[1, 2])])
        result = ns['_query']({'kind': 'animation'})
        self.assertEqual((result['frameCurrent'], result['frameStart'], result['frameEnd'], result['fps']), (4, 1, 20, 24))
        self.assertEqual(result['objects'][0]['keyframeCount'], 3)
        self.assertEqual(result['objects'][0]['actionName'], 'Move')
        self.assertEqual(result['objects'][0]['boneConstraintsCount'], 2)
        self.assertIsNone(result['objects'][1]['actionName'])
        self.assertEqual(result['objects'][1]['keyframeCount'], 0)
        self.assertNotIn('animationSamples', result['objects'][0])
        bag = SimpleNamespace(fcurves=[SimpleNamespace(keyframe_points=[1, 2])])
        obj.animation_data = SimpleNamespace(action_slot=object(), action=SimpleNamespace(name='Layered', layers=[
            SimpleNamespace(strips=[SimpleNamespace(channelbag=lambda slot: bag)])]))
        self.assertEqual(ns['_animation_info'](obj)['keyframeCount'], 2)
        scene.render = SimpleNamespace()
        self.assertIsNone(ns['_query']({'kind': 'animation'})['fps'])

    def test_animation_samples_clamp_restore_and_filter(self):
        ns = kernel()
        scene = ns['bpy'].context.scene
        scene.frame_current, scene.frame_subframe, scene.frame_start, scene.frame_end = 4, 0.25, 1, 20
        calls = []
        def frame_set(frame, subframe=0):
            calls.append((frame, subframe))
            scene.frame_current, scene.frame_subframe = frame, subframe
        scene.frame_set = frame_set
        ns['bpy'].context.evaluated_depsgraph_get = lambda: None
        obj = scene.objects[0]
        obj.evaluated_get = lambda graph: SimpleNamespace(matrix_world=SimpleNamespace(
            translation=[scene.frame_current, 0, 0], to_quaternion=lambda: [1, 0, 0, 0]))
        result = ns['_query']({'kind': 'animation', 'ids': ['Cube'], 'sampleFrames': [-10, 10, 100]})
        self.assertEqual(result['sampleFramesApplied'], [1, 10, 20])
        self.assertTrue(result['sampleFramesClamped'])
        samples = result['objects'][0]['animationSamples']
        self.assertEqual([s['worldLocation'][0] for s in samples], [1, 10, 20])
        self.assertEqual(samples[0]['rotationWxyz'], [1, 0, 0, 0])
        self.assertEqual((scene.frame_current, scene.frame_subframe), (4, 0.25))
        obj.evaluated_get = Mock(side_effect=RuntimeError('sample failed'))
        with self.assertRaisesRegex(RuntimeError, 'sample failed'):
            ns['_query']({'kind': 'animation', 'ids': ['Cube'], 'sampleFrames': [1]})
        self.assertEqual(calls[-1], (4, 0.25))
        for frames in ([], [True], [1.5], [1] * 33, '1'):
            with self.subTest(frames=frames), self.assertRaises(ValueError):
                ns['_query']({'kind': 'animation', 'sampleFrames': frames})

    def test_new_kinds_pagination_fields_and_old_kinds(self):
        ns = kernel()
        for obj in ns['bpy'].context.scene.objects:
            obj.find_armature = lambda: None
        for kind in ('scene', 'object', 'mesh', 'material', 'modifier', 'uv', 'rig', 'full', 'nodes', 'animation', 'physics'):
            first = ns['_query']({'kind': kind, 'limit': 1, 'fields': ['name']})
            self.assertLessEqual(len(first['objects']), 1)
            for item in first['objects']:
                self.assertEqual(set(item), {'name'})
            if kind in ('nodes', 'animation', 'physics'):
                self.assertEqual(first['nextCursor'], '1')
                second = ns['_query']({'kind': kind, 'limit': 1, 'cursor': '1', 'fields': ['missing']})
                self.assertEqual(second['objects'], [{}])
                self.assertFalse(second['truncated'])
        for payload in ({'fields': 'name'}, {'limit': 1001}, {'sampleFrames': [1]}, {'kind': 'unknown'}):
            with self.assertRaises(ValueError):
                ns['_query'](payload)

    def test_query_truncation_does_not_hide_material_audit_mutations(self):
        ns = kernel()
        class Material(dict):
            pass
        material = Material()
        material.name, material.use_nodes = 'Audit', True
        nodes = [SimpleNamespace(name=str(i), bl_idname='ShaderNodeValue', inputs=[
            SimpleNamespace(identifier='Value', default_value=list(range(10)))]) for i in range(260)]
        material.node_tree = SimpleNamespace(nodes=nodes, links=[])
        before = json.dumps(ns['_material_fingerprint'](material), sort_keys=True)
        visible = ns['_material_info'](material)
        fingerprint = visible.pop('materialFingerprint')
        self.assertEqual(len(fingerprint), 64)
        self.assertTrue(visible['truncated'])
        nodes[-1].inputs[0].default_value[-1] = 999
        changed = ns['_material_info'](material)
        self.assertNotEqual(fingerprint, changed.pop('materialFingerprint'))
        self.assertEqual(visible, changed)
        self.assertNotEqual(before, json.dumps(ns['_material_fingerprint'](material), sort_keys=True))
        before = json.dumps(ns['_material_fingerprint'](material), sort_keys=True)
        nodes[0].inputs[0].default_value[-1] = 888
        changed = ns['_material_info'](material)
        changed.pop('materialFingerprint')
        self.assertEqual(visible, changed)
        self.assertNotEqual(before, json.dumps(ns['_material_fingerprint'](material), sort_keys=True))

    def test_query_aggregate_output_limit(self):
        ns = kernel()
        ns['_object_info'] = lambda obj, evaluated=False: {'name': obj.name, 'large': 'x' * (5 * 1024 * 1024)}
        with self.assertRaises(ns['CommandError']) as error:
            ns['_query']({'kind': 'nodes'})
        self.assertEqual(error.exception.code, 'OUTPUT_LIMIT')
        self.assertEqual(ns['_query']({'kind': 'nodes', 'fields': ['name']})['objects'], [{'name': 'Cube'}, {'name': 'Managed'}])

    def test_relations_expose_envelope_uncertainty_and_use_mesh_support_evidence(self):
        ns = kernel()
        def item(name, low, high):
            return {'name': name, 'bboxWorld': {'min': low, 'max': high}}
        floor = item('floor', [0, 0, 0], [2, 2, 1])
        part = item('part', [0.5, 0.5, 1], [1, 1, 2])

        # The narrow-phase seam represents evaluated-mesh contact for a normal
        # base/part joint; the other direction is not a vertical support candidate.
        mesh_contact = Mock(return_value=True)
        ns['_support_mesh_raycast'] = mesh_contact
        result = ns['_relations']([floor, part])
        self.assertTrue(result['support']['part|floor'])
        self.assertFalse(result['support']['floor|part'])
        mesh_contact.assert_called_once_with(part, floor)
        self.assertEqual(result['evidence'], {
            'method': 'world-aabb+evaluated-mesh-bvh-raycast@0.005m', 'toleranceM': 0.005})
        self.assertIn('envelope-only', result['limitations'][0])
        self.assertIn('±0.002m', result['limitations'][1])
        self.assertIn('downward rays only', result['limitations'][1])

        # Identical broad-phase bounds over an empty cavity cannot be promoted
        # to support when the evaluated mesh ray reports no supporting surface.
        mesh_cavity_miss = Mock(return_value=False)
        ns['_support_mesh_raycast'] = mesh_cavity_miss
        result = ns['_relations']([floor, part])
        self.assertFalse(result['support']['part|floor'])
        mesh_cavity_miss.assert_called_once_with(part, floor)

        part['bboxWorld']['min'][2] = 1.1
        self.assertFalse(ns['_relations']([floor, part])['support']['part|floor'])
        outer = item('outer', [-1, -1, -1], [3, 3, 3])
        result = ns['_relations']([outer, part])
        self.assertTrue(result['contains']['outer|part'])
        self.assertFalse(result['contains']['part|outer'])
        bad = item('bad', [math.nan, 0, 0], [1, 1, 1])
        missing = ns['_relations']([outer, bad])
        self.assertEqual(missing['support'], {})
        self.assertIn('insufficient-bounds-evidence', missing['limitations'])


class V6AssetTests(unittest.TestCase):
    @staticmethod
    def png():
        import base64
        return base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aElkAAAAASUVORK5CYII=')

    @staticmethod
    def fixture():
        ns = kernel()
        available = ['sRGB', 'Non-Color', 'Linear Rec.709']
        class Colorspace:
            def __init__(self):
                self._name = 'sRGB'
                self.bl_rna = SimpleNamespace(properties={'name': SimpleNamespace(
                    enum_items=[SimpleNamespace(identifier=name) for name in available])})
            @property
            def name(self):
                return self._name
            @name.setter
            def name(self, value):
                if value not in available:
                    raise TypeError('enum not found in ' + repr(tuple(available)))
                self._name = value
        class Image:
            size, channels = [1, 1], 4
            def __init__(self):
                self._name = 'fixture'
                self.colorspace_settings = Colorspace()
            @property
            def name(self):
                return self._name
            @name.setter
            def name(self, value):
                self._name = value + '.001' if value == 'occupied' else value
        class Images(list):
            def __init__(self):
                super().__init__()
                self.calls = []
            def load(self, path, check_existing=False):
                self.calls.append((path, check_existing))
                self.append(Image())
                return self[-1]
        images = Images()
        ns['bpy'].data.images = images
        runtime = ns['AgentRuntime'](SimpleNamespace(project_path='must-not-authorize.blend'))
        return ns, runtime, images

    def test_load_asset_png_success_exact_raw_hash_and_unique_name(self):
        ns, runtime, images = self.fixture()
        data = self.png()
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'DSH_BLENDER_WORKSPACE_ROOT': directory}):
            (Path(directory) / 'texture.png').write_bytes(data)
            result = runtime._asset({'action': 'loadAsset', 'assetKind': 'image', 'path': 'texture.png',
                                     'colorspace': 'Non-Color', 'name': 'occupied'})
            self.assertEqual(result, {'loaded': True, 'datablockName': 'occupied.001', 'width': 1, 'height': 1,
                'channels': 4, 'colorspace': 'Non-Color', 'sha256': hashlib.sha256(data).hexdigest(),
                'bytes': len(data), 'sourceExt': '.png', 'assetKind': 'image'})
            self.assertTrue(images.calls[0][1])
            self.assertEqual(Path(images.calls[0][0]).read_bytes(), data)
            json.dumps(result, allow_nan=False)

    def test_load_asset_missing_root_fails_closed(self):
        ns, runtime, images = self.fixture()
        with patch.dict('os.environ', {'DSH_BLENDER_WORKSPACE_ROOT': ''}):
            with self.assertRaises(ns['CommandError']) as error:
                runtime._asset({'action': 'loadAsset', 'assetKind': 'image', 'path': 'texture.png'})
        self.assertEqual(error.exception.code, 'ASSET_WORKSPACE_UNBOUND')
        self.assertEqual(images.calls, [])

    def test_load_asset_real_path_escapes_rejected(self):
        ns, runtime, images = self.fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'workspace'
            root.mkdir()
            outside = Path(directory) / 'outside.png'
            outside.write_bytes(self.png())
            with patch.dict('os.environ', {'DSH_BLENDER_WORKSPACE_ROOT': str(root)}):
                for candidate in ('../outside.png', str(outside), 'nested/../../outside.png'):
                    with self.subTest(path=candidate), self.assertRaises(ns['CommandError']) as error:
                        runtime._asset({'action': 'loadAsset', 'assetKind': 'image', 'path': candidate})
                    self.assertEqual(error.exception.code, 'ASSET_PATH_ESCAPE')
        self.assertEqual(images.calls, [])

    def test_load_asset_real_symlink_escape_rejected(self):
        ns, runtime, images = self.fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'workspace'
            root.mkdir()
            outside = Path(directory) / 'outside.png'
            outside.write_bytes(self.png())
            link = root / 'linked.png'
            try:
                link.symlink_to(outside)
            except OSError as error:
                self.skipTest('host does not permit symlink creation: ' + str(error))
            with patch.dict('os.environ', {'DSH_BLENDER_WORKSPACE_ROOT': str(root)}):
                with self.assertRaises(ns['CommandError']) as error:
                    runtime._asset({'action': 'loadAsset', 'assetKind': 'image', 'path': str(link)})
                self.assertEqual(error.exception.code, 'ASSET_PATH_ESCAPE')
        self.assertEqual(images.calls, [])

    def test_load_asset_real_magic_and_kind_mismatch_rejected(self):
        ns, runtime, images = self.fixture()
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'DSH_BLENDER_WORKSPACE_ROOT': directory}):
            bad = Path(directory) / 'wrong.png'
            bad.write_bytes(bytes.fromhex('ffd8ff') + b'JPEG disguised as PNG')
            good = Path(directory) / 'valid.png'
            good.write_bytes(self.png())
            for name, kind, code in (('wrong.png', 'image', 'ASSET_MAGIC_MISMATCH'),
                                     ('valid.png', 'hdri', 'ASSET_TYPE_MISMATCH')):
                with self.subTest(code=code), self.assertRaises(ns['CommandError']) as error:
                    runtime._asset({'action': 'loadAsset', 'assetKind': kind, 'path': name})
                self.assertEqual(error.exception.code, code)
        self.assertEqual(images.calls, [])

    def test_load_asset_oversize_rejected_before_blender_load(self):
        ns, runtime, images = self.fixture()
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'DSH_BLENDER_WORKSPACE_ROOT': directory}):
            path = Path(directory) / 'large.png'
            with path.open('wb') as stream:
                stream.write(self.png())
                stream.truncate(64 * 1024 * 1024 + 1)
            with self.assertRaises(ns['CommandError']) as error:
                runtime._asset({'action': 'loadAsset', 'assetKind': 'image', 'path': 'large.png'})
            self.assertEqual(error.exception.code, 'ASSET_TOO_LARGE')
            self.assertEqual(error.exception.details['maxBytes'], 64 * 1024 * 1024)
        self.assertEqual(images.calls, [])

    def test_load_asset_invalid_colorspace_cleans_up_and_lists_available_names(self):
        ns, runtime, images = self.fixture()
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'DSH_BLENDER_WORKSPACE_ROOT': directory}):
            (Path(directory) / 'valid.png').write_bytes(self.png())
            with self.assertRaises(ns['CommandError']) as error:
                runtime._asset({'action': 'loadAsset', 'assetKind': 'image', 'path': 'valid.png', 'colorspace': 'invalid'})
            self.assertEqual(error.exception.code, 'ASSET_COLORSPACE_INVALID')
            self.assertEqual(error.exception.details['availableNames'], ['sRGB', 'Non-Color', 'Linear Rec.709'])
            self.assertEqual(len(images), 0)

    def test_load_asset_extension_magic_matrix_and_hdri_default(self):
        ns, runtime, images = self.fixture()
        fixtures = {'.jpg': bytes.fromhex('ffd8ff'), '.jpeg': bytes.fromhex('ffd8ff'),
                    '.webp': b'RIFF' + bytes(4) + b'WEBP', '.exr': bytes.fromhex('762f3101'), '.hdr': b'#?RGBE'}
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'DSH_BLENDER_WORKSPACE_ROOT': directory}):
            for extension, header in fixtures.items():
                path = Path(directory) / ('fixture' + extension)
                path.write_bytes(header)
                kind = 'hdri' if extension in ('.exr', '.hdr') else 'image'
                result = runtime._asset({'action': 'loadAsset', 'assetKind': kind, 'path': str(path.resolve())})
                self.assertEqual(result['sourceExt'], extension)
                self.assertEqual(result['colorspace'], 'Linear Rec.709' if kind == 'hdri' else 'sRGB')
                self.assertEqual(result['sha256'], hashlib.sha256(header).hexdigest())


if __name__ == '__main__':
    unittest.main(verbosity=2)
