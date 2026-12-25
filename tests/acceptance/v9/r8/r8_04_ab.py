"""K-03 local refine comparison on the locked R7 realistic split asset.

Both routes start from the exact same baseline file and fixed, source-image-
registered bilateral lower-rim skin strip. A edits coordinates with Jacobi
Laplacian smoothing; B invokes Blender's native Sculpt SMOOTH brush operator.
No remesh, UV edit, material edit, mesh transfer, or synthetic defect injection.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
import traceback

import bpy
import numpy as np
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
from mathutils.bvhtree import BVHTree

LOCKED_SHA = '22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'
EXPECTED = {'SKIN': 3786712, 'HAIR': 2865486, 'CLOTHING': 1461822, 'SHOES': 419184,
            'ORNAMENT': 55167, 'EYE_L': 8429, 'EYE_R': 7860, 'GLASSES': 39422}
CENTER = (0.06, 0.003, 0.403)
ORTHO = 0.095
RES = 1024
# Observed trough contours in R7's registered hidden-frame closeup. Coordinates
# use top-left image origin. Endpoints stop short of the eye corners and bridge.
PATHS = [np.array([(222,643),(250,652),(280,658),(310,655),(340,645),(370,630),(397,608),(416,585)], float),
         np.array([(607,590),(627,612),(653,631),(682,646),(713,655),(745,659),(775,654),(798,646)], float)]
RADIUS_PX = 26.0
X_MIN = 0.025


def dump(path, data):
    Path(path).write_text(json.dumps(data, indent=2, sort_keys=True)+'\n', encoding='utf-8')


def file_hash(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def digest(array):
    return hashlib.sha256(np.ascontiguousarray(array)).hexdigest()


def field(collection, prop, width=1, dtype=np.int32):
    data = np.empty((len(collection), width), dtype=dtype)
    collection.foreach_get(prop, data.ravel())
    return data


def coordinates(mesh):
    return field(mesh.vertices, 'co', 3, np.float32)


def put_coords(mesh, values):
    mesh.vertices.foreach_set('co', np.ascontiguousarray(values).ravel())
    mesh.update()
    bpy.context.view_layer.update()


def world_coords(obj, coords):
    matrix = np.array(obj.matrix_world)
    return (coords @ matrix[:3,:3].T + matrix[:3,3]).astype(np.float32)


def pixels(world):
    return np.column_stack(((world[:,1]-CENTER[1])*RES/ORTHO+RES/2,
                            (CENTER[2]-world[:,2])*RES/ORTHO+RES/2))


def unproject(pixel, x=0.06):
    return Vector((x, CENTER[1]+(pixel[0]-RES/2)*ORTHO/RES,
                   CENTER[2]-(pixel[1]-RES/2)*ORTHO/RES))


def path_distance(xy):
    d2 = np.full(len(xy), np.inf, dtype=np.float32)
    for path in PATHS:
        for p,q in zip(path[:-1], path[1:]):
            v = (q-p).astype(np.float32)
            delta = xy-p.astype(np.float32)
            fraction = np.clip((delta @ v)/(v@v), 0, 1)
            diff = delta - fraction[:,None]*v
            d2 = np.minimum(d2, np.einsum('ij,ij->i', diff, diff))
    return np.sqrt(d2)


def material_digest(me):
    # Slot order and full face-material assignments, shader graph connections,
    # socket defaults and referenced packed image identity/content.
    desc = []
    for m in me.materials:
        if not m:
            desc.append(None)
            continue
        nodes = []
        if m.use_nodes:
            for n in sorted(m.node_tree.nodes, key=lambda node: node.name):
                item = {'name': n.name, 'type': n.bl_idname}
                defaults = {}
                for socket in n.inputs:
                    if not hasattr(socket, 'default_value'):
                        continue
                    v = socket.default_value
                    if isinstance(v, (int,float,str,bool)):
                        defaults[socket.identifier] = v
                    elif hasattr(v, '__len__'):
                        defaults[socket.identifier] = list(v)
                item['defaults'] = defaults
                img = getattr(n, 'image', None)
                if img:
                    item['image'] = {'name': img.name, 'size': list(img.size), 'colorspace': img.colorspace_settings.name,
                                     'packedSha': hashlib.sha256(img.packed_file.data).hexdigest() if img.packed_file else None,
                                     'filepath': None if img.packed_file else bpy.path.abspath(img.filepath)}
                nodes.append(item)
        desc.append({'name': m.name, 'diffuse': list(m.diffuse_color), 'roughness': m.roughness,
                     'metallic': m.metallic, 'nodes': nodes,
                     'links': sorted((l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier)
                                     for l in m.node_tree.links) if m.use_nodes else []})
    h = hashlib.sha256(json.dumps(desc, sort_keys=True).encode())
    h.update(field(me.polygons, 'material_index'))
    return h.hexdigest()


def scene_hashes():
    data = {}
    for obj in sorted(bpy.context.scene.objects, key=lambda obj: obj.name):
        if obj.type != 'MESH':
            continue
        me = obj.data
        topology = hashlib.sha256()
        for prop in ('loop_start','loop_total'):
            topology.update(field(me.polygons, prop))
        topology.update(field(me.loops, 'vertex_index'))
        topology.update(field(me.edges, 'vertices', 2))
        uv = hashlib.sha256()
        for layer in me.uv_layers:
            uv.update(layer.name.encode())
            uv.update(field(layer.data, 'uv', 2, np.float32))
        data[obj.name] = {'vertices':len(me.vertices), 'faces':len(me.polygons),
                          'coordsSha256':digest(coordinates(me)), 'topologySha256':topology.hexdigest(),
                          'uvSha256':uv.hexdigest(), 'materialsSha256':material_digest(me),
                          'matrixWorld':np.array(obj.matrix_world).tolist(),
                          'parent':obj.parent.name if obj.parent else None}
    return data


def local_geometry(obj, before, mask):
    """Build only source-indexed nearby triangles and target adjacency."""
    me = obj.data
    tri = field(me.loops, 'vertex_index').reshape(-1, 3)
    if len(tri) != len(me.polygons):
        raise ValueError('expected triangular R7 mesh')
    w = world_coords(obj, before)
    xy = pixels(w)
    local_v = (w[:,0] > X_MIN-.005) & (xy[:,0]>150) & (xy[:,0]<865) & (xy[:,1]>515) & (xy[:,1]<735)
    face_ids = np.flatnonzero(local_v[tri].any(axis=1))
    t = tri[face_ids]
    used, inv = np.unique(t.ravel(), return_inverse=True)
    local_t = inv.reshape(-1,3).astype(np.int32)
    affected = mask[t].any(axis=1)
    edges = np.unique(np.sort(np.concatenate((t[:,[0,1]],t[:,[1,2]],t[:,[2,0]])), axis=1), axis=0)
    edges = np.concatenate((edges,edges[:,::-1]))
    edges = edges[mask[edges[:,0]]]
    target = np.flatnonzero(mask)
    owner = np.searchsorted(target, edges[:,0])
    count = np.bincount(owner, minlength=len(target))
    if (count == 0).any():
        raise ValueError('isolated target vertex')
    return dict(face_ids=face_ids, triangles=local_t, used=used, affected=affected,
                target=target, neighbor=edges[:,1], owner=owner, count=count)


def means(coords, geo):
    return np.column_stack([np.bincount(geo['owner'], weights=coords[geo['neighbor'],j], minlength=len(geo['target']))
                            / geo['count'] for j in range(3)])


def polyline_samples():
    for path in PATHS:
        for p,q in zip(path[:-1],path[1:]):
            delta=q-p
            n = math.ceil(np.linalg.norm(delta)/4)
            normal = np.array([-delta[1],delta[0]])/np.linalg.norm(delta)
            for f in np.linspace(0, 1, n, endpoint=False):
                yield p+f*delta, normal


def measure(obj, coords, geo):
    w = world_coords(obj, coords)
    local = w[geo['used']]
    tri = geo['triangles']
    tree = BVHTree.FromPolygons(local.tolist(), tri.tolist(), all_triangles=True, epsilon=0)
    # Actual frontal skin depth at the annotated defect path versus two flanks
    # beyond the protected-band edge, independently of tessellation density.
    residual = []
    for p,normal in polyline_samples():
        hits = []
        for xy in (p-40*normal,p,p+40*normal):
            ray = tree.ray_cast(unproject(xy,x=.12), Vector((-1,0,0)), .11)
            hits.append(ray[0].x if ray[0] is not None else None)
        if all(v is not None for v in hits):
            residual.append(1000*((hits[0]+hits[2])/2 - hits[1]))
    residual = np.asarray(residual)
    if not residual.size:
        raise RuntimeError('no valid source-registered depth probes')
    lap = np.linalg.norm(coords[geo['target']]-means(coords,geo),axis=1)*1000
    diffs = local[tri[:,1]]-local[tri[:,0]]
    area = np.linalg.norm(np.cross(diffs,local[tri[:,2]]-local[tri[:,0]]),axis=1)*.5
    pairs = np.asarray(tree.overlap(tree), dtype=np.int32).reshape(-1,2)
    if len(pairs):
        pairs = pairs[(pairs[:,0]<pairs[:,1]) & (geo['affected'][pairs[:,0]]|geo['affected'][pairs[:,1]])]
        shared = (tri[pairs[:,0],:,None]==tri[pairs[:,1],None,:]).any(axis=(1,2))
        pairs = pairs[~shared]
    hit_ids = set(map(tuple, geo['face_ids'][pairs].tolist()))
    glasses = bpy.data.objects['GLASSES']
    glasses_world = world_coords(glasses, coordinates(glasses.data))
    glasses_tri = field(glasses.data.loops,'vertex_index').reshape(-1,3)
    glasses_tree = BVHTree.FromPolygons(glasses_world.tolist(),glasses_tri.tolist(),all_triangles=True,epsilon=0)
    contact = np.asarray(tree.overlap(glasses_tree),dtype=np.int32).reshape(-1,2)
    contact = contact[geo['affected'][contact[:,0]]]
    contact_ids = set(zip(geo['face_ids'][contact[:,0]].tolist(),contact[:,1].tolist()))
    result = {'validDepthProbes':len(residual), 'depthDeficitMeanMm':float(residual.mean()),
              'depthDeficitPositiveMeanMm':float(np.maximum(residual,0).mean()),
              'depthDeficitP95Mm':float(np.percentile(residual,95)), 'depthDeficitMaxMm':float(residual.max()),
              'laplacianRmsMm':float(np.sqrt(np.mean(lap**2))), 'laplacianP95Mm':float(np.percentile(lap,95)),
              'affectedFaceCount':int(geo['affected'].sum()), 'localFaceCount':len(tri),
              'nearZeroAreaAffectedFaces':int((area[geo['affected']]<1e-12).sum()),
              'nonAdjacentOverlapPairs':len(hit_ids),'glassesSkinOverlapPairs':len(contact_ids)}
    return result, hit_ids, contact_ids


def script_smooth(before, geo):
    final = before.copy()
    ids = geo['target']
    # Jacobi iterations with a fixed protected boundary. Cap max correction to
    # 1.5 mm per vertex to avoid large displacement of the surrounding cheek.
    for _ in range(50):
        desired = final[ids]*.3 + means(final,geo)*.7
        delta = desired-before[ids]
        displacement = np.linalg.norm(delta,axis=1)
        scale = np.minimum(1., .0015/np.maximum(displacement,1e-15))
        final[ids] = before[ids]+delta*scale[:,None]
    return final


def native_smooth(obj, mesh, mask, out, index, strength, passes, steps_per_segment):
    """The R6 native operator (data stroke, real VIEW_3D/WINDOW override)."""
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    rv = area.spaces.active.region_3d
    rv.view_location = Vector((.06,.003,.39))
    rv.view_rotation = Vector((1,0,0)).to_track_quat('Z','Y')
    rv.view_distance = .125
    rv.view_perspective = 'ORTHO'
    area.spaces.active.shading.type = 'SOLID'
    area.spaces.active.overlay.show_overlays = False
    ctx = dict(window=win,screen=win.screen,area=area,region=region,object=obj,active_object=obj)
    for previous in bpy.context.view_layer.objects:
        if previous.select_get():
            previous.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    hidden = {o.name: o.hide_get() for o in bpy.context.scene.objects if o.type == 'MESH' and o != obj}
    for name in hidden:
        bpy.data.objects[name].hide_set(True)
    attr = mesh.attributes.get('.sculpt_mask')
    if attr:
        prior = field(attr.data, 'value', 1, np.float32).ravel()
    else:
        prior = None
        attr = mesh.attributes.new(name='.sculpt_mask', type='FLOAT', domain='POINT')
    attr.data.foreach_set('value', (~mask).astype(np.float32))
    mesh.update()
    rec = {'index':index, 'background':bpy.app.background, 'operator':'bpy.ops.sculpt.brush_stroke',
           'viewportPx':[region.width,region.height], 'protectedVertices':int((~mask).sum()), 'stage':'setup'}
    receipt = out/f'B_stroke_{index}.json'
    with bpy.context.temp_override(**ctx):
        if bpy.ops.ed.undo_push.poll():
            rec['undoPush'] = sorted(bpy.ops.ed.undo_push(message='R8-04 before native stroke'))
        bpy.ops.object.mode_set(mode='SCULPT')
        settings = bpy.context.tool_settings.sculpt
        brush = settings.brush
        if brush is None:
            brush = bpy.data.brushes.new('R8_04_Smooth', mode='SCULPT')
            settings.brush = brush
        brush.sculpt_brush_type = 'SMOOTH'
        brush.strength = strength
        for name in ('use_pressure_strength','use_pressure_size'):
            if hasattr(brush,name):
                setattr(brush,name,False)
        for name in ('use_symmetry_x','use_symmetry_y','use_symmetry_z'):
            setattr(settings,name,False)
        rv.update()
        # Set size from projected fixed physical radius, avoiding reliance on
        # arbitrary viewport zoom or silently changing the editable mask.
        center_px = location_3d_to_region_2d(region, rv, unproject((512,650)))
        radius_px = location_3d_to_region_2d(region,rv,unproject((512+RADIUS_PX,650)))
        if center_px is None or radius_px is None:
            raise RuntimeError('viewport projection unavailable')
        brush.size = max(10,min(200,round((center_px-radius_px).length*2.2)))
        rec.update(brush=brush.name, brushType=brush.sculpt_brush_type, strength=brush.strength,
                   size=brush.size, viewLocation=list(rv.view_location), viewRotation=list(rv.view_rotation),
                   viewDistance=rv.view_distance, poll=bpy.ops.sculpt.brush_stroke.poll(), stage='before_operator')
        scans = []
        for _ in range(passes):
            for path in PATHS:
                points = []
                for p,q in zip(path[:-1],path[1:]):
                    for f in np.linspace(0,1,steps_per_segment,endpoint=False):
                        px = location_3d_to_region_2d(region,rv,unproject(p+f*(q-p)))
                        if px is None or not (0<=px.x<region.width and 0<=px.y<region.height):
                            raise RuntimeError('projected stroke outside VIEW_3D WINDOW')
                        points.append([float(px.x/region.width),float(px.y/region.height)])
                scans.append(points)
        rec['normalizedStrokes'] = scans
        rec['strokeElements'] = sum(map(len,scans))
        dump(receipt,rec)
        if not rec['poll']:
            raise RuntimeError('native sculpt brush_stroke poll false')
        start = time.perf_counter()
        results = []
        for points in scans:
            elements = []
            for k,(u,v) in enumerate(points):
                xy = (u*region.width,v*region.height)
                elements.append({'name':'r8_04.stroke','mouse':xy,'mouse_event':xy,'location':(0.,0.,0.),
                                 'size':float(brush.size),'pressure':1.,'time':float(k),'x_tilt':0.,'y_tilt':0.,
                                 'is_start':k==0})
            results.append(sorted(bpy.ops.sculpt.brush_stroke(stroke=elements,override_location=True)))
        rec.update(operatorResults=results, operatorElapsedS=time.perf_counter()-start, stage='after_operator')
        dump(receipt,rec)
        bpy.ops.object.mode_set(mode='OBJECT')
    if prior is None:
        mesh.attributes.remove(mesh.attributes['.sculpt_mask'])
    else:
        mesh.attributes['.sculpt_mask'].data.foreach_set('value',prior)
    for name,value in hidden.items():
        bpy.data.objects[name].hide_set(value)
    mesh.update()
    bpy.context.view_layer.update()
    return rec


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('baseline', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('route', choices=('A','B'))
    parser.add_argument('--strength',type=float,default=1.)
    parser.add_argument('--passes',type=int,default=12)
    parser.add_argument('--steps-per-segment',type=int,default=16)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    args.out.mkdir(parents=True,exist_ok=True)
    assert file_hash(args.baseline) == LOCKED_SHA
    bpy.ops.wm.open_mainfile(filepath=str(args.baseline), load_ui=False, use_scripts=False)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.context.scene.render.threads_mode = 'FIXED'
    bpy.context.scene.render.threads = 2
    obj=bpy.data.objects['SKIN']
    mesh=obj.data
    assert {o.name:len(o.data.polygons) for o in bpy.context.scene.objects if o.type=='MESH'} == EXPECTED
    assert mesh.users == 1
    before=coordinates(mesh)
    world=world_coords(obj,before)
    xy=pixels(world)
    candidate=(world[:,0]>X_MIN) & (xy[:,0]>150) & (xy[:,0]<865) & (xy[:,1]>515) & (xy[:,1]<735)
    mask=np.zeros(len(before),dtype=bool)
    mask[candidate]=path_distance(xy[candidate])<=RADIUS_PX
    geo=local_geometry(obj,before,mask)
    metric, baseline_pairs, baseline_contact=measure(obj,before,geo)
    hashes_before=scene_hashes()
    record={'route':args.route,'baselineSha256':LOCKED_SHA, 'baselineFile':str(args.baseline),
            'blenderVersion':bpy.app.version_string,'background':bpy.app.background,'hashesBefore':hashes_before,
            'mask':{'source':'R7-02 hidden frame closeup registered 1024px, lower rims',
                    'center':CENTER,'orthoScale':ORTHO,'paths':[p.tolist() for p in PATHS],
                    'radiusPx':RADIUS_PX,'xMin':X_MIN,'targetVertices':int(mask.sum()),
                    'protectedVertices':int((~mask).sum()),'idsSha256':digest(np.flatnonzero(mask))},
            'baselineMetric':metric,'replays':[],
            'nativeDose':{'strength':args.strength,'passes':args.passes,'stepsPerSegment':args.steps_per_segment} if args.route=='B' else None}
    np.save(args.out/'mask_vertex_ids.npy',np.flatnonzero(mask))
    dump(args.out/'baseline.json',record)
    print('BASELINE',json.dumps(record['mask']),json.dumps(metric),flush=True)
    for run in range(1,3):
        start=time.perf_counter()
        if args.route=='A':
            put_coords(mesh,script_smooth(before,geo))
            brush=None
        else:
            brush=native_smooth(obj,mesh,mask,args.out,run,args.strength,args.passes,args.steps_per_segment)
        elapsed=time.perf_counter()-start
        after=coordinates(mesh)
        d=np.linalg.norm(after-before,axis=1)*1000
        current,pairs,contact=measure(obj,after,geo)
        hashes_after=scene_hashes()
        same_non_target={k:v==hashes_before[k] for k,v in hashes_after.items() if k!='SKIN'}
        hash_preserved={k:hashes_before['SKIN'][k]==hashes_after['SKIN'][k] for k in hashes_before['SKIN'] if k!='coordsSha256'}
        result={'replay':run,'elapsedS':elapsed,'operatorElapsedS':brush['operatorElapsedS'] if brush else None,
                'metric':current,'newOverlapPairs':len(pairs-baseline_pairs),'removedOverlapPairs':len(baseline_pairs-pairs),
                'newGlassesSkinOverlapPairs':len(contact-baseline_contact),'removedGlassesSkinOverlapPairs':len(baseline_contact-contact),
                'coordsSha256':digest(after),'targetChangedVertices':int((d[mask]>1e-5).sum()),
                'protectedChangedVerticesExact':int(np.any(after[~mask]!=before[~mask],axis=1).sum()),
                'protectedMaxDisplacementMm':float(d[~mask].max()), 'protectedP95DisplacementMm':float(np.percentile(d[~mask],95)),
                'targetMaxDisplacementMm':float(d[mask].max()), 'targetP95DisplacementMm':float(np.percentile(d[mask],95)),
                'hashesAfter':hashes_after,'nonTargetObjectPreservation':same_non_target,
                'targetNonCoordinatePreservation':hash_preserved}
        record['replays'].append(result)
        dump(args.out/'report.json',record)
        print('REPLAY',run, json.dumps({k:v for k,v in result.items() if k!='hashesAfter'}),flush=True)
        if run==1:
            saved=args.out/f'{args.route}.blend'
            bpy.ops.wm.save_as_mainfile(filepath=str(saved),compress=True)
            record['asset']={'path':str(saved),'sha256':file_hash(saved)}
            put_coords(mesh,before)
        else:
            record['repeatExactCoords']=record['replays'][0]['coordsSha256']==result['coordsSha256']
        dump(args.out/'report.json',record)
    print('R8_04_COMPLETE',args.route,flush=True)


if __name__=='__main__':
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(1)
    else:
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)
