"""Closed Blender main-thread command surface used by viewport.py."""
import bpy
import math
import array
import hashlib
import json
from pathlib import Path
from mathutils import Quaternion, Vector, Euler
import builtins
import importlib
import sys
import inspect
import time
import uuid

try:
    from ast_sandbox import check_script, SandboxError
except ImportError:
    check_script = None
    SandboxError = None
try:
    import dsh_blender_kit as kit
except ImportError:
    kit = None

COMMAND_OPS = {'hello', 'scene.query', 'scene.apply', 'project.save', 'project.lifecycle',
               'asset.io', 'view.get', 'view.set', 'view.preset', 'view.focus',
               'script.exec', 'control.checkpoint', 'control.rollback', 'control.state', 'control.status', 'render.still'}
MACRO_OPS = {'modifier.ensure', 'modifier.apply', 'uv.unwrap', 'material.preset',
             'light.ensure', 'camera.ensure', 'sculpt.stroke', 'paint.image_stroke'}

SUPPORTED_OPS = {
    'collection.ensure', 'object.ensure', 'object.parent', 'object.transform',
    'mesh.primitive', 'object.remove', 'material.ensure', 'material.assign',
}


def _fail(message):
    raise ValueError(message)


def _exact(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        _fail('invalid fields')


def _identifier(value, *prefixes):
    if not isinstance(value, str) or len(value) > 64 or not any(value.startswith(prefix) for prefix in prefixes):
        _fail('invalid stable id')
    suffix = value.split('_', 1)[1]
    if not suffix or not all(c.isascii() and (c.isalnum() or c == '_') for c in suffix):
        _fail('invalid stable id')
    return value


def _managed(item, scene_id):
    if item.get('dsh.managed_by') != 'dsh-agent' or item.get('dsh.scene_id') != scene_id:
        _fail('object is not managed by this scene')


def _find_object(scene_id, stable_id):
    matches = [item for item in bpy.data.objects if item.get('dsh.stable_id') == stable_id]
    if len(matches) > 1:
        _fail('duplicate stable id')
    if matches and (matches[0].get('dsh.managed_by') != 'dsh-agent' or matches[0].get('dsh.scene_id') != scene_id):
        _fail('stable id is owned by another object or scene')
    return matches[0] if matches else None


def _collection(scene_id):
    collection = bpy.data.collections.get('DSH::' + scene_id)
    if collection is None:
        collection = bpy.data.collections.new('DSH::' + scene_id)
        bpy.context.scene.collection.children.link(collection)
    if collection.get('dsh.managed_by') not in (None, 'dsh-agent') or collection.get('dsh.scene_id') not in (None, scene_id):
        _fail('managed collection collision')
    collection['dsh.managed_by'], collection['dsh.scene_id'] = 'dsh-agent', scene_id
    return collection


def _content_hash(item):
    """Digest the managed local geometry, transform, hierarchy and material bindings."""
    mesh = item.data if item.type == 'MESH' else None
    content = {
        'version': 1, 'type': item.type, 'name': item.name,
        'stableId': item.get('dsh.stable_id'), 'sceneId': item.get('dsh.scene_id'),
        'parentId': item.parent.get('dsh.stable_id') if item.parent else None,
        'matrixBasis': [list(row) for row in item.matrix_basis],
        'vertices': [list(vertex.co) for vertex in mesh.vertices] if mesh else [],
        'edges': [list(edge.vertices) for edge in mesh.edges] if mesh else [],
        'faces': [{'vertices': list(face.vertices), 'materialIndex': face.material_index} for face in mesh.polygons] if mesh else [],
        'materials': [material.name if material else None for material in mesh.materials] if mesh else [],
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def _stamp_content_hash(item):
    digest = _content_hash(item)
    item['dsh.content_hash'] = digest
    return digest


def _material_socket(node, identifier):
    # Node/socket display names are localized; identifiers are stable in Blender 5.3.
    socket = next((s for s in node.inputs if s.identifier == identifier), None)
    if socket is None:
        _fail(f'no input identifier {identifier!r} on {node.bl_idname}; '
              f'found identifiers: {[s.identifier for s in node.inputs]!r}')
    return socket


def _op(op_id, args):
    if op_id in ('modifier.ensure', 'modifier.apply', 'uv.unwrap', 'material.preset', 'light.ensure', 'camera.ensure',
                 'sculpt.stroke', 'paint.image_stroke'):
        return _macro(op_id, args)
    if op_id == 'mesh.primitive' and isinstance(args.get('shape'), dict) and args['shape'].get('kind') in ('sphere', 'icosphere', 'cone', 'torus', 'plane', 'grid'):
        return _primitive(args)
    allowed = {'collection.ensure', 'object.ensure', 'object.parent', 'object.transform', 'mesh.primitive',
               'object.remove', 'material.ensure', 'material.assign'}
    if op_id not in allowed:
        _fail('unsupported operation')
    scene_id = _identifier(args.get('sceneId'), 'scn_')
    if op_id == 'collection.ensure':
        _exact(args, ('sceneId',))
        return {'collection': _collection(scene_id).name}
    if op_id == 'object.ensure':
        _exact(args, ('sceneId', 'stableId', 'label', 'kind'))
        stable_id = _identifier(args['stableId'], 'obj_', 'part_')
        if args['kind'] not in {'empty', 'mesh'} or not isinstance(args['label'], str) or not args['label']:
            _fail('invalid object.ensure arguments')
        item = _find_object(scene_id, stable_id)
        if item is not None and item.type != ('MESH' if args['kind'] == 'mesh' else 'EMPTY'):
            _fail('managed object type mismatch')
        if item is None:
            data = bpy.data.meshes.new(stable_id) if args['kind'] == 'mesh' else None
            item = bpy.data.objects.new(args['label'], data)
            _collection(scene_id).objects.link(item)
        item.name = args['label']
        item['dsh.managed_by'], item['dsh.scene_id'], item['dsh.stable_id'] = 'dsh-agent', scene_id, stable_id
        return {'stableId': stable_id, 'name': item.name, 'contentHash': _stamp_content_hash(item)}
    if op_id == 'object.parent':
        _exact(args, ('sceneId', 'childId', 'parentId'))
        child_id = _identifier(args['childId'], 'obj_', 'part_')
        child = _find_object(scene_id, child_id)
        if child is None:
            _fail('child not found')
        parent_id = args['parentId']
        parent = None if parent_id is None else _find_object(scene_id, _identifier(parent_id, 'obj_', 'part_'))
        if parent_id is not None and parent is None:
            _fail('parent not found')
        cursor = parent
        while cursor is not None:
            if cursor == child:
                _fail('parent cycle')
            cursor = cursor.parent
        child.parent = parent
        child.matrix_parent_inverse.identity()
        return {'childId': child_id, 'parentId': parent_id, 'contentHash': _stamp_content_hash(child)}
    if op_id == 'object.transform':
        _exact(args, ('sceneId', 'stableId', 'translation', 'rotation', 'scale'))
        stable_id = _identifier(args['stableId'], 'obj_', 'part_')
        item = _find_object(scene_id, stable_id)
        translation, rotation, scale = args['translation'], args['rotation'], args['scale']
        if item is None or not all(isinstance(v, list) and len(v) == n for v, n in ((translation, 3), (rotation, 4), (scale, 3))):
            _fail('invalid transform target')
        values = translation + rotation + scale
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values) or any(v <= 0 for v in scale):
            _fail('invalid transform values')
        if abs(sum(v*v for v in rotation) - 1) > 1e-4:
            _fail('rotation must be a unit quaternion')
        item.location = translation
        item.rotation_mode = 'QUATERNION'
        item.rotation_quaternion = rotation
        item.scale = scale
        return {'stableId': stable_id, 'contentHash': _stamp_content_hash(item)}
    if op_id == 'mesh.primitive':
        _exact(args, ('sceneId', 'stableId', 'shape'))
        stable_id, shape = _identifier(args['stableId'], 'part_'), args['shape']
        if not isinstance(shape, dict) or shape.get('kind') not in ('box', 'cylinder', 'frustum'):
            _fail('unsupported primitive')
        kind = shape['kind']
        if kind == 'box':
            _exact(shape, ('kind', 'size'))
            size = shape['size']
            if not isinstance(size, list) or len(size) != 3 or not all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in size):
                _fail('invalid box size')
            vertices = [(x*size[0]/2, y*size[1]/2, z*size[2]/2) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
            faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        else:
            _exact(shape, ('kind', 'radius', 'height') if kind == 'cylinder' else ('kind', 'bottomRadius', 'topRadius', 'height'), ('segments',))
            segments = shape.get('segments', 32)
            bottom = shape['radius'] if kind == 'cylinder' else shape['bottomRadius']
            top, height = (bottom if kind == 'cylinder' else shape['topRadius']), shape['height']
            if isinstance(segments, bool) or not isinstance(segments, int) or not 3 <= segments <= 256:
                _fail('invalid primitive segments')
            _number(height, 0, math.inf, exclusive_low=True)
            for radius in (bottom, top):
                _number(radius, 0, math.inf, exclusive_low=kind == 'cylinder')
            vertices = [(radius*math.cos(2*math.pi*i/segments), radius*math.sin(2*math.pi*i/segments), z)
                        for radius, z in ((bottom, -height/2), (top, height/2)) for i in range(segments)]
            faces = [tuple(reversed(range(segments))), tuple(range(segments, 2*segments))]
            faces += [(i, (i+1) % segments, (i+1) % segments + segments, i + segments) for i in range(segments)]
        mesh = bpy.data.meshes.new(stable_id)
        mesh.from_pydata(vertices, [], faces)
        item = _find_object(scene_id, stable_id)
        if item is not None and item.type != 'MESH':
            bpy.data.meshes.remove(mesh)
            _fail('managed object type mismatch')
        if item is None:
            item = bpy.data.objects.new(stable_id, mesh)
            _collection(scene_id).objects.link(item)
        else:
            old_mesh = item.data
            item.data = mesh
            if old_mesh.users == 0:
                bpy.data.meshes.remove(old_mesh)
        item['dsh.managed_by'], item['dsh.scene_id'], item['dsh.stable_id'] = 'dsh-agent', scene_id, stable_id
        return {'stableId': stable_id, 'vertices': len(mesh.vertices), 'faces': len(mesh.polygons),
                'degenerate': not mesh.vertices or kind == 'frustum' and bottom == top == 0,
                'contentHash': _stamp_content_hash(item)}
    if op_id == 'object.remove':
        _exact(args, ('sceneId', 'stableId', 'expectedManagedHash', 'cascadeIds'))
        stable_id = _identifier(args['stableId'], 'obj_', 'part_')
        item = _find_object(scene_id, stable_id)
        cascade = args['cascadeIds']
        if (item is None or not isinstance(args['expectedManagedHash'], str)
                or not args['expectedManagedHash'] or item.get('dsh.content_hash') != args['expectedManagedHash']
                or _content_hash(item) != args['expectedManagedHash']
                or not isinstance(cascade, list) or len(set(cascade)) != len(cascade)):
            _fail('invalid remove request or managed hash mismatch')
        children = list(item.children_recursive)
        if {child.get('dsh.stable_id') for child in children} != set(cascade):
            _fail('cascade ids do not match current children')
        targets = [item] + children
        for target in targets:
            _managed(target, scene_id)
        for target in reversed(targets):
            bpy.data.objects.remove(target, do_unlink=True)
        return {'removedIds': [stable_id] + cascade}
    if op_id == 'material.ensure':
        _exact(args, ('sceneId', 'stableId', 'label'), ('roughness', 'metallic', 'opacity', 'baseColorLinear'))
        stable_id = _identifier(args['stableId'], 'mat_')
        material = next((m for m in bpy.data.materials if m.get('dsh.scene_id') == scene_id and m.get('dsh.stable_id') == stable_id and m.get('dsh.managed_by') == 'dsh-agent'), None)
        if material is None:
            material = bpy.data.materials.new(args['label'])
        material['dsh.managed_by'], material['dsh.scene_id'], material['dsh.stable_id'] = 'dsh-agent', scene_id, stable_id
        material.use_nodes = True
        nodes = material.node_tree.nodes
        shader = next((n for n in nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled'), None)
        if shader is None:
            _fail(f'no ShaderNodeBsdfPrincipled node; found types: {[n.bl_idname for n in nodes]!r}')
        for key, identifier in (('roughness', 'Roughness'), ('metallic', 'Metallic'), ('opacity', 'Alpha')):
            if key in args:
                value = args[key]
                if not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
                    _fail('invalid material value')
                _material_socket(shader, identifier).default_value = value
        if 'baseColorLinear' in args:
            color = args['baseColorLinear']
            if not isinstance(color, list) or len(color) != 3 or not all(isinstance(v, (int, float)) and math.isfinite(v) and 0 <= v <= 1 for v in color):
                _fail('invalid material color')
            _material_socket(shader, 'Base Color').default_value = (*color, 1)
        return {'stableId': stable_id, 'name': material.name}
    if op_id == 'material.assign':
        _exact(args, ('sceneId', 'targetStableId', 'materialId', 'slot'))
        target_id, material_id, slot = args['targetStableId'], _identifier(args['materialId'], 'mat_'), args['slot']
        target = _find_object(scene_id, _identifier(target_id, 'part_'))
        material = next((m for m in bpy.data.materials if m.get('dsh.managed_by') == 'dsh-agent' and m.get('dsh.scene_id') == scene_id and m.get('dsh.stable_id') == material_id), None)
        if target is None or target.type != 'MESH' or material is None or not isinstance(slot, int) or not 0 <= slot <= 63:
            _fail('invalid material assignment')
        while len(target.data.materials) <= slot:
            target.data.materials.append(None)
        target.data.materials[slot] = material
        return {'targetStableId': target_id, 'materialId': material_id, 'slot': slot, 'contentHash': _stamp_content_hash(target)}
    _fail('unsupported operation')


class CommandError(ValueError):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code, self.details = code, details


def _number(value, low=-math.inf, high=math.inf, exclusive_low=False):
    # Infinity denotes an absent Schema bound, never an accepted numeric value.
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
            or not low <= value <= high or exclusive_low and value == low):
        _fail('invalid numeric parameter')
    return value


def _vector(value, length):
    if not isinstance(value, (list, tuple)) or len(value) != length:
        _fail('invalid vector')
    for number in value:
        _number(number)
    if length == 4 and abs(sum(v*v for v in value) - 1) > 1e-4:
        _fail('rotation must be a unit quaternion')
    return value


def _resolve(selector):
    if not isinstance(selector, str) or not selector:
        _fail('invalid object selector')
    matches = [obj for obj in bpy.context.scene.objects if obj.name == selector or obj.get('dsh.stable_id') == selector]
    if len(matches) != 1:
        _fail('object selector must match exactly one scene object: ' + selector)
    return matches[0]


def _bbox(obj):
    if kit is not None:
        return kit.qa.world_bbox(obj)
    corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    # Cameras/lights/empties have no geometry bounds; use their world origin.
    if obj.type not in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'VOLUME', 'LATTICE', 'ARMATURE'}:
        corners = [obj.matrix_world.translation]
    return _bounds(corners)


def _bounds(points):
    points = list(points)
    if not points:
        return None
    low = [min(p[i] for p in points) for i in range(3)]
    high = [max(p[i] for p in points) for i in range(3)]
    return {'min': low, 'max': high, 'center': [(a+b)/2 for a, b in zip(low, high)],
            'dimensions': [b-a for a, b in zip(low, high)]}


def _plain(value):
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if hasattr(value, 'to_list'):
        return value.to_list()
    if hasattr(value, 'name'):
        return value.name
    try:
        return list(value)
    except TypeError:
        return str(value)


MODIFIER_PARAMS = {
    'SUBSURF': {'levels', 'render_levels', 'subdivision_type'},
    'BEVEL': {'width', 'segments', 'limit_method', 'angle_limit', 'affect'},
    'MIRROR': {'use_axis', 'use_clip', 'use_mirror_merge', 'merge_threshold', 'mirror_object'},
    'SOLIDIFY': {'thickness', 'offset', 'use_even_offset', 'use_rim'},
    'ARRAY': {'count', 'use_relative_offset', 'relative_offset_displace', 'use_constant_offset', 'constant_offset_displace'},
    'BOOLEAN': {'operation', 'solver', 'object'},
    'SHRINKWRAP': {'target', 'wrap_method', 'wrap_mode', 'offset'},
    'WEIGHTED_NORMAL': {'weight', 'keep_sharp', 'mode', 'thresh'},
}


def _modifier_info(modifier):
    return {'name': modifier.name, 'type': modifier.type, 'showViewport': modifier.show_viewport,
            'showRender': modifier.show_render,
            'paramsSummary': {key: _plain(getattr(modifier, key)) for key in MODIFIER_PARAMS.get(modifier.type, ()) if hasattr(modifier, key)}}


def _value_summary(value, depth=0):
    """JSON-safe socket readback, bounded independently of RNA array size."""
    if value is None or isinstance(value, (bool, int)):
        return value, False
    if isinstance(value, float):
        return (value, False) if math.isfinite(value) else (None, True)
    if isinstance(value, str):
        return value[:512], len(value) > 512
    if hasattr(value, 'name'):
        return str(value.name)[:512], False
    if depth >= 4:
        return None, True
    try:
        iterator = iter(value)
    except TypeError:
        return None, True
    result, truncated = [], False
    for index, item in enumerate(iterator):
        if index == 8:
            truncated = True
            break
        summary, cut = _value_summary(item, depth + 1)
        result.append(summary)
        truncated = truncated or cut
    return result, truncated


def _image_exists(image):
    if image is None:
        return False
    if getattr(image, 'packed_file', None) or len(getattr(image, 'packed_files', ())):
        return True
    if getattr(image, 'source', None) in {'GENERATED', 'VIEWER'}:
        return bool(getattr(image, 'has_data', False))
    path = getattr(image, 'filepath', '')
    if not path:
        return False
    try:
        return Path(bpy.path.abspath(path, library=getattr(image, 'library', None))).is_file()
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def _material_fingerprint(material):
    """Complete audit data: query truncation must never hide a script mutation."""
    if material is None:
        return None
    tree = getattr(material, 'node_tree', None)
    return {'name': material.name, 'useNodes': getattr(material, 'use_nodes', False),
            'nodeCount': len(tree.nodes) if tree else 0, 'linkCount': len(tree.links) if tree else 0,
            'nodes': [{'name': node.name, 'type': node.bl_idname,
                       'inputs': {socket.identifier: _plain(socket.default_value) for socket in node.inputs if hasattr(socket, 'default_value')},
                       'image': getattr(getattr(node, 'image', None), 'name', None),
                       'file': getattr(getattr(node, 'image', None), 'filepath', None)} for node in tree.nodes] if tree else [],
            'links': [{'from': link.from_node.name, 'fromSocket': link.from_socket.identifier,
                       'to': link.to_node.name, 'toSocket': link.to_socket.identifier} for link in tree.links] if tree else []}


def _material_info(material):
    if material is None:
        return None
    result = {'name': material.name, 'stableId': material.get('dsh.stable_id'), 'principled': {},
              'textures': [], 'imageTextures': [], 'nodes': [], 'links': [],
              'nodeCount': 0, 'principledPresent': False, 'principledConnected': False, 'truncated': False,
              'materialFingerprint': hashlib.sha256(json.dumps(_material_fingerprint(material), sort_keys=True,
                  separators=(',', ':')).encode('utf-8')).hexdigest()}
    tree = getattr(material, 'node_tree', None)
    if not getattr(material, 'use_nodes', False) or tree is None:
        return result
    result['nodeCount'] = len(tree.nodes)
    nodes, links = [], []
    for index, node in enumerate(tree.nodes):
        if index >= 256:
            result['truncated'] = True
            break
        nodes.append(node)
    for index, link in enumerate(tree.links):
        if index >= 512:
            result['truncated'] = True
            break
        if getattr(link, 'is_valid', True) and not getattr(link, 'is_muted', False):
            links.append(link)
    def connected(start, target_type):
        pending, visited = [start], set()
        while pending:
            node = pending.pop()
            if id(node) in visited:
                continue
            visited.add(id(node))
            if node is not start and node.bl_idname == target_type:
                if target_type != 'ShaderNodeOutputMaterial' or getattr(node, 'is_active_output', True):
                    return True
            pending.extend(link.to_node for link in links if link.from_node == node)
        return None if result['truncated'] else False
    for node in nodes:
        inputs = {}
        for index, socket in enumerate(node.inputs):
            if index >= 64:
                result['truncated'] = True
                break
            if hasattr(socket, 'default_value'):
                value, cut = _value_summary(socket.default_value)
                inputs[socket.identifier] = value
                result['truncated'] |= cut
            if node.bl_idname == 'ShaderNodeBsdfPrincipled':
                result['principledPresent'] = True
                if socket.identifier in {'Base Color', 'Metallic', 'Roughness', 'IOR', 'Alpha', 'Transmission Weight', 'Coat Weight', 'Subsurface Weight', 'Emission Color', 'Emission Strength'}:
                    value, cut = _value_summary(getattr(socket, 'default_value', None))
                    result['principled'][socket.identifier] = {'value': value, 'linked': bool(getattr(socket, 'is_linked', False))}
                    result['truncated'] |= cut
                    alias = {'Base Color': 'baseColorLinear', 'Metallic': 'metallic', 'Roughness': 'roughness'}.get(socket.identifier)
                    if alias:
                        result['principled'][alias] = value[:3] if alias == 'baseColorLinear' and isinstance(value, list) else value
        result['nodes'].append({'name': node.name, 'type': node.bl_idname, 'inputs': inputs})
        if node.bl_idname == 'ShaderNodeBsdfPrincipled':
            connected_output = connected(node, 'ShaderNodeOutputMaterial')
            if connected_output is True or result['principledConnected'] is not True:
                result['principledConnected'] = connected_output
        if node.bl_idname == 'ShaderNodeTexImage':
            image = getattr(node, 'image', None)
            result['imageTextures'].append({'nodeName': node.name,
                'imageDatablockName': image.name if image is not None else None,
                'imageExists': _image_exists(image),
                'connectedToPrincipled': connected(node, 'ShaderNodeBsdfPrincipled'),
                'connectedToOutput': connected(node, 'ShaderNodeOutputMaterial')})
            if image is not None:
                result['textures'].append({'name': image.name, 'file': getattr(image, 'filepath', '')})
    result['links'] = [{'from': link.from_node.name, 'fromSocket': link.from_socket.identifier,
                        'to': link.to_node.name, 'toSocket': link.to_socket.identifier} for link in links]
    return result


def _geometry_node_input_summary(modifier, socket):
    """Read a Geometry Nodes interface value without leaking Blender ID objects."""
    identifier = getattr(socket, 'identifier', '')
    try:
        socket_value = modifier.properties.inputs.path_resolve(identifier)
    except Exception as error:
        # Pre-RNA-interface Blender versions expose only the interface default.
        # In particular, do not probe modifier.get(): Blender 5.3 modifiers no
        # longer implement IDProperties and that method raises there.
        summary, truncated = _value_summary(getattr(socket, 'default_value', None))
        return summary, truncated, False, type(error).__name__

    properties = getattr(getattr(socket_value, 'bl_rna', None), 'properties', None)
    try:
        value_property = properties.get('value') if properties is not None else None
    except Exception:
        value_property = None
    if value_property is None:
        # Geometry sockets have no scalar value property.
        return {'kind': 'geometry'}, False, True, None

    try:
        value = socket_value.value
    except AttributeError:
        return {'kind': 'geometry'}, False, True, None
    property_type = getattr(value_property, 'type', None)
    if property_type == 'POINTER':
        # RNA pointers (e.g. Collection/Object) are represented only by their
        # target name; never pass the bpy object to _value_summary or JSON.
        try:
            target_name = getattr(value, 'name', None) if value is not None else None
        except (AttributeError, ReferenceError, RuntimeError, TypeError):
            target_name = None
        if not isinstance(target_name, str):
            target_name = None
        target_name, truncated = _value_summary(target_name)
        return {'kind': 'pointer', 'identifier': target_name}, truncated, True, None

    # Scalar RNA values and bounded vector/array values share the existing
    # summary limits for long strings and large arrays.
    summary, truncated = _value_summary(value)
    return summary, truncated, True, None


def _geometry_nodes_info(obj):
    result, truncated = [], False
    for modifier in getattr(obj, 'modifiers', ()):
        if modifier.type != 'NODES':
            continue
        if len(result) >= 64:
            truncated = True
            break
        group = getattr(modifier, 'node_group', None)
        record = {'name': modifier.name, 'nodeGroupName': group.name if group is not None else None,
                  'inputs': [], 'truncated': False}
        interface = getattr(getattr(group, 'interface', None), 'items_tree', None)
        sockets = interface if interface is not None else getattr(group, 'inputs', ())
        used_rna, fallback_reason = False, None
        for socket in sockets:
            if getattr(socket, 'item_type', 'SOCKET') != 'SOCKET' or getattr(socket, 'in_out', 'INPUT') != 'INPUT':
                continue
            if len(record['inputs']) >= 64:
                record['truncated'] = True
                break
            identifier = getattr(socket, 'identifier', '')
            summary, cut, resolved, reason = _geometry_node_input_summary(modifier, socket)
            used_rna |= resolved
            if not resolved and fallback_reason is None:
                fallback_reason = reason
            record['inputs'].append({'name': socket.name, 'identifier': identifier,
                'type': getattr(socket, 'socket_type', getattr(socket, 'bl_socket_idname', getattr(socket, 'type', None))),
                'value': summary, 'truncated': cut})
            record['truncated'] |= cut
        if fallback_reason is not None:
            record['nodeInputSource'] = 'mixed' if used_rna else 'interface-default'
            record['nodeInputFallbackReason'] = fallback_reason
        result.append(record)
        truncated |= record['truncated']
    return {'geometryNodes': result, 'nodesTruncated': truncated}


def _animation_info(obj):
    animation = getattr(obj, 'animation_data', None)
    action = getattr(animation, 'action', None)
    curves = getattr(action, 'fcurves', None)
    # Blender 4.4+ layered Actions store curves in slot-specific channelbags.
    if curves is None:
        curves = []
        slot = getattr(animation, 'action_slot', None)
        for layer in getattr(action, 'layers', ()):
            for strip in getattr(layer, 'strips', ()):
                if slot is not None and hasattr(strip, 'channelbag'):
                    bag = strip.channelbag(slot)
                    curves.extend(getattr(bag, 'fcurves', ()))
    return {'actionName': action.name if action is not None else None,
            'keyframeCount': sum(len(curve.keyframe_points) for curve in curves),
            'boneConstraintsCount': sum(len(bone.constraints) for bone in getattr(getattr(obj, 'pose', None), 'bones', ()))}


def _physics_info(obj):
    result = []
    def cache_info(cache):
        return {'frameStart': getattr(cache, 'frame_start', None), 'frameEnd': getattr(cache, 'frame_end', None),
                'isBaked': getattr(cache, 'is_baked', None)}
    body = getattr(obj, 'rigid_body', None)
    if body is not None:
        cache = getattr(getattr(bpy.context.scene, 'rigidbody_world', None), 'point_cache', None)
        result.append({'type': 'RIGID_BODY', 'bodyType': getattr(body, 'type', None),
                       'mass': getattr(body, 'mass', None), 'collisionShape': getattr(body, 'collision_shape', None),
                       **cache_info(cache)})
    truncated = False
    for modifier in getattr(obj, 'modifiers', ()):
        if modifier.type not in {'COLLISION', 'CLOTH'}:
            continue
        if len(result) >= 64:
            truncated = True
            break
        settings = getattr(modifier, 'settings', None)
        result.append({'type': modifier.type, 'name': modifier.name,
                       'mass': getattr(settings, 'mass', None), 'collisionShape': None,
                       **cache_info(getattr(modifier, 'point_cache', None))})
    return {'physics': result, 'physicsTruncated': truncated}


def _animation_samples(objects, frames):
    scene = bpy.context.scene
    current, subframe = scene.frame_current, getattr(scene, 'frame_subframe', 0.0)
    result = [[] for _ in objects]
    try:
        for frame in frames:
            scene.frame_set(frame)
            bpy.context.view_layer.update()
            graph = bpy.context.evaluated_depsgraph_get()
            for index, obj in enumerate(objects):
                evaluated = obj.evaluated_get(graph)
                matrix = evaluated.matrix_world
                record = {'frame': frame, 'worldLocation': list(matrix.translation),
                          'rotationWxyz': list(matrix.to_quaternion()), 'bones': [], 'truncated': False}
                for bone_index, bone in enumerate(getattr(getattr(evaluated, 'pose', None), 'bones', ())):
                    if bone_index >= 64:
                        record['truncated'] = True
                        break
                    bone_matrix = matrix @ bone.matrix
                    record['bones'].append({'name': bone.name, 'worldLocation': list(bone_matrix.translation),
                                            'rotationWxyz': list(bone_matrix.to_quaternion())})
                result[index].append(record)
    finally:
        scene.frame_set(current, subframe=subframe)
        bpy.context.view_layer.update()
    return result


def _mesh_stats(mesh):
    mesh.calc_loop_triangles()
    parent = list(range(len(mesh.vertices)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    edge_faces = {tuple(sorted(edge.vertices)): [] for edge in mesh.edges}
    for edge in mesh.edges:
        a, b = edge.vertices
        parent[root(a)] = root(b)
    for face in mesh.polygons:
        indices = list(face.vertices)
        for a, b in zip(indices, indices[1:] + indices[:1]):
            edge_faces.setdefault(tuple(sorted((a, b))), []).append(a < b)
    non_manifold = sum(len(faces) != 2 for faces in edge_faces.values())
    inconsistent = any(len(faces) == 2 and faces[0] == faces[1] for faces in edge_faces.values())
    # Signed volume detects inward closed components. Open surfaces have no absolute inside/outside.
    volumes = {}
    for tri in mesh.loop_triangles:
        a, b, c = (mesh.vertices[i].co for i in tri.vertices)
        key = root(tri.vertices[0])
        volumes[key] = volumes.get(key, 0) + a.dot(b.cross(c)) / 6
    flipped = inconsistent or any(volume < -1e-10 for volume in volumes.values()) if not non_manifold else (True if inconsistent else None)
    return {'vertices': len(mesh.vertices), 'edges': len(mesh.edges), 'faces': len(mesh.polygons),
            'smoothRatio': (sum(bool(getattr(face, 'use_smooth', False)) for face in mesh.polygons) / len(mesh.polygons)
                            if len(mesh.polygons) else None), 'smoothRatioMethod': 'face-count',
            'triangles': len(mesh.loop_triangles), 'nonManifoldEdges': non_manifold,
            'looseParts': len({root(i) for i in range(len(parent))}), 'hasNormalsFlipped': flipped}


def _rig_info(obj):
    armatures = [modifier.object for modifier in obj.modifiers if modifier.type == 'ARMATURE' and modifier.object]
    groups = list(getattr(obj, 'vertex_groups', ()))
    deform_names = {bone.name for armature in armatures for bone in armature.data.bones if bone.use_deform}
    group_indices = {group.index for group in groups if not armatures or group.name in deform_names}
    sums = [sum(group.weight for group in getattr(vertex, 'groups', ()) if group.group in group_indices) for vertex in obj.data.vertices]
    return {'armatures': [armature.name for armature in armatures],
            'vertexGroups': [{'name': group.name, 'index': group.index} for group in groups],
            'unweightedVertices': sum(total < 1e-8 for total in sums),
            'maxWeightNormalizationDeviation': max((abs(total - 1) for total in sums), default=0)}


def _object_info(obj, evaluated=False):
    modifier_stack = [_modifier_info(modifier) for modifier in obj.modifiers]
    result = {'name': obj.name, 'stableId': obj.get('dsh.stable_id'),
              'managedBy': 'dsh-agent' if obj.get('dsh.managed_by') == 'dsh-agent' else 'external',
              'type': obj.type, 'parentName': obj.parent.name if obj.parent else None,
              'parentId': obj.parent.get('dsh.stable_id') if obj.parent else None,
              'collection': [collection.name for collection in obj.users_collection],
              'location': list(obj.location), 'rotationWxyz': list(obj.rotation_quaternion if obj.rotation_mode == 'QUATERNION' else obj.rotation_axis_angle if obj.rotation_mode == 'AXIS_ANGLE' else obj.rotation_euler.to_quaternion()),
              'scale': list(obj.scale), 'bboxWorld': _bbox(obj),
              'modifierStack': modifier_stack, 'modifiers': modifier_stack,
              'materialSlots': [_material_info(slot.material) for slot in obj.material_slots],
              'uvLayers': [], 'activeUvLayer': None}
    if obj.rotation_mode == 'AXIS_ANGLE':
        angle, x, y, z = obj.rotation_axis_angle
        result['rotationWxyz'] = list(Quaternion((x, y, z), angle))
    if obj.type == 'MESH':
        result['rig'] = _rig_info(obj)
        if evaluated:
            # The modifier stack lives on the original datablock; the evaluated object only carries the
            # resulting geometry, so to_mesh() must be asked for the evaluated form explicitly.
            source = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
            mesh = source.to_mesh()
        else:
            source, mesh = obj, obj.data
        try:
            result.update(_mesh_stats(mesh))
            result['bboxWorld'] = _bbox(source)
            result['uvLayers'] = [layer.name for layer in mesh.uv_layers]
            result['activeUvLayer'] = mesh.uv_layers.active.name if mesh.uv_layers.active else None
        finally:
            if evaluated:
                source.to_mesh_clear()
    if obj.type == 'ARMATURE':
        result['bones'] = [{'name': bone.name, 'parent': bone.parent.name if bone.parent else None} for bone in obj.data.bones]
    return result


def _support_mesh_raycast(supported_item, supporter_item, tolerance=0.005):
    """Check bounded world-space contact between evaluated mesh surfaces."""
    supported_id = supported_item.get('stableId') or supported_item.get('name')
    supporter_id = supporter_item.get('stableId') or supporter_item.get('name')
    # Offline relation extraction (no bpy) cannot run the narrow phase. Report the
    # conservative broad-phase answer instead of raising into the caller.
    if 'bpy' not in globals():
        return None
    objects = list(bpy.context.scene.objects)

    def find_object(identifier):
        matches = [obj for obj in objects if obj.name == identifier or obj.get('dsh.stable_id') == identifier]
        return matches[0] if len(matches) == 1 else None

    supported_obj, supporter_obj = find_object(supported_id), find_object(supporter_id)
    if (supported_obj is None or supporter_obj is None or
            supported_obj.type != 'MESH' or supporter_obj.type != 'MESH'):
        return False

    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    depsgraph = bpy.context.evaluated_depsgraph_get()

    def world_bvh(obj):
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            if not mesh.vertices or not mesh.polygons:
                return None
            matrix = evaluated.matrix_world
            vertices = [matrix @ vertex.co for vertex in mesh.vertices]
            polygons = [tuple(poly.vertices) for poly in mesh.polygons if len(poly.vertices) >= 3]
            return BVHTree.FromPolygons(vertices, polygons, all_triangles=False, epsilon=0.0) if polygons else None
        finally:
            evaluated.to_mesh_clear()

    part_bvh, base_bvh = world_bvh(supported_obj), world_bvh(supporter_obj)
    if part_bvh is None or base_bvh is None:
        return False
    part_bounds, base_bounds = supported_item.get('bboxWorld', {}), supporter_item.get('bboxWorld', {})
    low, part_high = part_bounds.get('min'), part_bounds.get('max')
    base_low, base_high = base_bounds.get('min'), base_bounds.get('max')
    if any(not isinstance(v, (list, tuple)) or len(v) != 3 for v in (low, part_high, base_low, base_high)):
        return False
    x0, x1 = max(low[0], base_low[0]), min(part_high[0], base_high[0])
    y0, y1 = max(low[1], base_low[1]), min(part_high[1], base_high[1])
    if x1 < x0 or y1 < y0:
        return False

    for ix in range(5):
        x = (x0 + x1) / 2 if x0 == x1 else x0 + (x1 - x0) * ix / 4
        for iy in range(5):
            y = (y0 + y1) / 2 if y0 == y1 else y0 + (y1 - y0) * iy / 4
            nearest = part_bvh.find_nearest(Vector((x, y, low[2])), tolerance)
            if not nearest or nearest[0] is None or nearest[3] is None or nearest[3] > tolerance:
                continue
            surface = nearest[0]
            if abs(surface.z - low[2]) > tolerance:
                continue
            origin = surface + Vector((0.0, 0.0, tolerance))
            hit = base_bvh.ray_cast(origin, Vector((0.0, 0.0, -1.0)), tolerance * 2.0)
            if hit and hit[0] is not None and abs(hit[0].z - surface.z) <= tolerance:
                return True
    return False


def _relations(items):
    """Pairwise world-AABB evidence, in metres; touching faces do not overlap.

    Bounds come from _object_info/_bbox, including the requested evaluated mesh.
    Missing/invalid bounds and ambiguous pair identifiers produce no evidence.
    """
    result = {'noOverlap': {}, 'contact': {}, 'clearance': {}, 'support': {}, 'contains': {},
              'evidence': {'method': 'world-aabb+evaluated-mesh-bvh-raycast@0.005m', 'toleranceM': 0.005},
              'limitations': ['envelope-only: AABB containment is envelope containment, not mesh containment; contact, clearance, noOverlap and contains remain world-AABB relations',
                              'support: vertical AABB candidate uses ±0.002m; narrow phase samples a 5x5 grid on the supported lower surface with downward rays only; lateral support is not detected']}
    candidates = []
    identifiers = [item.get('stableId') or item.get('name') for item in items]
    items_by_id = dict(zip(identifiers, items))
    for item, identifier in zip(items, identifiers):
        bounds = item.get('bboxWorld')
        if not isinstance(identifier, str) or '|' in identifier or identifiers.count(identifier) != 1 or not isinstance(bounds, dict):
            continue
        low, high = bounds.get('min'), bounds.get('max')
        if not isinstance(low, (list, tuple)) or not isinstance(high, (list, tuple)) or len(low) != 3 or len(high) != 3:
            continue
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (*low, *high)) or any(a > b for a, b in zip(low, high)):
            continue
        center = [(a+b)/2 for a, b in zip(low, high)]
        radius = math.sqrt(sum((b-a)**2 for a, b in zip(low, high))) / 2
        candidates.append((identifier, low, high, center, radius))
    if len(candidates) < 2:
        # Empty maps carry unknown evidence, never a synthetic relation.
        result['limitations'].append('insufficient-bounds-evidence')
        return result
    for index, (name_a, low_a, high_a, center_a, radius_a) in enumerate(candidates):
        for name_b, low_b, high_b, center_b, radius_b in candidates[index+1:]:
            key = '|'.join(sorted((name_a, name_b)))
            # Conservative sphere rejection avoids overlap/contact narrow-phase work for far pairs.
            far = sum((a-b)**2 for a, b in zip(center_a, center_b)) > (radius_a + radius_b + 0.002)**2
            gaps = [max(low_a[i] - high_b[i], low_b[i] - high_a[i]) for i in range(3)]
            distance = math.sqrt(sum(max(0, gap)**2 for gap in gaps))
            result['clearance'][key] = distance
            result['noOverlap'][key] = far or any(gap >= 0 for gap in gaps)
            # Require proximity in all axes and a nearby boundary; deep penetration is not contact.
            result['contact'][key] = not far and distance <= 0.002 and max(gaps) >= -0.002
            for supported, supporter, low, high, base_low, base_high in (
                    (name_a, name_b, low_a, high_a, low_b, high_b),
                    (name_b, name_a, low_b, high_b, low_a, high_a)):
                directed = supported + '|' + supporter
                footprint = all(min(high[i], base_high[i]) - max(low[i], base_low[i]) > 0 for i in (0, 1))
                candidate = (footprint and low[2] >= base_low[2]
                             and (abs(low[2] - base_high[2]) <= 0.002 or all(gap <= 0.002 for gap in gaps)))
                # A broad-phase candidate is always classified; no hit on the
                # evaluated supporter mesh means there is no demonstrated support.
                result['support'][directed] = _support_mesh_raycast(items_by_id[supported], items_by_id[supporter]) if candidate else False
                result['contains'][supporter + '|' + supported] = all(
                    base_low[i] - 0.002 <= low[i] and high[i] <= base_high[i] + 0.002 for i in range(3))
    return result


def _bvh_intersections(pairs):
    """Independent directed BVH pair evidence; A is the body reference and B the garment."""
    if not pairs:
        return []
    result = []
    objects = list(bpy.context.scene.objects)
    for pair in pairs:
        mesh_a_id, mesh_b_id = pair['meshA'], pair['meshB']
        matches_a = [obj for obj in objects if obj.name == mesh_a_id or obj.get('dsh.stable_id') == mesh_a_id]
        matches_b = [obj for obj in objects if obj.name == mesh_b_id or obj.get('dsh.stable_id') == mesh_b_id]
        evidence = {'meshA': mesh_a_id, 'meshB': mesh_b_id}
        if len(matches_a) != 1 or len(matches_b) != 1:
            evidence.update(available=False, reason='BVH subject/reference object is missing or ambiguous.')
            result.append(evidence)
            continue
        mesh_a, mesh_b = matches_a[0], matches_b[0]
        if mesh_a.type != 'MESH' or mesh_b.type != 'MESH':
            evidence.update(available=False, reason='BVH subject/reference must both be mesh objects.')
            result.append(evidence)
            continue
        if kit is None or not hasattr(kit, 'qa') or not hasattr(kit.qa, 'bvh_intersection_report'):
            evidence.update(available=False, reason='BVH QA capability is unavailable.')
            result.append(evidence)
            continue
        try:
            report = kit.qa.bvh_intersection_report(mesh_a, mesh_b,
                frames=pair.get('frames'), tolerance_mm=pair.get('toleranceMm', 0.0),
                use_evaluated=pair.get('useEvaluated', True),
                max_intersecting_pairs=pair.get('maxIntersectingPairs', 0),
                min_signed_distance_mm=pair.get('minSignedDistanceMm', 0.0),
                max_negative_vertices=pair.get('maxNegativeVertices', 0))
            evidence.update(available=True, meshAName=mesh_a.name, meshBName=mesh_b.name, report=report)
        except Exception as error:
            # Unavailable evaluated geometry or a failed requested frame is not a collision verdict.
            evidence.update(available=False, reason=f'BVH evidence unavailable: {error}')
        result.append(evidence)
    return result


def _query(payload):
    _exact(payload, (), ('ids', 'limit', 'cursor', 'kind', 'evaluated', 'includeUnmanaged', 'relations', 'fields', 'sampleFrames', 'bvhPairs'))
    ids, limit = payload.get('ids'), payload.get('limit', 1000)
    cursor = payload.get('cursor', '0')
    if isinstance(cursor, bool) or not isinstance(cursor, (str, int)) or not str(cursor).isdigit():
        _fail('invalid query cursor')
    offset = int(cursor)
    if offset > 9007199254740991:
        _fail('invalid query cursor')
    if ids is not None and (not isinstance(ids, list) or len(ids) > 1000 or any(not isinstance(i, str) for i in ids)):
        _fail('invalid query ids')
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        _fail('invalid query limit')
    if payload.get('kind', 'scene') not in {'scene', 'object', 'mesh', 'material', 'modifier', 'uv', 'rig', 'full', 'nodes', 'animation', 'physics'}:
        _fail('invalid query kind')
    fields = payload.get('fields')
    if fields is not None and (not isinstance(fields, list) or len(fields) > 128 or any(not isinstance(f, str) or not f for f in fields)):
        _fail('invalid query fields')
    frames = payload.get('sampleFrames')
    if frames is not None and (payload.get('kind') != 'animation' or not isinstance(frames, list)
                              or not 1 <= len(frames) <= 32
                              or any(isinstance(f, bool) or not isinstance(f, int) or abs(f) > 2147483647 for f in frames)):
        _fail('invalid animation sampleFrames')
    for key in ('evaluated', 'includeUnmanaged', 'relations'):
        if key in payload and not isinstance(payload[key], bool):
            _fail('invalid query boolean')
    bvh_pairs = payload.get('bvhPairs', [])
    if not isinstance(bvh_pairs, list) or len(bvh_pairs) > 32:
        _fail('invalid BVH pairs')
    for pair in bvh_pairs:
        _exact(pair, ('meshA', 'meshB'), ('frames', 'toleranceMm', 'useEvaluated', 'maxIntersectingPairs', 'minSignedDistanceMm', 'maxNegativeVertices'))
        if any(not isinstance(pair.get(key), str) or not pair[key] for key in ('meshA', 'meshB')) or pair['meshA'] == pair['meshB']:
            _fail('invalid BVH mesh pair')
        pair_frames = pair.get('frames')
        if pair_frames is not None and (not isinstance(pair_frames, list) or not 1 <= len(pair_frames) <= 250
                or any(isinstance(frame, bool) or not isinstance(frame, int) or abs(frame) > 2147483647 for frame in pair_frames)):
            _fail('invalid BVH frames')
        _number(pair.get('toleranceMm', 0.0), 0)
        if 'useEvaluated' in pair and not isinstance(pair['useEvaluated'], bool):
            _fail('invalid BVH evaluated flag')
        for key in ('maxIntersectingPairs', 'maxNegativeVertices'):
            value = pair.get(key, 0)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                _fail('invalid BVH count threshold')
        _number(pair.get('minSignedDistanceMm', 0.0))
    def _query_kind_matches(obj, kind):
        # kind selects eligible objects; fields remains the public field projection.
        if kind == 'mesh':
            return obj.type == 'MESH'
        if kind == 'material':
            return any(slot.material is not None for slot in obj.material_slots)
        if kind == 'modifier':
            return len(obj.modifiers) > 0
        if kind == 'uv':
            return obj.type == 'MESH' and len(obj.data.uv_layers) > 0
        if kind == 'rig':
            return obj.type == 'ARMATURE' or obj.find_armature() is not None
        return True

    objects = [obj for obj in bpy.context.scene.objects
               if (payload.get('includeUnmanaged', True) or obj.get('dsh.managed_by') == 'dsh-agent')
               and (ids is None or obj.name in ids or obj.get('dsh.stable_id') in ids)
               and _query_kind_matches(obj, payload.get('kind', 'scene'))]
    bpy.context.view_layer.update()
    page = objects[offset:offset + limit]
    result = {'objects': [_object_info(obj, payload.get('evaluated', False)) for obj in page],
              'truncated': offset + len(page) < len(objects), 'total': len(objects),
              'nextCursor': str(offset + len(page)) if offset + len(page) < len(objects) else None}
    kind = payload.get('kind', 'scene')
    for obj, item in zip(page, result['objects']):
        if kind in {'nodes', 'material'}:
            # Preserve the old rich slot records while adding explicit slot identity
            # and empty-slot evidence for verification.
            slots = item.get('materialSlots', [])
            item['materialSlotCount'] = len(slots)
            item['emptyMaterialSlotCount'] = sum(slot is None for slot in slots)
            item['emptySlotCount'] = item['emptyMaterialSlotCount']
            item['materialSlots'] = [dict(slot or {}, index=index,
                materialName=slot['name'] if slot is not None else None, hasMaterial=slot is not None)
                for index, slot in enumerate(slots)]
            item['principledPresent'] = bool(slots) and all(slot is not None and slot.get('principledPresent', False) for slot in slots)
            item.setdefault('smoothRatio', None)
            item.setdefault('smoothRatioMethod', 'face-count')
        if kind == 'nodes':
            item.update(_geometry_nodes_info(obj))
        if kind == 'animation':
            item.update(_animation_info(obj))
        if kind == 'physics':
            item.update(_physics_info(obj))
    if kind == 'animation':
        scene = bpy.context.scene
        render = getattr(scene, 'render', None)
        fps, base = getattr(render, 'fps', None), getattr(render, 'fps_base', None)
        result.update(frameCurrent=getattr(scene, 'frame_current', None), frameStart=getattr(scene, 'frame_start', None),
                      frameEnd=getattr(scene, 'frame_end', None), fps=fps / base if fps is not None and base else None)
        if frames is not None:
            if result['frameStart'] is None or result['frameEnd'] is None or result['frameStart'] > result['frameEnd']:
                raise CommandError('CAPABILITY_UNAVAILABLE', 'animation timeline range is unavailable')
            applied = [max(result['frameStart'], min(result['frameEnd'], frame)) for frame in frames]
            result['sampleFramesApplied'] = applied
            result['sampleFramesClamped'] = applied != frames
            for item, samples in zip(result['objects'], _animation_samples(page, applied)):
                item['animationSamples'] = samples
    if payload.get('relations') and kind in {'scene', 'full'}:
        result['relations'] = _relations(result['objects'])
    if bvh_pairs:
        result['bvhIntersections'] = _bvh_intersections(bvh_pairs)
    if fields:
        result['objects'] = [{field: item[field] for field in fields if field in item} for item in result['objects']]
    if kind in {'nodes', 'animation', 'physics', 'material'}:
        # Deep sockets/graphs are capped locally; also cap aggregate wire output.
        if len(json.dumps(result, allow_nan=False, separators=(',', ':')).encode('utf-8')) > 8 * 1024 * 1024:
            raise CommandError('OUTPUT_LIMIT', 'query exceeds 8 MiB; reduce limit or fields')
    return result


def _preset_rotation(name):
    # Camera local +Z points toward the viewer; local +Y is screen-up.
    angles = {'front': (90, 0, 0), 'back': (90, 0, 180), 'left': (90, 0, -90),
              'right': (90, 0, 90), 'top': (0, 0, 0), 'bottom': (180, 0, 0),
              'iso_3_4': (54.735610317, 0, 45)}
    if name not in angles:
        _fail('invalid view preset')
    return Euler(tuple(math.radians(v) for v in angles[name]), 'XYZ').to_quaternion()


def _primitive(args):
    _exact(args, ('sceneId', 'stableId', 'shape'))
    scene_id, stable_id, shape = _identifier(args['sceneId'], 'scn_'), _identifier(args['stableId'], 'part_'), args['shape']
    kind = shape['kind']
    spec = {
        'sphere': ({'radius'}, {'segments', 'rings'}, 'primitive_uv_sphere_add', {'radius': 'radius', 'segments': 'segments', 'rings': 'ring_count'}),
        'icosphere': ({'radius'}, {'subdivisions'}, 'primitive_ico_sphere_add', {'radius': 'radius', 'subdivisions': 'subdivisions'}),
        'cone': ({'radius1', 'radius2', 'depth'}, {'segments'}, 'primitive_cone_add', {'radius1': 'radius1', 'radius2': 'radius2', 'depth': 'depth', 'segments': 'vertices'}),
        'torus': ({'majorRadius', 'minorRadius'}, {'majorSegments', 'minorSegments'}, 'primitive_torus_add', {'majorRadius': 'major_radius', 'minorRadius': 'minor_radius', 'majorSegments': 'major_segments', 'minorSegments': 'minor_segments'}),
        'plane': ({'size'}, {'segments'}, 'primitive_grid_add', {'size': 'size', 'segments': 'x_subdivisions'}),
        'grid': ({'size', 'xSegments', 'ySegments'}, set(), 'primitive_grid_add', {'size': 'size', 'xSegments': 'x_subdivisions', 'ySegments': 'y_subdivisions'}),
    }
    required, optional, operator, mapping = spec[kind]
    _exact(shape, required | {'kind'}, optional)
    kwargs = {}
    plane_size = None
    if kind in {'plane', 'grid'}:
        value = shape['size']
        if not isinstance(value, list) or len(value) not in (2, 3):
            _fail('plane/grid size must have two or three components')
        for number in value:
            _number(number, 0, math.inf, exclusive_low=True)
        plane_size = value[:2]
    for key, value in shape.items():
        if key == 'kind' or key == 'size' and plane_size:
            continue
        if key in {'segments', 'rings', 'subdivisions', 'majorSegments', 'minorSegments', 'xSegments', 'ySegments'}:
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= (8 if key == 'subdivisions' else 256):
                _fail('invalid primitive subdivisions')
            if key != 'subdivisions' and kind not in {'plane', 'grid'} and value < 3 or kind == 'grid' and value < 2:
                _fail('invalid primitive subdivisions')
        else:
            _number(value, 0, math.inf, exclusive_low=key not in {'radius1', 'radius2'})
        kwargs[mapping[key]] = value
    if plane_size:
        kwargs['size'] = 2
        if kind == 'plane':
            kwargs['x_subdivisions'] = kwargs['y_subdivisions'] = shape.get('segments', 1) + 1
    item = _find_object(scene_id, stable_id)
    if item and item.type != 'MESH':
        _fail('managed object type mismatch')
    # Use the operator only as a mesh factory; preserve existing transforms/parent/selection.
    with _selection():
        factory = getattr(bpy.ops.mesh, operator)
        if 'enter_editmode' in factory.get_rna_type().properties:
            kwargs['enter_editmode'] = False
        _finished(factory(**kwargs, location=(0, 0, 0)), 'mesh primitive')
        created = bpy.context.object
        if plane_size:
            for vertex in created.data.vertices:
                vertex.co.x *= plane_size[0] / 2
                vertex.co.y *= plane_size[1] / 2
        if item is not None:
            old_mesh = item.data
            item.data = created.data
            bpy.data.objects.remove(created, do_unlink=True)
            if old_mesh.users == 0:
                bpy.data.meshes.remove(old_mesh)
        else:
            item = created
            for collection in list(item.users_collection):
                collection.objects.unlink(item)
            _collection(scene_id).objects.link(item)
    item['dsh.managed_by'], item['dsh.scene_id'], item['dsh.stable_id'] = 'dsh-agent', scene_id, stable_id
    return {'stableId': stable_id, 'name': item.name, 'vertices': len(item.data.vertices), 'faces': len(item.data.polygons),
            'degenerate': not item.data.vertices or kind == 'cone' and shape['radius1'] == shape['radius2'] == 0,
            'contentHash': _stamp_content_hash(item)}


class _selection:
    def __init__(self, targets=()):
        self.targets = targets

    def __enter__(self):
        self.selected = list(bpy.context.selected_objects)
        self.active = bpy.context.view_layer.objects.active
        self.mode = self.active.mode if self.active else 'OBJECT'
        if self.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for obj in self.selected:
            obj.select_set(False)
        for obj in self.targets:
            obj.select_set(True)
        if self.targets:
            bpy.context.view_layer.objects.active = self.targets[0]
        return self

    def __exit__(self, *_args):
        if bpy.context.object and bpy.context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for obj in bpy.context.selected_objects:
            obj.select_set(False)
        for obj in self.selected:
            if bpy.context.scene.objects.get(obj.name) == obj:
                obj.select_set(True)
        bpy.context.view_layer.objects.active = self.active
        if self.active and self.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode=self.mode)


def _macro_implementation(op_id, args):
    if op_id.startswith('modifier.'):
        _exact(args, ('target', 'name') if op_id == 'modifier.apply' else ('target', 'name', 'type'), () if op_id == 'modifier.apply' else ('params',))
        if not isinstance(args['name'], str) or not args['name']:
            _fail('invalid modifier name')
        obj = _resolve(args['target'])
        if obj.type != 'MESH':
            _fail('modifier target must be a mesh')
        modifier = obj.modifiers.get(args['name'])
        if op_id == 'modifier.apply':
            if modifier is None or modifier.type not in MODIFIER_PARAMS:
                _fail('unsupported or absent modifier')
            with _selection([obj]):
                _finished(bpy.ops.object.modifier_apply(modifier=modifier.name), 'modifier apply')
            return {'name': obj.name, 'applied': args['name']}
        kind, params = args['type'], args.get('params', {})
        if kind not in MODIFIER_PARAMS or not isinstance(params, dict) or params.keys() - MODIFIER_PARAMS[kind]:
            _fail('invalid modifier parameters')
        if modifier and modifier.type != kind:
            _fail('modifier type mismatch')
        if modifier is None:
            modifier = obj.modifiers.new(args['name'], kind)
        for key, value in params.items():
            if key in {'object', 'target', 'mirror_object'}:
                value = _resolve(value)
            elif key in {'levels', 'render_levels'}:
                if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 12:
                    _fail('invalid subdivision level')
            elif key in {'segments', 'count'}:
                if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= (10000 if key == 'count' else 256):
                    _fail('invalid modifier count')
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                _number(value)
            setattr(modifier, key, value)
        return _modifier_info(modifier)
    _fail('unsupported modifier operation')


def _targets(target):
    if not isinstance(target, dict) or len(target) != 1 or next(iter(target)) not in {'stableId', 'name', 'stableIds'}:
        _fail('invalid target selector')
    key = next(iter(target))
    values = target[key] if key == 'stableIds' else [target[key]]
    if not isinstance(values, list) or not values or any(not isinstance(v, str) or not v for v in values):
        _fail('invalid target selector')
    objects = []
    for value in values:
        candidates = [obj for obj in bpy.context.scene.objects if (obj.name if key == 'name' else obj.get('dsh.stable_id')) == value]
        if len(candidates) != 1:
            _fail('target must resolve uniquely: ' + value)
        objects.append(candidates[0])
    return objects


BRUSH_SCULPT_TYPES = frozenset({
    'DRAW', 'DRAW_SHARP', 'CLAY', 'CLAY_STRIPS', 'CLAY_THUMB', 'LAYER', 'INFLATE', 'BLOB',
    'CREASE', 'SMOOTH', 'PLANE', 'MULTIPLANE_SCRAPE', 'PINCH', 'GRAB', 'ELASTIC_DEFORM',
    'SNAKE_HOOK', 'THUMB', 'POSE', 'NUDGE', 'ROTATE', 'TOPOLOGY', 'BOUNDARY', 'SCENE_PROJECT',
    'CLOTH', 'SIMPLIFY', 'MASK', 'DRAW_FACE_SETS', 'DISPLACEMENT_ERASER', 'DISPLACEMENT_SMEAR',
    'PAINT', 'SMEAR', 'BLUR',
})


def _brush_viewport():
    """Return a real (window, screen, area, region) with a VIEW_3D WINDOW region."""
    manager = getattr(bpy.context, 'window_manager', None)
    context_window = getattr(bpy.context, 'window', None)
    windows = ([context_window] if context_window is not None else []) + [
        window for window in (getattr(manager, 'windows', ()) or ()) if window is not context_window]
    for window in windows:
        screen = getattr(window, 'screen', None)
        for area in getattr(screen, 'areas', ()) or ():
            if getattr(area, 'type', None) != 'VIEW_3D':
                continue
            space = getattr(getattr(area, 'spaces', None), 'active', None)
            if getattr(space, 'region_3d', None) is None:
                continue
            region = next((region for region in area.regions if region.type == 'WINDOW'), None)
            if region is not None:
                return window, screen, area, region
    raise CommandError('CAPABILITY_UNAVAILABLE', 'brush stroke requires a real VIEW_3D window region')


def _brush_points(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 4096:
        _fail('invalid stroke points')
    points = []
    for item in value:
        if (not isinstance(item, (list, tuple)) or len(item) != 2
                or any(isinstance(number, bool) or not isinstance(number, (int, float))
                       or not math.isfinite(number) or not 0 <= number <= 1 for number in item)):
            _fail('invalid stroke point')
        points.append((float(item[0]), float(item[1])))
    return points


def _brush_stroke_elements(points, region, size, dabs=False):
    """Build OperatorStrokeElement dicts from normalized VIEW_3D window points."""
    width = float(getattr(region, 'width', 0) or 0)
    height = float(getattr(region, 'height', 0) or 0)
    if width <= 0 or height <= 0:
        raise CommandError('CAPABILITY_UNAVAILABLE', 'VIEW_3D window region has no measured size')
    elements = []
    for index, (u, v) in enumerate(points):
        mouse = (u * width, v * height)
        common = {'name': 'dsh.stroke', 'mouse': mouse, 'mouse_event': mouse,
                  'location': (0.0, 0.0, 0.0), 'size': float(size), 'pressure': 1.0,
                  'time': float(index), 'x_tilt': 0.0, 'y_tilt': 0.0}
        if dabs:
            elements.append(dict(common, is_start=True))
            elements.append(dict(common, is_start=False, time=float(index) + 0.01))
        else:
            elements.append(dict(common, is_start=index == 0))
    return elements


def _mesh_coordinates(mesh):
    buffer = array.array('f', bytes(12 * len(mesh.vertices)))
    mesh.vertices.foreach_get('co', buffer)
    return buffer


def _image_pixels(image):
    total = int(image.size[0]) * int(image.size[1]) * 4
    buffer = array.array('f', bytes(4 * total))
    image.pixels.foreach_get(buffer)
    return buffer


def _coords_change(before, after):
    if len(before) != len(after):
        raise CommandError('BLENDER_COMMAND_FAILED', 'mesh vertex count changed during the stroke')
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None:
        left = np.frombuffer(before, dtype=np.float32).reshape(-1, 3).astype(np.float64)
        right = np.frombuffer(after, dtype=np.float32).reshape(-1, 3).astype(np.float64)
        distance = np.sqrt(((right - left) ** 2).sum(axis=1))
        return int((distance > 1e-9).sum()), (float(distance.max()) if distance.size else 0.0)
    changed, peak = 0, 0.0
    for i in range(0, len(before), 3):
        dx = after[i] - before[i]
        dy = after[i + 1] - before[i + 1]
        dz = after[i + 2] - before[i + 2]
        distance = math.sqrt(dx * dx + dy * dy + dz * dz)
        if distance > 1e-9:
            changed += 1
        if distance > peak:
            peak = distance
    return changed, peak


def _pixels_change(before, after):
    if len(before) != len(after):
        raise CommandError('BLENDER_COMMAND_FAILED', 'image size changed during the stroke')
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None:
        left = np.frombuffer(before, dtype=np.float32).reshape(-1, 4).astype(np.float64)
        right = np.frombuffer(after, dtype=np.float32).reshape(-1, 4).astype(np.float64)
        delta = np.abs(right - left)
        return int((delta.max(axis=1) > 0.01).sum()), (float(delta.max()) if delta.size else 0.0)
    changed, peak = 0, 0.0
    for i in range(0, len(before), 4):
        delta = max(abs(after[i + c] - before[i + c]) for c in range(4))
        if delta > 0.01:
            changed += 1
        if delta > peak:
            peak = delta
    return changed, peak


def _brush_op(op_id, args):
    if op_id == 'sculpt.stroke':
        _exact(args, ('sceneId', 'target', 'stroke'), ('brush', 'size', 'strength', 'maskVertexGroup'))
        points = _brush_points(args['stroke'])
        brush_type = args.get('brush', 'SMOOTH')
        if not isinstance(brush_type, str) or brush_type not in BRUSH_SCULPT_TYPES:
            _fail('invalid sculpt brush type')
        size = _number(args.get('size', 50), 0, 1000, exclusive_low=True)
        strength = _number(args.get('strength', 0.5), 0, 1)
        group_name = args.get('maskVertexGroup')
        if group_name is not None and (not isinstance(group_name, str) or not group_name):
            _fail('invalid maskVertexGroup')
        targets = _targets(args['target'])
        if any(obj.type != 'MESH' for obj in targets):
            _fail('sculpt target must be a mesh')
        window, screen, area, region = _brush_viewport()
        results = []
        for obj in targets:
            mesh = obj.data
            masked = None
            if group_name is not None:
                group = obj.vertex_groups.get(group_name)
                if group is None:
                    _fail('maskVertexGroup must name an existing vertex group')
                attribute = mesh.attributes.get('.sculpt_mask')
                if attribute is None:
                    attribute = mesh.attributes.new(name='.sculpt_mask', type='FLOAT', domain='POINT')
                masked = 0
                for vertex in mesh.vertices:
                    inside = any(member.group == group.index for member in vertex.groups)
                    attribute.data[vertex.index].value = 0.0 if inside else 1.0
                    if not inside:
                        masked += 1
            before = _mesh_coordinates(mesh)
            with _selection([obj]):
                bpy.ops.object.mode_set(mode='OBJECT')
                undo_boundary = False
                if bpy.ops.ed.undo_push.poll():
                    bpy.ops.ed.undo_push(message='dsh sculpt.stroke')
                    undo_boundary = True
                else:
                    with bpy.context.temp_override(window=window, screen=screen, area=area, region=region):
                        if bpy.ops.ed.undo_push.poll():
                            bpy.ops.ed.undo_push(message='dsh sculpt.stroke')
                            undo_boundary = True
                bpy.ops.object.mode_set(mode='SCULPT')
                settings = bpy.context.tool_settings.sculpt
                brush = settings.brush
                if brush is None:
                    brush = bpy.data.brushes.new('DSH_SculptStroke', mode='SCULPT')
                    settings.brush = brush
                if hasattr(brush, 'sculpt_brush_type'):
                    brush.sculpt_brush_type = brush_type
                brush.size = size
                brush.strength = strength
                if hasattr(brush, 'use_pressure_strength'):
                    brush.use_pressure_strength = False
                for attribute_name in ('use_symmetry_x', 'use_symmetry_y', 'use_symmetry_z'):
                    if hasattr(settings, attribute_name):
                        setattr(settings, attribute_name, False)
                stroke = _brush_stroke_elements(points, region, size)
                viewport_now = [int(getattr(region, 'width', 0)), int(getattr(region, 'height', 0)),
                                int(getattr(region, 'x', 0)), int(getattr(region, 'y', 0))]
                started = time.perf_counter()
                with bpy.context.temp_override(window=window, screen=screen, area=area, region=region,
                                               object=obj, active_object=obj):
                    if not bpy.ops.sculpt.brush_stroke.poll():
                        raise CommandError('CAPABILITY_UNAVAILABLE',
                                           'sculpt.brush_stroke is unavailable in the current VIEW_3D context')
                    result = bpy.ops.sculpt.brush_stroke(stroke=stroke, override_location=True)
                elapsed = (time.perf_counter() - started) * 1000.0
                bpy.ops.object.mode_set(mode='OBJECT')
                bpy.context.view_layer.update()
                update = getattr(bpy.context, 'evaluated_depsgraph_get', None)
                if callable(update):
                    update().update()
            after = _mesh_coordinates(mesh)
            changed, peak = _coords_change(before, after)
            results.append({'object': obj.name, 'operator': 'sculpt.brush_stroke',
                            'result': sorted(str(item) for item in result), 'elapsedMs': round(elapsed, 3),
                            'strokePoints': len(points), 'vertexCount': len(mesh.vertices),
                            'viewportPx': viewport_now[:2], 'viewportOffset': viewport_now[2:],
                            'maskedVertices': masked, 'changedVertices': changed, 'maxDisplacement': peak,
                            'coordsBeforeSha256': hashlib.sha256(before).hexdigest(),
                            'coordsAfterSha256': hashlib.sha256(after).hexdigest(),
                            'undoBoundary': undo_boundary})
        return {'objects': results, 'brush': brush_type}
    if op_id == 'paint.image_stroke':
        _exact(args, ('sceneId', 'target', 'image', 'stroke'), ('color', 'size', 'strength'))
        points = _brush_points(args['stroke'])
        if not isinstance(args['image'], str) or not args['image']:
            _fail('invalid image name')
        image = bpy.data.images.get(args['image'])
        if image is None:
            raise CommandError('SEMANTIC_INVALID', 'image must name a registered bpy image')
        color = args.get('color')
        if color is not None:
            _vector(color, 3)
            for channel in color:
                _number(channel, 0, 1)
        size = _number(args.get('size', 50), 0, 1000, exclusive_low=True)
        strength = _number(args.get('strength', 1), 0, 1)
        targets = _targets(args['target'])
        if any(obj.type != 'MESH' for obj in targets):
            _fail('image paint target must be a mesh')
        window, screen, area, region = _brush_viewport()
        results = []
        for obj in targets:
            before = _image_pixels(image)
            stroke = _brush_stroke_elements(points, region, size, dabs=True)
            with _selection([obj]):
                bpy.ops.object.mode_set(mode='TEXTURE_PAINT')
                settings = bpy.context.scene.tool_settings.image_paint
                settings.canvas = image
                unified = settings.unified_paint_settings
                unified.use_unified_color = False
                if color is not None:
                    unified.color = tuple(float(channel) for channel in color)
                brush = settings.brush
                if brush is None:
                    brush = bpy.data.brushes.new('DSH_ImageStroke', mode='TEXTURE_PAINT')
                    settings.brush = brush
                if color is not None:
                    brush.color = tuple(float(channel) for channel in color)
                    brush.secondary_color = tuple(float(channel) for channel in color)
                brush.strength = strength
                brush.size = size
                if hasattr(brush, 'blend'):
                    brush.blend = 'MIX'
                for attribute_name in ('use_pressure_size', 'use_pressure_strength', 'use_pressure_wet_mix',
                                       'use_pressure_spacing', 'use_pressure_jitter'):
                    if hasattr(brush, attribute_name):
                        setattr(brush, attribute_name, False)
                started = time.perf_counter()
                finished = 0
                result = []
                with bpy.context.temp_override(window=window, screen=screen, area=area, region=region,
                                               object=obj, active_object=obj):
                    if not bpy.ops.paint.image_paint.poll():
                        raise CommandError('CAPABILITY_UNAVAILABLE',
                                           'paint.image_paint is unavailable in the current VIEW_3D context')
                    for index in range(len(points)):
                        result = sorted(str(item) for item in
                                        bpy.ops.paint.image_paint(stroke=stroke[index * 2:index * 2 + 2]))
                        if result == ['FINISHED']:
                            finished += 1
                elapsed = (time.perf_counter() - started) * 1000.0
                bpy.ops.object.mode_set(mode='OBJECT')
            image.update()
            after = _image_pixels(image)
            changed, peak = _pixels_change(before, after)
            results.append({'object': obj.name, 'operator': 'paint.image_paint', 'result': result,
                            'elapsedMs': round(elapsed, 3), 'dabs': len(points), 'finishedDabs': finished,
                            'viewportPx': [int(getattr(region, 'width', 0)), int(getattr(region, 'height', 0))],
                            'image': image.name, 'imageSize': [int(image.size[0]), int(image.size[1])],
                            'changedPixels': changed, 'maxChannelDelta': peak,
                            'pixelsBeforeSha256': hashlib.sha256(before).hexdigest(),
                            'pixelsAfterSha256': hashlib.sha256(after).hexdigest()})
        return {'objects': results, 'image': image.name}
    _fail('unsupported brush operation')


def _macro(op_id, args):
    scene_id = _identifier(args.get('sceneId'), 'scn_')
    if op_id in {'sculpt.stroke', 'paint.image_stroke'}:
        return _brush_op(op_id, args)
    if op_id in {'modifier.ensure', 'modifier.apply'}:
        _exact(args, ('sceneId', 'target', 'modifier') if op_id.endswith('ensure') else ('sceneId', 'target', 'modifierName'), ('index',) if op_id.endswith('ensure') else ())
        targets = _targets(args['target'])
        results = []
        if op_id.endswith('apply'):
            for obj in targets:
                results.append(_macro_implementation(op_id, {'target': obj.name, 'name': args['modifierName']}))
            return {'objects': results}
        modifier = args['modifier']
        _exact(modifier, ('type', 'params'), ('name', 'showViewport', 'showRender'))
        mapping = {
            'SUBSURF': {'levels': 'levels', 'renderLevels': 'render_levels'},
            'BEVEL': {'width': 'width', 'segments': 'segments', 'limitMethod': 'limit_method'},
            'MIRROR': {'useAxisX': None, 'useAxisY': None, 'useAxisZ': None, 'useClipping': 'use_clip'},
            'SOLIDIFY': {'thickness': 'thickness', 'offset': 'offset'},
            'ARRAY': {'count': 'count', 'useRelativeOffset': 'use_relative_offset', 'relativeOffset': 'relative_offset_displace'},
            'BOOLEAN': {'operation': 'operation', 'solver': 'solver', 'objectName': 'object'},
            'SHRINKWRAP': {'targetName': 'target', 'wrapMethod': 'wrap_method', 'offset': 'offset'},
            'WEIGHTED_NORMAL': {'keepSharp': 'keep_sharp', 'weight': 'weight'},
        }
        kind, params = modifier['type'], modifier.get('params', {})
        if kind not in mapping or not isinstance(params, dict) or params.keys() - mapping[kind].keys():
            _fail('invalid modifier parameters')
        for key in ('showViewport', 'showRender'):
            if key in modifier and not isinstance(modifier[key], bool):
                _fail('invalid modifier visibility')
        integer_bounds = {'levels': (0, 12), 'renderLevels': (0, 12), 'segments': (1, 256),
                          'count': (1, 10000), 'weight': (1, 100)}
        enum_values = {'limitMethod': {'NONE', 'ANGLE', 'WEIGHT', 'VGROUP'},
                       'operation': {'INTERSECT', 'UNION', 'DIFFERENCE'},
                       'solver': {'FAST', 'EXACT', 'MANIFOLD'},
                       'wrapMethod': {'NEAREST_SURFACEPOINT', 'PROJECT', 'NEAREST_VERTEX', 'TARGET_PROJECT'}}
        for key, value in params.items():
            if key.startswith('use') or key == 'keepSharp':
                if not isinstance(value, bool):
                    _fail('invalid modifier boolean')
            elif key == 'relativeOffset':
                _vector(value, 3)
            elif key in integer_bounds:
                _number(value, *integer_bounds[key])
                if not isinstance(value, int):
                    _fail('invalid modifier integer')
            elif key in enum_values:
                if value not in enum_values[key]:
                    _fail('invalid modifier enum')
            elif key in {'objectName', 'targetName'}:
                if not isinstance(value, str) or not value:
                    _fail('invalid modifier object selector')
            else:
                _number(value, 0 if key == 'width' else -1 if kind == 'SOLIDIFY' and key == 'offset' else -math.inf,
                        1 if kind == 'SOLIDIFY' and key == 'offset' else math.inf)
        if 'index' in args and (isinstance(args['index'], bool) or not isinstance(args['index'], int) or not 0 <= args['index'] <= 1023):
            _fail('invalid modifier index')
        for obj in targets:
            mapped = {mapping[kind][key]: value for key, value in params.items() if mapping[kind][key]}
            if kind == 'MIRROR':
                existing = obj.modifiers.get(modifier.get('name', kind))
                axes = list(existing.use_axis) if existing else [True, False, False]
                for i, key in enumerate(('useAxisX', 'useAxisY', 'useAxisZ')):
                    if key in params:
                        axes[i] = params[key]
                mapped['use_axis'] = axes
            _macro_implementation(op_id, {'target': obj.name, 'name': modifier.get('name', kind), 'type': kind, 'params': mapped})
            native = obj.modifiers.get(modifier.get('name', kind))
            for key, attr in (('showViewport', 'show_viewport'), ('showRender', 'show_render')):
                if key in modifier:
                    setattr(native, attr, modifier[key])
            if 'index' in args:
                index = min(args['index'], len(obj.modifiers)-1)
                if hasattr(obj.modifiers, 'move'):
                    obj.modifiers.move(list(obj.modifiers).index(native), index)
                else:
                    with _selection([obj]):
                        _finished(bpy.ops.object.modifier_move_to_index(modifier=native.name, index=index), 'modifier reorder')
            results.append(_modifier_info(native))
        return {'objects': results}
    if op_id == 'uv.unwrap':
        _exact(args, ('sceneId', 'target', 'method'), ('angleLimit', 'islandMargin', 'packIslands'))
        method = args['method'].upper() if isinstance(args['method'], str) else ''
        if method not in {'SMART_PROJECT', 'CUBE_PROJECT', 'ANGLE_BASED'}:
            _fail('invalid UV method')
        angle = _number(args.get('angleLimit', 66), 0, 89)
        margin = _number(args.get('islandMargin', 0.02), 0, 1)
        if not isinstance(args.get('packIslands', False), bool):
            _fail('invalid packIslands flag')
        targets = _targets(args['target'])
        if any(obj.type != 'MESH' for obj in targets):
            _fail('UV targets must be meshes')
        with _selection(targets):
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            if method == 'SMART_PROJECT':
                _finished(bpy.ops.uv.smart_project(angle_limit=math.radians(angle), island_margin=margin), 'UV smart project')
            elif method == 'CUBE_PROJECT':
                _finished(bpy.ops.uv.cube_project(), 'UV cube project')
            else:
                _finished(bpy.ops.uv.unwrap(method='ANGLE_BASED', margin=margin), 'UV unwrap')
            if args.get('packIslands', False):
                _finished(bpy.ops.uv.pack_islands(margin=margin), 'UV pack')
        return {'objects': [obj.name for obj in targets], 'method': method}
    if op_id == 'material.preset':
        _exact(args, ('sceneId', 'stableId', 'preset'), ('params', 'assignTo'))
        stable_id = _identifier(args['stableId'], 'mat_')
        presets = {'pbr_metal', 'pbr_wood', 'pbr_fabric', 'pbr_glass', 'pbr_skin', 'pbr_painted', 'pbr_emissive', 'from_image_texture'}
        if args['preset'] not in presets:
            _fail('invalid material preset')
        params = args.get('params', {})
        mapping = {'baseColor': 'base_color', 'metallic': 'metallic', 'roughness': 'roughness', 'ior': 'ior', 'transmission': 'transmission', 'emissionColor': 'emission_color', 'emissionStrength': 'emission_strength', 'imageName': 'image'}
        if not isinstance(params, dict) or params.keys() - mapping.keys():
            _fail('invalid material parameters')
        kwargs = {}
        for key, value in params.items():
            if key in {'baseColor', 'emissionColor'}:
                if value is None and key == 'baseColor':
                    continue
                _vector(value, 3)
                for number in value:
                    _number(number, 0, 1)
            elif key == 'imageName':
                if args['preset'] != 'from_image_texture' or not isinstance(value, str):
                    _fail('invalid imageName')
                value = bpy.data.images.get(value)
                if value is None:
                    raise CommandError('SEMANTIC_INVALID', 'imageName must refer to a registered image')
            else:
                _number(value, 0, math.inf if key in {'emissionStrength', 'ior'} else 1, exclusive_low=key == 'ior')
            kwargs[mapping[key]] = value
        if args['preset'] == 'from_image_texture' and 'image' not in kwargs:
            _fail('from_image_texture requires imageName')
        if kit is None:
            raise CommandError('CAPABILITY_UNAVAILABLE', 'dsh_blender_kit is not installed')
        targets = _targets(args['assignTo']) if 'assignTo' in args else []
        existing = [m for m in bpy.data.materials if m.get('dsh.stable_id') == stable_id]
        if len(existing) > 1 or existing and (existing[0].get('dsh.scene_id') != scene_id or existing[0].get('dsh.managed_by') != 'dsh-agent'):
            _fail('material stable id collision')
        recipe = getattr(kit.material, args['preset'])
        recipe_params = inspect.signature(recipe).parameters
        material = recipe(name=stable_id, **{key: value for key, value in kwargs.items() if key in recipe_params})
        shader = next(n for n in material.node_tree.nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled')
        sockets = {'metallic': 'Metallic', 'ior': 'IOR', 'transmission': 'Transmission Weight',
                   'emission_color': 'Emission Color', 'emission_strength': 'Emission Strength'}
        for key in kwargs.keys() - recipe_params.keys():
            if key in sockets:
                value = kwargs[key]
                _material_socket(shader, sockets[key]).default_value = (*value, 1) if key == 'emission_color' else value
        if existing:
            existing[0].user_remap(material)
            bpy.data.materials.remove(existing[0])
        material.name = stable_id
        material['dsh.managed_by'], material['dsh.scene_id'], material['dsh.stable_id'] = 'dsh-agent', scene_id, stable_id
        for obj in targets:
            if not hasattr(obj.data, 'materials'):
                _fail('material target has no slots')
            if obj.data.materials:
                obj.data.materials[0] = material
            else:
                obj.data.materials.append(material)
        return _material_info(material)
    if op_id in {'light.ensure', 'camera.ensure'}:
        is_light = op_id == 'light.ensure'
        optional = {'location', 'rotation'} | ({'energy', 'color', 'size', 'sizeY', 'spotSize', 'spotBlend', 'hdriName', 'strength'} if is_light else {'lens', 'sensorWidth', 'clipStart', 'clipEnd', 'makeActive'})
        _exact(args, ('sceneId', 'stableId', 'lightType') if is_light else ('sceneId', 'stableId'), optional)
        stable_id = _identifier(args['stableId'], 'lig_' if is_light else 'cam_')
        kind = args.get('lightType')
        if is_light and kind not in {'POINT', 'SUN', 'SPOT', 'AREA', 'HDRI'}:
            _fail('invalid light type')
        for key in ('location', 'rotation', 'color'):
            if key in args:
                _vector(args[key], 4 if key == 'rotation' else 3)
        if 'color' in args:
            for component in args['color']:
                _number(component, 0, 1)
        for key in optional - {'location', 'rotation', 'color', 'hdriName', 'makeActive'}:
            if key in args:
                _number(args[key], 0, 180 if key == 'spotSize' else 1 if key == 'spotBlend' else math.inf,
                        exclusive_low=key in {'size', 'sizeY', 'spotSize', 'lens', 'sensorWidth', 'clipStart', 'clipEnd'})
        if 'makeActive' in args and not isinstance(args['makeActive'], bool):
            _fail('invalid makeActive')
        if kind == 'HDRI':
            image = bpy.data.images.get(args.get('hdriName', ''))
            if image is None:
                raise CommandError('SEMANTIC_INVALID', 'hdriName must refer to a registered image')
            world = bpy.context.scene.world
            if world is None:
                world = bpy.data.worlds.new('DSH World')
                bpy.context.scene.world = world
            world.use_nodes = True
            nodes = world.node_tree.nodes
            texture = nodes.get(stable_id) or nodes.new('ShaderNodeTexEnvironment')
            texture.name, texture.image = stable_id, image
            background = next(n for n in nodes if n.bl_idname == 'ShaderNodeBackground')
            world.node_tree.links.new(texture.outputs[0], _material_socket(background, 'Color'))
            _material_socket(background, 'Strength').default_value = args.get('strength', 1)
            return {'stableId': stable_id, 'world': world.name, 'lightType': kind}
        obj = _find_object(scene_id, stable_id)
        object_type = 'LIGHT' if is_light else 'CAMERA'
        if obj and obj.type != object_type:
            _fail('object type mismatch')
        if obj is None:
            data = bpy.data.lights.new(stable_id, kind) if is_light else bpy.data.cameras.new(stable_id)
            obj = bpy.data.objects.new(stable_id, data)
            _collection(scene_id).objects.link(obj)
        if is_light:
            obj.data.type = kind
        for key, attr in {'energy': 'energy', 'color': 'color', 'size': 'size', 'sizeY': 'size_y', 'spotSize': 'spot_size', 'spotBlend': 'spot_blend', 'lens': 'lens', 'sensorWidth': 'sensor_width', 'clipStart': 'clip_start', 'clipEnd': 'clip_end'}.items():
            if key in args and hasattr(obj.data, attr):
                setattr(obj.data, attr, math.radians(args[key]) if key == 'spotSize' else args[key])
        if 'location' in args:
            obj.location = args['location']
        if 'rotation' in args:
            obj.rotation_mode, obj.rotation_quaternion = 'QUATERNION', args['rotation']
        if kind == 'AREA' and 'sizeY' in args:
            obj.data.shape, obj.data.size_y = 'RECTANGLE', args['sizeY']
        obj['dsh.managed_by'], obj['dsh.scene_id'], obj['dsh.stable_id'] = 'dsh-agent', scene_id, stable_id
        if not is_light and args.get('makeActive', True):
            bpy.context.scene.camera = obj
        return {'stableId': stable_id, 'name': obj.name, 'type': obj.type}
    _fail('unsupported macro')


def _workspace_root():
    """The Host supplies this root through the Blender child-process environment."""
    import os
    value = os.environ.get('DSH_BLENDER_WORKSPACE_ROOT')
    if not value:
        raise CommandError('ASSET_WORKSPACE_UNBOUND', 'DSH_BLENDER_WORKSPACE_ROOT is not bound by the Host')
    root = os.path.normcase(os.path.realpath(value))
    if not os.path.isabs(value) or not os.path.isdir(root):
        raise CommandError('ASSET_WORKSPACE_UNBOUND', 'bound workspace root must be an existing absolute directory')
    return root


def _workspace_asset_path(viewport, requested):
    """Resolve only beneath a root bound by the Host, never a caller-supplied root."""
    import os
    root = _workspace_root()
    if not isinstance(requested, str) or not requested or chr(0) in requested:
        raise CommandError('ASSET_PATH_ESCAPE', 'asset path must be a nonempty workspace path')
    slash = chr(92)
    text = requested
    extended = slash * 2 + '?' + slash
    if text.startswith(extended + 'UNC' + slash):
        text = slash * 2 + text[8:]
    elif text.startswith(extended):
        text = text[4:]
    if text.startswith(slash * 2 + '.' + slash) or '..' in text.replace(slash, '/').split('/'):
        raise CommandError('ASSET_PATH_ESCAPE', 'device paths and parent traversal are not allowed')
    try:
        absolute = os.path.normcase(os.path.abspath(text if os.path.isabs(text) else os.path.join(root, text)))
        target = os.path.normcase(os.path.realpath(absolute))
        # On Windows realpath resolves junctions and 8.3 aliases. Reject aliases
        # rather than allowing lexical paths to conceal their final destination.
        if os.path.commonpath([root, target]) != root or target != absolute:
            raise CommandError('ASSET_PATH_ESCAPE', 'asset path escapes the workspace or uses a link/short-name alias')
        path = Path(target)
        if not path.is_file():
            raise CommandError('ASSET_PATH_ESCAPE', 'asset path must be an existing regular file inside the workspace')
    except CommandError:
        raise
    except (OSError, RuntimeError, ValueError) as error:
        raise CommandError('ASSET_PATH_ESCAPE', 'asset path is missing or escapes the bound workspace root') from error
    return path


def _validated_asset(path, kind):
    image_extensions = {'.png', '.jpg', '.jpeg', '.webp'}
    hdri_extensions = {'.exr', '.hdr'}
    extension = path.suffix.lower()
    if kind not in {'image', 'hdri'} or extension not in (image_extensions if kind == 'image' else hdri_extensions):
        raise CommandError('ASSET_TYPE_MISMATCH', 'assetKind and source extension do not match', assetKind=kind, sourceExt=extension)
    max_bytes = 64 * 1024 * 1024
    with path.open('rb') as stream:
        header = stream.read(16)
        magic_matches = {'.png': header.startswith(bytes.fromhex('89504e470d0a1a0a')),
                         '.jpg': header.startswith(bytes.fromhex('ffd8ff')), '.jpeg': header.startswith(bytes.fromhex('ffd8ff')),
                         '.webp': header.startswith(b'RIFF') and header[8:12] == b'WEBP',
                         '.exr': header.startswith(bytes.fromhex('762f3101')),
                         '.hdr': header.startswith((b'#?RADIANCE', b'#?RGBE'))}
        if not magic_matches.get(extension, False):
            raise CommandError('ASSET_MAGIC_MISMATCH', 'asset bytes do not match the source extension', sourceExt=extension)
        size = path.stat().st_size
        if size > max_bytes:
            raise CommandError('ASSET_TOO_LARGE', 'asset exceeds 64 MiB', bytes=size, maxBytes=max_bytes)
        stream.seek(0)
        digest, actual_bytes = hashlib.sha256(), 0
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            actual_bytes += len(chunk)
            if actual_bytes > max_bytes:
                raise CommandError('ASSET_TOO_LARGE', 'asset grew beyond 64 MiB during validation', maxBytes=max_bytes)
            digest.update(chunk)
    return {'sha256': digest.hexdigest(), 'bytes': actual_bytes, 'sourceExt': extension, 'assetKind': kind}


def _file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _scene_snapshot():
    result = {}
    for obj in bpy.context.scene.objects:
        info = _object_info(obj)
        content = {'info': info, 'geometry': _content_hash(obj),
                   'materials': [_material_fingerprint(slot.material) for slot in obj.material_slots]}
        if obj.type == 'MESH':
            content['uv'] = [[list(loop.uv) for loop in layer.data] for layer in obj.data.uv_layers]
            content['weights'] = [[(group.group, group.weight) for group in vertex.groups] for vertex in obj.data.vertices]
        if obj.type in {'LIGHT', 'CAMERA'}:
            content['data'] = {key: _plain(getattr(obj.data, key)) for key in ('type', 'energy', 'color', 'lens', 'clip_start', 'clip_end', 'ortho_scale', 'size') if hasattr(obj.data, key)}
        result[obj.as_pointer()] = {'identity': {'name': obj.name, 'stableId': obj.get('dsh.stable_id')},
                                    'managedBy': info['managedBy'], 'bboxWorld': info['bboxWorld'],
                                    'digest': hashlib.sha256(json.dumps(content, sort_keys=True, allow_nan=False).encode()).hexdigest()}
    return result


def _snapshot_digest(snapshot):
    # Object pointers change after undo; identities/content remain stable. Include
    # unassigned materials/world/collections so rollback cannot stop too early.
    world = getattr(bpy.context.scene, 'world', None)
    content = {'objects': sorted((item['identity']['name'], item['digest']) for item in snapshot.values()),
               'materials': sorted((_material_fingerprint(m) for m in getattr(bpy.data, 'materials', [])), key=lambda m: m['name']),
               'collections': sorted((c.name, sorted(o.name for o in c.objects)) for c in getattr(bpy.data, 'collections', [])),
               'world': _material_fingerprint(world) if world else None,
               'camera': bpy.context.scene.camera.name if getattr(bpy.context.scene, 'camera', None) else None}
    return hashlib.sha256(json.dumps(content, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _guard_triangle_estimate(limit):
    """Reject common exponential stacks before requesting evaluated mesh allocation."""
    estimate = 0
    for obj in bpy.context.scene.objects:
        if obj.type != 'MESH':
            continue
        obj.data.calc_loop_triangles()
        count = len(obj.data.loop_triangles)
        for modifier in obj.modifiers:
            if not modifier.show_viewport:
                continue
            if modifier.type == 'SUBSURF':
                count *= 4 ** modifier.levels
            elif modifier.type == 'ARRAY':
                count *= modifier.count
            elif modifier.type == 'MIRROR':
                count *= 2 ** sum(modifier.use_axis)
            elif modifier.type == 'SOLIDIFY':
                count *= 2
        estimate += count
        if estimate > limit:
            raise CommandError('OUTPUT_LIMIT', 'modifier stack estimate exceeds maxTriangles before evaluation',
                               estimatedTriangles=estimate, maxTriangles=limit)


def _total_triangles():
    total = 0
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in bpy.context.scene.objects:
        if obj.type == 'MESH':
            evaluated = obj.evaluated_get(depsgraph)
            mesh = evaluated.to_mesh()
            try:
                mesh.calc_loop_triangles()
                total += len(mesh.loop_triangles)
            finally:
                evaluated.to_mesh_clear()
    return total


def _script_namespace(params):
    names = ('abs', 'all', 'any', 'bool', 'dict', 'enumerate', 'filter', 'float', 'frozenset', 'int',
             'isinstance', 'issubclass', 'iter', 'len', 'list', 'map', 'max', 'min', 'next', 'pow', 'range',
             'reversed', 'round', 'set', 'slice', 'sorted', 'str', 'sum', 'tuple', 'zip', 'Exception',
             'ValueError', 'TypeError', 'RuntimeError', 'ZeroDivisionError', 'AssertionError', 'print')
    safe_builtins = {name: getattr(builtins, name) for name in names}
    modules = {name: importlib.import_module(name) for name in ('bpy', 'bmesh', 'mathutils', 'math', 'random', 'statistics', 'itertools', 'functools', 'collections')}
    if kit is not None:
        modules['dsh_blender_kit'] = kit
    from ast_sandbox import _KIT_MODULES
    def safe_import(name, globals=None, locals=None, fromlist=(), level=0):
        root = name.split('.')[0]
        if level or root not in modules or name != root and name not in {'dsh_blender_kit.' + part for part in _KIT_MODULES}:
            raise ImportError('module is not allowed: ' + name)
        return importlib.import_module(name) if fromlist else modules[root]
    # The AST rejects direct __import__ calls; Python import statements need this bounded hook.
    safe_builtins['__import__'] = safe_import
    return {'__builtins__': safe_builtins, **modules, 'kit': kit, 'params': params}


def _finished(result, operation):
    if 'FINISHED' not in result:
        raise CommandError('BLENDER_COMMAND_FAILED', operation + ' failed')


class AgentRuntime:
    def __init__(self, viewport):
        self.viewport = viewport
        self.checkpoints = []
        self.view_revision = 0
        self.paused = False
        self.last_input_ts = 0.0

    def checkpoint(self, label='DSH checkpoint'):
        return self._checkpoint(label)

    def _invalidate_checkpoints(self, reason):
        for checkpoint in self.checkpoints:
            checkpoint['staleReason'] = reason

    def rollback(self, checkpoint_id=None):
        if not self.checkpoints:
            raise CommandError('CHECKPOINT_NOT_FOUND', 'no retained checkpoint')
        index = len(self.checkpoints) - 1 if checkpoint_id is None else next((i for i, cp in enumerate(self.checkpoints) if cp['checkpointId'] == checkpoint_id), -1)
        if index < 0:
            raise CommandError('CHECKPOINT_NOT_FOUND', 'checkpoint was not retained')
        checkpoint = self.checkpoints[index]
        stale_reason = checkpoint.get('staleReason')
        if stale_reason:
            raise CommandError('CHECKPOINT_UNREACHABLE',
                               f"checkpoint {checkpoint['checkpointId']} is unreachable after {stale_reason}; Blender's undo history may have been reset",
                               checkpointId=checkpoint['checkpointId'], staleReason=stale_reason, effectState='none')
        # Multiple undo nodes can have identical content but different checkpoint
        # labels. Content is authoritative; requiring the label can undo past it.
        marker = checkpoint['checkpointId']
        expected = checkpoint['digest']
        before_snapshot = _scene_snapshot()
        before_digest = _snapshot_digest(before_snapshot)
        if before_digest == expected:
            bpy.context.scene['dsh.checkpoint'] = marker
            self.checkpoints = self.checkpoints[:index + 1]
            return {'restored': True, 'checkpointId': marker, 'undoAttempts': 0}
        undo_attempts = 0
        undo_completed = 0
        area_type = getattr(getattr(bpy.context, 'area', None), 'type', None)
        mode = getattr(bpy.context, 'mode', None)
        undo_step_limit = getattr(getattr(getattr(bpy.context, 'preferences', None), 'edit', None), 'undo_steps', None)
        def undo_command(operator, label, **kwargs):
            if operator.poll():
                _finished(operator(**kwargs), label)
                return
            # Timer callbacks may have no area. Bind the complete GUI context,
            # then re-poll before dispatch; never retry an executed undo.
            window = getattr(self.viewport, 'window', None) or getattr(bpy.context, 'window', None)
            screen = getattr(window, 'screen', None)
            area = next((area for area in screen.areas if area.type == 'VIEW_3D'), None) if screen else None
            region = next((region for region in area.regions if region.type == 'WINDOW'), None) if area else None
            if window is None or screen is None or area is None or region is None:
                raise CommandError('CAPABILITY_UNAVAILABLE', 'rollback requires a window, screen and VIEW_3D window region')
            with bpy.context.temp_override(window=window, screen=screen, area=area, region=region):
                if not operator.poll():
                    raise CommandError('CAPABILITY_UNAVAILABLE', label + ' is unavailable in the current Blender undo context')
                _finished(operator(**kwargs), label)
        try:
            undo_command(bpy.ops.ed.undo_push, 'undo boundary', message='DSH rollback boundary')
            for _ in range(min(1024, max(1, undo_step_limit or 1024))):
                undo_attempts += 1
                undo_command(bpy.ops.ed.undo, 'undo')
                undo_completed += 1
                bpy.context.view_layer.update()
                after_snapshot = _scene_snapshot()
                if len(after_snapshot) < checkpoint.get('objectCount', 0):
                    raise RuntimeError('undo crossed the checkpoint object-count boundary; further undo was stopped')
                if _snapshot_digest(after_snapshot) == expected:
                    break
            else:
                raise RuntimeError('checkpoint content not found within the configured undo window')
        except Exception as error:
            after_snapshot = _scene_snapshot()
            after_digest = _snapshot_digest(after_snapshot)
            unavailable = getattr(error, 'code', None) == 'CAPABILITY_UNAVAILABLE' and undo_completed == 0 and after_digest == before_digest
            message = str(error)
            if after_digest != before_digest:
                message += f'; rollback changed the scene from {len(before_snapshot)} to {len(after_snapshot)} objects before failing'
            raise CommandError('CAPABILITY_UNAVAILABLE' if unavailable else 'ROLLBACK_FAILED', message, areaType=area_type, mode=mode,
                               # Blender exposes the configured limit, not the current undo stack depth.
                               undoStackDepth=None, undoAttempts=undo_attempts, undoCompleted=undo_completed,
                               undoStepLimit=undo_step_limit,
                               sceneBefore={'objectCount': len(before_snapshot), 'digest': before_digest},
                               sceneAfter={'objectCount': len(after_snapshot), 'digest': after_digest},
                               retainedCheckpointCount=len(self.checkpoints), effectState='none' if unavailable else 'unknown') from error
        bpy.context.scene['dsh.checkpoint'] = marker
        self.checkpoints = self.checkpoints[:index + 1]
        self.viewport.find_main_view()
        self.viewport.redraw()
        return {'restored': True, 'checkpointId': marker, 'undoAttempts': undo_attempts}

    def _checkpoint(self, label):
        # The scene marker is captured inside the undo state, unlike Python's bookkeeping.
        marker = 'dsh_' + uuid.uuid4().hex
        bpy.context.scene['dsh.checkpoint'] = marker
        _finished(bpy.ops.ed.undo_push(message=marker + ' ' + label), 'checkpoint')
        self.checkpoints.append({'checkpointId': marker, 'label': label, 'digest': _snapshot_digest(_scene_snapshot()),
                                 'objectCount': len(bpy.context.scene.objects)})
        self.checkpoints = self.checkpoints[-10:]
        return {'checkpointId': marker, 'label': label}

    def _control_state(self):
        if self.paused:
            return 'paused'
        if time.monotonic() - self.last_input_ts < 0.3:
            return 'interacting'
        return 'idle'

    def _view(self):
        vp = self.viewport
        vp.find_main_view()
        space = vp.space
        view = getattr(space, 'region_3d', None)
        result = {'workspace': vp.workspaces.current,
                  'viewRevision': self.view_revision, 'humanControlState': self._control_state()}
        rotation = list(view.view_rotation) if view else None
        location = list(view.view_location) if view else None
        distance = view.view_distance if view else None
        finite = (rotation is not None and len(rotation) == 4 and location is not None and len(location) == 3
                  and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                          for v in (*rotation, *location, distance)))
        if not finite:
            warning = ('workspace has no VIEW_3D region' if view is None
                       else 'VIEW_3D contains non-finite view coordinates; readback unavailable')
            return {**result, 'viewAvailable': False, 'viewWarning': warning, 'warning': warning}
        return {**result, 'viewAvailable': True, 'shading': space.shading.type,
                'overlays': {'showWireframes': space.overlay.show_wireframes, 'showFaceOrientation': space.overlay.show_face_orientation, 'showOverlays': space.overlay.show_overlays, 'showAxis': bool(space.overlay.show_axis_x and space.overlay.show_axis_y and space.overlay.show_axis_z), 'showStats': space.overlay.show_stats},
                'rotation': rotation, 'location': location, 'distance': distance,
                'projection': view.view_perspective}

    def _set_view(self, changes):
        from workspaces import WORKSPACES
        _exact(changes, (), ('workspace', 'shading', 'overlays', 'rotation', 'location', 'distance', 'projection', 'lens', 'cameraId'))
        if not changes:
            _fail('empty view changes')
        if 'workspace' in changes and changes['workspace'] not in WORKSPACES:
            _fail('invalid workspace')
        if 'shading' in changes and changes['shading'] not in {'WIREFRAME', 'SOLID', 'MATERIAL', 'RENDERED'}:
            _fail('invalid shading')
        if 'projection' in changes and changes['projection'] not in {'PERSP', 'ORTHO', 'CAMERA'}:
            _fail('invalid projection')
        if 'rotation' in changes:
            _vector(changes['rotation'], 4)
        if 'location' in changes:
            _vector(changes['location'], 3)
        if 'distance' in changes:
            _number(changes['distance'], 0.15, 10000)
        if 'lens' in changes:
            _number(changes['lens'], 1, 10000)
        camera = None
        if 'cameraId' in changes:
            if not isinstance(changes['cameraId'], str) or not 1 <= len(changes['cameraId']) <= 128:
                _fail('invalid camera selector')
            camera = _resolve(changes['cameraId'])
            if camera.type != 'CAMERA':
                _fail('view camera must be a camera object')
        if 'overlays' in changes:
            _exact(changes['overlays'], (), ('showWireframes', 'showFaceOrientation', 'showOverlays', 'showAxis', 'showStats'))
            if any(not isinstance(v, bool) for v in changes['overlays'].values()):
                _fail('invalid overlay flag')
        vp = self.viewport
        if 'workspace' in changes:
            yield from vp.activate_workspace(changes['workspace'])
            # A completed workspace generator can still leave deferred RegionView3D
            # initialization queued (notably UV Editing). Return to the GUI pump.
            vp.redraw()
            yield
        vp.find_main_view()
        space = vp.space
        if space:
            if 'lens' in changes:
                space.lens = changes['lens']
            if camera is not None:
                space.use_local_camera = True
                space.camera = camera
            view = getattr(space, 'region_3d', None)
            for key, attr in (('rotation', 'view_rotation'), ('location', 'view_location'), ('distance', 'view_distance'), ('projection', 'view_perspective')):
                if key in changes and view is not None:
                    setattr(view, attr, Quaternion(changes[key]) if key == 'rotation' else changes[key])
            if 'shading' in changes:
                space.shading.type = changes['shading']
            overlays = changes.get('overlays', {})
            if 'showAxis' in overlays:
                for attr in ('show_axis_x', 'show_axis_y', 'show_axis_z'):
                    setattr(space.overlay, attr, overlays['showAxis'])
            for key, attr in (('showWireframes', 'show_wireframes'), ('showFaceOrientation', 'show_face_orientation'), ('showOverlays', 'show_overlays'), ('showStats', 'show_stats')):
                if key in overlays:
                    setattr(space.overlay, attr, overlays[key])
        self.view_revision += 1
        vp.redraw()
        result = self._view()
        if not space:
            result['warning'] = 'workspace has no VIEW_3D; only workspace was changed'
        return result

    def _focus(self, targets, padding=None):
        if targets is not None and (not isinstance(targets, list) or any(not isinstance(t, str) for t in targets)):
            _fail('invalid focus targets')
        objects = [_resolve(t) for t in targets] if targets else list(bpy.context.scene.objects)
        bpy.context.view_layer.update()
        boxes = [_bbox(obj) for obj in objects]
        bounds = _bounds(point for box in boxes if box for point in (box['min'], box['max']))
        if bounds is None:
            _fail('no focus targets')
        # Bounding sphere + the narrower field of view includes rotated wide/tall targets.
        radius = math.sqrt(sum(d*d for d in bounds['dimensions'])) / 2
        vp = self.viewport
        vp.find_main_view()
        aspect = vp.area.width / max(vp.area.height, 1) if vp.area else 1
        lens = vp.space.lens if vp.space else 50
        half_fov = math.atan(16 / lens / max(aspect, 1 / aspect, 1))
        zoom = 1.15 if padding is None else float(padding)
        return {'location': bounds['center'], 'distance': min(10000, max(0.15, radius / math.sin(half_fov) * zoom))}

    def _rebind(self, project_path):
        from workspaces import WorkspaceDeck
        from editor_windows import EditorWindows, WindowPointer
        vp = self.viewport
        vp.window = bpy.context.window_manager.windows[0]
        vp.workspaces = WorkspaceDeck(vp.window)
        vp.pointer = WindowPointer(vp.window)
        vp.editors = EditorWindows(vp.window)
        vp.project_path = project_path
        vp.area, vp.space = None, None
        if hasattr(vp, 'base_rotation'):
            del vp.base_rotation
        if vp.offscreen is not None:
            vp.offscreen.free()
            vp.offscreen = None
        yield from vp.activate_workspace('layout')
        vp.find_main_view()
        vp.redraw()

    def _project(self, payload):
        _exact(payload, ('action',), ('path', 'overwrite', 'keepDefaults'))
        action, path = payload['action'], payload.get('path')
        for key in ('overwrite', 'keepDefaults'):
            if key in payload and not isinstance(payload[key], bool):
                _fail('invalid project boolean')
        if action not in {'new', 'open', 'save', 'saveAs', 'reload', 'close'}:
            _fail('invalid project action')
        if action in {'open', 'saveAs'}:
            if not isinstance(path, str) or not Path(path).is_absolute() or Path(path).suffix.lower() != '.blend':
                _fail('project requires an absolute validated .blend path')
            path = str(Path(path).resolve())
        if action == 'reload':
            path = self.viewport.project_path
            if not path:
                _fail('no active project')
        if action in {'open', 'reload'}:
            if not Path(path).is_file():
                _fail('project does not exist')
            _finished(bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False), 'project open')
            self.checkpoints.clear()
            yield from self._rebind(path)
            return {'opened': True, 'projectPath': path, **_query({'limit': 1000})}
        if action in {'new', 'close'}:
            # Keep the live GUI and timer alive; reset data rather than restarting Blender.
            for obj in list(bpy.data.objects):
                bpy.data.objects.remove(obj, do_unlink=True)
            if action == 'new' and payload.get('keepDefaults', False):
                bpy.ops.mesh.primitive_cube_add()
                camera = bpy.data.objects.new('Camera', bpy.data.cameras.new('Camera'))
                bpy.context.scene.collection.objects.link(camera)
                bpy.context.scene.camera = camera
                lamp = bpy.data.objects.new('Light', bpy.data.lights.new('Light', 'POINT'))
                bpy.context.scene.collection.objects.link(lamp)
            self.checkpoints.clear()
            self.viewport.project_path = None
            self.viewport.redraw()
            return {'closed': action == 'close', 'new': action == 'new', 'projectPath': None}
        if action == 'save':
            path = self.viewport.project_path
            if not path or Path(bpy.data.filepath).resolve() != Path(path).resolve():
                _fail('project save is not bound to the active project')
        if action == 'saveAs' and Path(path).exists() and Path(path).stat().st_size and not payload.get('overwrite', False):
            raise CommandError('OVERWRITE_REQUIRED', 'saveAs requires overwrite=true for a nonempty existing file')
        _finished(bpy.ops.wm.save_as_mainfile(filepath=path, check_existing=False, compress=True), 'project save')
        self.viewport.project_path = path
        self._invalidate_checkpoints('saveAs' if action == 'saveAs' else 'save')
        return {'saved': True, 'projectPath': path, 'sha256': _file_hash(path)}

    def _load_asset(self, payload):
        _exact(payload, ('action', 'assetKind', 'path'), ('colorspace', 'name'))
        path = _workspace_asset_path(self.viewport, payload['path'])
        receipt = _validated_asset(path, payload['assetKind'])
        colorspace = payload.get('colorspace', 'Linear Rec.709' if payload['assetKind'] == 'hdri' else 'sRGB')
        if not isinstance(colorspace, str) or not colorspace:
            raise CommandError('ASSET_COLORSPACE_INVALID', 'colorspace must be a nonempty name', availableNames=[])
        if 'name' in payload and (not isinstance(payload['name'], str) or not payload['name'].strip() or len(payload['name']) > 128):
            _fail('asset name must be a nonempty string of at most 128 characters')
        images = bpy.data.images
        before = list(images)
        image = None
        old_color, old_name = None, None
        try:
            # Recheck the root/link chain immediately before Blender opens the file.
            if _workspace_asset_path(self.viewport, payload['path']) != path:
                raise CommandError('ASSET_PATH_ESCAPE', 'asset destination changed during validation')
            image = images.load(str(path), check_existing=True)
            old_name, old_color = image.name, image.colorspace_settings.name
            settings = image.colorspace_settings
            try:
                available = [item.identifier for item in settings.bl_rna.properties['name'].enum_items]
            except (AttributeError, KeyError, TypeError):
                available = []
            try:
                if available and colorspace not in available:
                    raise ValueError('colorspace is not in the active OCIO configuration')
                settings.name = colorspace
            except (TypeError, ValueError) as error:
                # Dynamic RNA enums sometimes enumerate only when assignment fails.
                if not available:
                    import ast
                    try:
                        parsed = ast.literal_eval(str(error).partition('not found in ')[2])
                        available = list(parsed) if isinstance(parsed, (tuple, list)) else []
                    except (SyntaxError, ValueError):
                        pass
                raise CommandError('ASSET_COLORSPACE_INVALID', 'colorspace is unavailable in the active OCIO configuration',
                                   requested=colorspace, availableNames=available) from error
            if 'name' in payload:
                image.name = payload['name']
            width, height = image.size
            if width < 1 or height < 1 or image.channels < 1:
                raise CommandError('ASSET_LOAD_FAILED', 'Blender did not decode a nonempty image')
            return {'loaded': True, 'datablockName': image.name, 'width': int(width), 'height': int(height),
                    'channels': int(image.channels), 'colorspace': settings.name, **receipt}
        except Exception as error:
            if image is not None:
                if not any(existing is image for existing in before):
                    images.remove(image)
                else:
                    # A reused datablock belongs to the caller; restore its settings.
                    if old_color is not None:
                        image.colorspace_settings.name = old_color
                    if old_name is not None:
                        image.name = old_name
            if isinstance(error, CommandError):
                raise
            raise CommandError('ASSET_LOAD_FAILED', 'Blender could not load the validated image') from error

    def _asset(self, payload):
        if payload.get('action') == 'loadAsset':
            return self._load_asset(payload)
        _exact(payload, ('action', 'path'), ('format', 'selectedOnly', 'applyModifiers', 'embedTextures', 'axisUp', 'axisForward', 'overwrite'))
        action, path = payload['action'], payload['path']
        if action not in {'import', 'export'} or not isinstance(path, str) or not Path(path).is_absolute():
            _fail('asset requires import/export and an absolute validated path')
        extension = Path(path).suffix.lower().lstrip('.')
        if extension not in {'glb', 'gltf', 'fbx', 'obj'} or payload.get('format', extension).lower() != extension:
            _fail('unsupported asset format')
        for key in ('selectedOnly', 'applyModifiers', 'embedTextures', 'overwrite'):
            if key in payload and not isinstance(payload[key], bool):
                _fail('invalid asset boolean')
        up, forward = payload.get('axisUp', 'Y'), payload.get('axisForward', '-Z')
        if up not in {'X', 'Y', 'Z'} or forward not in {'X', 'Y', 'Z', '-X', '-Y', '-Z'} or up == forward.lstrip('-'):
            _fail('invalid asset axes')
        if action == 'import':
            if not Path(path).is_file():
                _fail('asset does not exist')
            checkpoint = self._checkpoint('asset import')
            before = {obj.as_pointer() for obj in bpy.data.objects}
            try:
                if extension in {'glb', 'gltf'}:
                    result = bpy.ops.import_scene.gltf(filepath=path)
                elif extension == 'fbx':
                    result = bpy.ops.import_scene.fbx(filepath=path)
                else:
                    result = bpy.ops.wm.obj_import(filepath=path, up_axis=up, forward_axis=forward.replace('-', 'NEGATIVE_'))
                _finished(result, 'asset import')
                bpy.context.view_layer.update()
                objects = []
                for obj in bpy.data.objects:
                    if obj.as_pointer() not in before:
                        # Imported assets stay external and are editable with explicit allowUnmanaged.
                        if not obj.get('dsh.stable_id'):
                            obj['dsh.stable_id'] = 'obj_auto_' + uuid.uuid4().hex
                        objects.append(_object_info(obj))
                self.viewport.redraw()
                return {'importedObjects': objects, 'projectPath': self.viewport.project_path, 'checkpointId': checkpoint['checkpointId']}
            except Exception:
                self.rollback(checkpoint['checkpointId'])
                raise
        if Path(path).exists() and Path(path).stat().st_size and not payload.get('overwrite', False):
            raise CommandError('OVERWRITE_REQUIRED', 'asset export requires overwrite=true for existing output')
        selected = payload.get('selectedOnly', False)
        apply = payload.get('applyModifiers', True)
        embed = payload.get('embedTextures', extension == 'glb')
        if extension in {'glb', 'gltf'}:
            if up not in {'Y', 'Z'} or forward != '-Z':
                raise CommandError('CAPABILITY_UNAVAILABLE', 'glTF supports Y-up/Z-up and its standard forward axis')
            format_name = 'GLB' if extension == 'glb' else 'GLTF_EMBEDDED' if embed else 'GLTF_SEPARATE'
            # export_format is a dynamic enum on the glTF add-on operator: enum_items is often empty even
            # when the format is valid, so a static probe would reject every export. Prefilter only when the
            # probe actually yields identifiers, then let the operator itself decide.
            try:
                property_spec = bpy.ops.export_scene.gltf.get_rna_type().properties['export_format']
                advertised = {item.identifier for item in (property_spec.enum_items or ())}
                if not advertised:
                    advertised = {item.identifier for item in (getattr(property_spec, 'enum_items_static', None) or ())}
            except (AttributeError, KeyError, TypeError):
                advertised = set()
            if advertised and format_name not in advertised:
                raise CommandError('CAPABILITY_UNAVAILABLE', 'requested glTF embedding is unavailable in this Blender exporter')
            try:
                result = bpy.ops.export_scene.gltf(filepath=path, export_format=format_name, use_selection=selected,
                                                    export_apply=apply, export_yup=up == 'Y', check_existing=False)
            except (TypeError, RuntimeError) as error:
                message = str(error).lower()
                if 'export_format' in message or 'enum' in message or 'keyword' in message:
                    raise CommandError('CAPABILITY_UNAVAILABLE', 'requested glTF embedding is unavailable in this Blender exporter')
                raise
        elif extension == 'fbx':
            result = bpy.ops.export_scene.fbx(filepath=path, use_selection=selected, use_mesh_modifiers=apply,
                                               embed_textures=embed, path_mode='COPY' if embed else 'AUTO',
                                               axis_up=up, axis_forward=forward, check_existing=False)
        else:
            if embed:
                raise CommandError('CAPABILITY_UNAVAILABLE', 'OBJ cannot embed textures; set embedTextures=false for sidecar MTL/textures')
            result = bpy.ops.wm.obj_export(filepath=path, export_selected_objects=selected, apply_modifiers=apply,
                                           up_axis=up, forward_axis=forward.replace('-', 'NEGATIVE_'), check_existing=False)
        _finished(result, 'asset export')
        if not Path(path).is_file():
            raise CommandError('BLENDER_COMMAND_FAILED', 'export did not create the requested file')
        self._invalidate_checkpoints('export')
        return {'exported': True, 'path': path, 'format': extension, 'sha256': _file_hash(path),
                'selectedOnly': selected, 'applyModifiers': apply, 'embedTextures': embed}

    def _script(self, payload, checkpoint=None):
        _exact(payload, ('code',), ('params', 'allowUnmanaged', 'targetObjects', 'rollbackOnError', 'limits'))
        if not isinstance(payload['code'], str) or not payload['code'].strip():
            _fail('script code must be nonempty')
        if check_script is None:
            raise CommandError('CAPABILITY_UNAVAILABLE', 'ast_sandbox is not installed')
        try:
            check_script(payload['code'])
        except Exception as error:
            raise CommandError(getattr(error, 'code', 'SANDBOX_REJECTED'), str(error), lineno=getattr(error, 'lineno', None)) from error
        limits = payload.get('limits', {})
        _exact(limits, (), ('maxTriangles', 'timeoutMs'))
        max_triangles = _number(limits.get('maxTriangles', 2000000), 1, 9007199254740991)
        timeout_ms = _number(limits.get('timeoutMs', 30000), 1, 3600000)
        for key in ('allowUnmanaged', 'rollbackOnError'):
            if key in payload and not isinstance(payload[key], bool):
                _fail('invalid script boolean')
        if not isinstance(payload.get('params', {}), dict):
            _fail('script params must be an object')
        targets = payload.get('targetObjects')
        if targets is not None and (not isinstance(targets, list) or any(not isinstance(t, str) for t in targets)):
            _fail('invalid script targets')
        allowed_targets = {obj.as_pointer() for obj in (_resolve(t) for t in targets)} if targets is not None else None
        before = _scene_snapshot()
        checkpoint = checkpoint or self._checkpoint('script.exec')
        started = time.monotonic()
        old_trace = sys.gettrace()
        def trace(frame, event, arg):
            if time.monotonic() - started > timeout_ms / 1000:
                raise CommandError('TIMEOUT', 'script exceeded timeoutMs')
            return trace
        try:
            namespace = _script_namespace(payload.get('params', {}))
            sys.settrace(trace)
            try:
                exec(compile(payload['code'], '<dsh-script>', 'exec'), namespace, namespace)
            finally:
                sys.settrace(old_trace)
            if time.monotonic() - started > timeout_ms / 1000:
                raise CommandError('TIMEOUT', 'script exceeded timeoutMs')
            _guard_triangle_estimate(max_triangles)
            bpy.context.view_layer.update()
            after = _scene_snapshot()
            changed = [key for key in before if key not in after or before[key]['digest'] != after[key]['digest']]
            if not payload.get('allowUnmanaged', False) and any(before[key]['managedBy'] != 'dsh-agent' for key in changed):
                raise CommandError('UNMANAGED_WRITE', 'script changed external objects without allowUnmanaged=true')
            if allowed_targets is not None and any(key not in allowed_targets for key in changed):
                raise CommandError('TARGET_MISMATCH', 'script changed an undeclared target')
            total = _total_triangles()
            if time.monotonic() - started > timeout_ms / 1000:
                raise CommandError('TIMEOUT', 'script and evaluated readback exceeded timeoutMs')
            if total > max_triangles:
                raise CommandError('OUTPUT_LIMIT', 'evaluated scene exceeds maxTriangles', triangles=total, maxTriangles=max_triangles)
            created = []
            for obj in bpy.context.scene.objects:
                if obj.as_pointer() not in before:
                    if not obj.get('dsh.stable_id'):
                        obj['dsh.stable_id'] = 'obj_auto_' + uuid.uuid4().hex
                    obj['dsh.managed_by'] = 'dsh-agent'
                    obj['dsh.scene_id'] = 'scn_script'
                    created.append(_object_info(obj))
            modified = [_object_info(obj) for obj in bpy.context.scene.objects if obj.as_pointer() in changed]
            deleted = [before[key]['identity'] for key in before.keys() - after.keys()]
            bbox_changes = [{'name': entry['name'], 'stableId': entry['stableId'], 'before': before[key]['bboxWorld'], 'after': after[key]['bboxWorld'] if key in after else None} for key in changed for entry in [before[key]['identity']]]
            bbox_changes += [{'name': obj['name'], 'stableId': obj['stableId'], 'before': None, 'after': obj['bboxWorld']} for obj in created]
            self.viewport.redraw()
            return {'createdObjects': created, 'modifiedObjects': modified, 'deletedObjects': deleted,
                    'totalTriangles': total, 'bboxChanges': bbox_changes, 'checkpointId': checkpoint['checkpointId'],
                    'elapsedMs': round((time.monotonic() - started) * 1000)}
        except Exception as error:
            sys.settrace(old_trace)
            rolled_back = False
            rollback_error = None
            if payload.get('rollbackOnError', True) or getattr(error, 'code', '') in {'UNMANAGED_WRITE', 'TARGET_MISMATCH', 'OUTPUT_LIMIT', 'TIMEOUT'}:
                try:
                    self.rollback(checkpoint['checkpointId'])
                    rolled_back = True
                except Exception as rollback:
                    rollback_error = rollback
            details = dict(getattr(error, 'details', {}))
            if rollback_error is not None:
                details['rollbackFailure'] = {
                    'code': getattr(rollback_error, 'code', 'ROLLBACK_FAILED'),
                    'message': str(rollback_error)[:512],
                    'effectState': 'unknown',
                }
            details.update(rolledBack=rolled_back, checkpointId=checkpoint['checkpointId'])
            raise CommandError(getattr(error, 'code', 'SCRIPT_ERROR'), str(error), **details) from error

    def execute(self, request):
        _exact(request, ('channel', 'id', 'targetId', 'generation', 'runtimeGeneration', 'op', 'payload'))
        if (request['channel'] != 'command' or not isinstance(request['id'], str) or not request['id']
                or not isinstance(request['targetId'], str) or not request['targetId']
                or not ((isinstance(request['generation'], int) and not isinstance(request['generation'], bool) and request['generation'] > 0)
                        or (isinstance(request['generation'], str) and 0 < len(request['generation']) <= 128))
                or not isinstance(request['runtimeGeneration'], str) or len(request['runtimeGeneration']) != 32):
            _fail('invalid command identity')
        op, payload = request.get('op'), request.get('payload')
        if not isinstance(payload, dict):
            _fail('payload must be an object')
        if self.paused and op in {'scene.apply', 'script.exec', 'project.save', 'project.lifecycle',
                                 'asset.io', 'view.set', 'view.preset', 'view.focus', 'control.checkpoint', 'control.rollback'}:
            raise CommandError('CONTROL_PAUSED', 'Blender writes are paused.', retryable=False, effectState='none')
        if self._control_state() == 'interacting' and op in {'scene.apply', 'script.exec', 'project.save', 'project.lifecycle',
                                                             'asset.io', 'view.set', 'view.preset', 'view.focus', 'control.checkpoint', 'control.rollback'}:
            raise CommandError('BLENDER_BUSY', 'Human input is currently controlling Blender.', retryable=True, effectState='none')
        if op == 'hello':
            _exact(payload, ())
            return {'version': bpy.app.version_string, 'supportedOps': sorted(SUPPORTED_OPS | MACRO_OPS | COMMAND_OPS),
                    'capabilities': {'sandbox': check_script is not None, 'kit': kit is not None}}
        if op == 'scene.query':
            return _query(payload)
        if op == 'script.exec':
            return self._script(payload)
        if op == 'scene.apply':
            _exact(payload, ('ops',))
            ops = payload['ops']
            if not isinstance(ops, list) or not 1 <= len(ops) <= 32 or not all(isinstance(item, dict) and set(item) == {'opId', 'args'} and isinstance(item['args'], dict) and item['opId'] in SUPPORTED_OPS | MACRO_OPS | {'script.exec'} for item in ops):
                _fail('invalid operation batch')
            checkpoint = self._checkpoint('scene.apply')
            try:
                batch_limit = max([2000000] + [_number(item['args'].get('limits', {}).get('maxTriangles', 2000000), 1, 9007199254740991) for item in ops if item['opId'] == 'script.exec'])
                results = []
                for item in ops:
                    results.append(self._script(item['args'], checkpoint) if item['opId'] == 'script.exec' else _op(item['opId'], item['args']))
                    _guard_triangle_estimate(batch_limit)
                bpy.context.view_layer.update()
                if _total_triangles() > batch_limit:
                    raise CommandError('OUTPUT_LIMIT', 'evaluated scene exceeds maxTriangles')
                self.viewport.redraw()
                return {'results': results, 'checkpointId': checkpoint['checkpointId']}
            except Exception as error:
                if getattr(error, 'details', {}).get('rolledBack') is False:
                    raise
                self.rollback(checkpoint['checkpointId'])
                raise CommandError(getattr(error, 'code', 'BLENDER_COMMAND_FAILED'), str(error),
                                   **{**getattr(error, 'details', {}), 'rolledBack': True, 'checkpointId': checkpoint['checkpointId']}) from error
        if op == 'render.still':
            _exact(payload, ('engine', 'size'), ('samples',))
            if payload['engine'] not in {'CYCLES', 'EEVEE'}:
                _fail('render.still engine must be CYCLES or EEVEE')
            size = payload['size']
            if (not isinstance(size, list) or len(size) != 2
                    or any(not isinstance(value, int) or isinstance(value, bool) or value < 1 for value in size)):
                _fail('render.still size must be [width, height]')
            if 'samples' in payload and (not isinstance(payload['samples'], int) or isinstance(payload['samples'], bool) or payload['samples'] < 1):
                _fail('render.still samples must be a positive integer')
            return self.viewport.render_still(payload['engine'], size, payload.get('samples'))
        if op == 'project.save':
            _exact(payload, ())
            return self._project({'action': 'save'})
        if op == 'project.lifecycle':
            return self._project(payload)
        if op == 'asset.io':
            return self._asset(payload)
        if op == 'control.state':
            _exact(payload, ('paused',))
            if not isinstance(payload['paused'], bool):
                _fail('invalid paused control state')
            self.paused = payload['paused']
            return {'paused': self.paused}
        if op == 'control.status':
            _exact(payload, ())
            return {'checkpoints': [
                {'checkpointId': cp['checkpointId'], 'label': cp['label'],
                 **({'staleReason': cp['staleReason']} if cp.get('staleReason') else {})}
                for cp in self.checkpoints]}
        if op == 'control.checkpoint':
            _exact(payload, (), ('label',))
            if not isinstance(payload.get('label', ''), str):
                _fail('invalid checkpoint label')
            return self._checkpoint(payload.get('label', 'manual'))
        if op == 'control.rollback':
            _exact(payload, (), ('checkpointId',))
            return self.rollback(payload.get('checkpointId'))
        if op == 'view.get':
            _exact(payload, ())
            return self._view()
        if op == 'view.set':
            _exact(payload, ('changes',))
            return self._set_view(payload['changes'])
        if op == 'view.focus':
            _exact(payload, ('targets',), ('padding',))
            padding = payload.get('padding')
            if padding is not None:
                if isinstance(padding, bool) or not isinstance(padding, (int, float)) or not math.isfinite(padding) or not 0 < padding <= 10:
                    _fail('invalid focus padding')
            return self._set_view(self._focus(payload['targets'], padding))
        if op == 'view.preset':
            _exact(payload, ('preset',), ('target',))
            changes = {'rotation': list(_preset_rotation(payload['preset']))}
            if 'target' in payload:
                target = payload['target']
                changes.update(self._focus(None if target in (None, 'all', 'global') else [target]))
            return self._set_view(changes)
        _fail('unsupported command')
