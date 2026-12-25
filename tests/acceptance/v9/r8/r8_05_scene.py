"""Read-only scene audit and four-view renderer for R8-05; launched by r8_05_run.py."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view


ROOT = Path(__file__).resolve().parents[4]
R5_PARAMS = ROOT / "tests/acceptance/evidence/v9/r5-scene/scene-lighting-params.json"
RUN = ROOT / "tests/acceptance/runs/v9-r7-03"


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def box(obj):
    points = [obj.matrix_world @ Vector(p) for p in obj.bound_box]
    return [[min(p[axis] for p in points) for axis in range(3)],
            [max(p[axis] for p in points) for axis in range(3)]]


def union_box(boxes):
    return [[min(b[0][axis] for b in boxes) for axis in range(3)],
            [max(b[1][axis] for b in boxes) for axis in range(3)]]


def light_record(obj):
    data = obj.data
    return {"name": obj.name, "type": data.type, "energy": data.energy, "color": list(data.color),
            "location": list(obj.matrix_world.translation), "rotationEuler": list(obj.matrix_world.to_euler()),
            "size": getattr(data, "size", None), "angle": getattr(data, "angle", None),
            "hideRender": obj.hide_render}


def camera_record(obj):
    return {"name": obj.name, "type": obj.data.type, "location": list(obj.matrix_world.translation),
            "rotationEuler": list(obj.matrix_world.to_euler()), "lens": obj.data.lens,
            "sensorFit": obj.data.sensor_fit, "sensorWidth": obj.data.sensor_width, "sensorHeight": obj.data.sensor_height,
            "shiftX": obj.data.shift_x, "shiftY": obj.data.shift_y, "orthoScale": obj.data.ortho_scale,
            "clipStart": obj.data.clip_start, "clipEnd": obj.data.clip_end}


def image_record(image):
    packed = bool(image.packed_file) or bool(image.packed_files)
    path = bpy.path.abspath(image.filepath, library=image.library) if image.filepath else None
    disk_exists = Path(path).is_file() if path else False
    external = image.source in ("FILE", "MOVIE", "SEQUENCE", "TILED") and not packed
    return {"name": image.name, "source": image.source, "packed": packed, "path": path,
            "diskExists": disk_exists, "externalDependency": external,
            "loadedSize": list(image.size), "missingExternal": external and not disk_exists}


def upstream(socket, visited):
    for link in socket.links:
        node = link.from_node
        if node in visited:
            continue
        visited.add(node)
        for inp in node.inputs:
            upstream(inp, visited)


def mat_record(mat):
    tree = mat.node_tree if mat.use_nodes else None
    nodes = list(tree.nodes) if tree else []
    outputs = [n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output]
    reachable = set()
    surface_linked = False
    for output in outputs:
        surface = output.inputs.get("Surface")
        if surface and surface.is_linked:
            surface_linked = True
            upstream(surface, reachable)
    base = []
    base_upstream = set()
    for node in nodes:
        if node.type == "BSDF_PRINCIPLED":
            sock = node.inputs.get("Base Color")
            color = list(sock.default_value[:3])
            luma = sum(c * weight for c, weight in zip(color, (0.2126, 0.7152, 0.0722)))
            base.append({"node": node.name, "rgba": list(sock.default_value), "linked": sock.is_linked,
                         "reachable": node in reachable, "linearLuma": luma,
                         "nearBlackConstant": node in reachable and not sock.is_linked and luma <= 0.02})
            if node in reachable:
                upstream(sock, base_upstream)
    images = []
    ramps = []
    for node in nodes:
        if node.type == "TEX_IMAGE":
            images.append({"node": node.name, "reachableFromSurface": node in reachable,
                           "image": image_record(node.image) if node.image else None})
        elif node.type == "VALTORGB":
            outputs = []
            for element in node.color_ramp.elements:
                luma = sum(c * w for c, w in zip(element.color[:3], (0.2126, 0.7152, 0.0722)))
                outputs.append({"position": element.position, "rgba": list(element.color), "linearLuma": luma})
            ramps.append({"node": node.name, "reachableFromSurface": node in reachable,
                          "upstreamOfBaseColor": node in base_upstream, "stops": outputs})
    # Detect nested group texture nodes separately; surface reachability of a nested image is not assumed.
    nested = []
    def visit_groups(tree, prefix, seen):
        for node in tree.nodes:
            if node.type == "GROUP" and node.node_tree and node.node_tree not in seen:
                visit_groups(node.node_tree, prefix + node.name + "/", seen | {node.node_tree})
            elif prefix and node.type == "TEX_IMAGE":
                nested.append({"node": prefix + node.name, "image": image_record(node.image) if node.image else None})
    if tree:
        visit_groups(tree, "", {tree})
    return {"name": mat.name, "useNodes": mat.use_nodes, "diffuseColor": list(mat.diffuse_color),
            "nodeCount": len(nodes), "nodeTypes": dict(Counter(n.type for n in nodes)),
            "surfaceLinked": surface_linked, "principled": base, "textureNodes": images,
            "colorRamps": ramps, "nestedTextureNodes": nested, "library": mat.library.filepath if mat.library else None}


def audit(scene, path):
    meshes = [o for o in scene.objects if o.type == "MESH"]
    mesh_rows = []
    mats = set()
    for obj in meshes:
        slots = [s.material for s in obj.material_slots]
        mats.update(m for m in slots if m)
        used = Counter(p.material_index for p in obj.data.polygons)
        missing = sum(count for idx, count in used.items() if idx >= len(slots) or slots[idx] is None)
        mesh_rows.append({"name": obj.name, "bounds": box(obj), "hideRender": obj.hide_render,
                          "polygons": len(obj.data.polygons), "slots": [m.name if m else None for m in slots],
                          "usedSlotFaces": dict(used), "missingMaterialFaces": missing})
    materials = sorted((mat_record(mat) for mat in mats), key=lambda m: m["name"])
    tex = [n for m in materials for n in m["textureNodes"] + m["nestedTextureNodes"]]
    img = [image_record(i) for i in bpy.data.images]
    world = []
    if scene.world and scene.world.use_nodes:
        for n in scene.world.node_tree.nodes:
            if n.type == "BACKGROUND":
                world.append({"strength": n.inputs["Strength"].default_value,
                              "color": list(n.inputs["Color"].default_value)})
    counts = {"objects": len(scene.objects), "byType": dict(Counter(o.type for o in scene.objects)),
              "meshMaterialSlots": sum(len(m["slots"]) for m in mesh_rows), "materialsUsed": len(materials),
              "emptySlots": sum(m["slots"].count(None) for m in mesh_rows),
              "meshesMissingMaterial": sum(m["missingMaterialFaces"] > 0 for m in mesh_rows),
              "facesMissingMaterial": sum(m["missingMaterialFaces"] for m in mesh_rows),
              "nodes": sum(m["nodeCount"] for m in materials),
              "materialSurfaceUnlinked": sum(m["useNodes"] and not m["surfaceLinked"] for m in materials),
              "nonNodeMaterials": sum(not m["useNodes"] for m in materials),
              "nearBlackConstantPrincipledMaterials": sum(any(n["nearBlackConstant"] for n in m["principled"]) for m in materials),
              "nearBlackStoredBaseColorMaterials": sum(any(n["linearLuma"] <= 0.02 for n in m["principled"]) for m in materials),
              "nearBlackRampStopMaterials": sum(any(s["linearLuma"] <= 0.02 for r in m["colorRamps"] for s in r["stops"]) for m in materials),
              "nearBlackBaseColorRampStopMaterials": sum(any(s["linearLuma"] <= 0.02 for r in m["colorRamps"] if r["upstreamOfBaseColor"] for s in r["stops"]) for m in materials),
              "imageTextureNodes": len(tex), "imageNodesUnset": sum(t["image"] is None for t in tex),
              "imageNodesDisconnected": sum(t.get("reachableFromSurface") is False for t in tex),
              "imageNodesMissingExternal": sum(bool(t["image"] and t["image"]["missingExternal"]) for t in tex),
              "externalImages": sum(i["externalDependency"] for i in img),
              "externalLibraries": len(bpy.data.libraries)}
    return {"blend": str(path), "sha256": sha(path), "blender": bpy.app.version_string, "counts": counts,
            "bounds": union_box([m["bounds"] for m in mesh_rows if not m["hideRender"]]),
            "meshes": mesh_rows, "materials": materials, "images": img,
            "lights": [light_record(o) for o in scene.objects if o.type == "LIGHT"],
            "cameras": [camera_record(o) for o in scene.objects if o.type == "CAMERA"],
            "activeCamera": scene.camera.name if scene.camera else None, "worldBackground": world,
            "render": {"engine": scene.render.engine, "filmTransparent": scene.render.film_transparent,
                       "resolution": [scene.render.resolution_x, scene.render.resolution_y],
                       "viewTransform": scene.view_settings.view_transform},
            "libraries": [{"path": l.filepath, "absolute": bpy.path.abspath(l.filepath)} for l in bpy.data.libraries]}


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def apply_target_light(scene, params):
    target = params["targetLight"]
    studio = params["studio"]["lights"]
    for name, spec in studio.items():
        obj = scene.objects.get(name)
        if obj is None or obj.type != "LIGHT" or obj.data.type != spec["type"]:
            raise RuntimeError(f"expected original R5 studio light {name}")
        if (obj.location - Vector(spec["location"])).length > 0.001 or abs(obj.data.size - spec["size"]) > 0.001:
            raise RuntimeError(f"original R5 studio rig differs: {name}")
        obj.data.energy = target[name]["energy"]
        obj.data.color = target[name]["color"]
    if {o.name for o in scene.objects if o.type == "LIGHT"} != set(studio):
        raise RuntimeError("unexpected extra source lights")
    sun_spec = target["Target.Sun"]
    data = bpy.data.lights.new("Target.Sun", "SUN")
    data.energy = sun_spec["energy"]
    data.color = sun_spec["color"]
    data.angle = sun_spec["angle"]
    sun = bpy.data.objects.new("Target.Sun", data)
    scene.collection.objects.link(sun)
    sun.location = sun_spec["location"]
    sun.rotation_euler = Vector(sun_spec["travelDirection"]).normalized().to_track_quat("-Z", "Y").to_euler()
    if not scene.world or not scene.world.use_nodes:
        raise RuntimeError("R5 world background missing")
    bg = [n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"]
    if len(bg) != 1:
        raise RuntimeError("expected one R5 world background")
    bg[0].inputs["Strength"].default_value = target["world"]["strength"]
    bg[0].inputs["Color"].default_value = (*target["world"]["color"], 1.0)
    bpy.context.view_layer.update()
    return {"source": str(R5_PARAMS), "sourceSha256": sha(R5_PARAMS), "recipe": target,
            "areaRigSource": studio, "actualLights": [light_record(o) for o in scene.objects if o.type == "LIGHT"],
            "actualWorld": {"strength": bg[0].inputs["Strength"].default_value,
                            "color": list(bg[0].inputs["Color"].default_value)}}


def corners(bounds):
    return [Vector((x, y, z)) for x in (bounds[0][0], bounds[1][0])
            for y in (bounds[0][1], bounds[1][1]) for z in (bounds[0][2], bounds[1][2])]


def frame_camera(scene, cam, loc, target, lens, view_type="PERSP", fit_bounds=None):
    cam.data.type = view_type
    cam.location = loc
    look_at(cam, target)
    cam.data.lens = lens
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.shift_x = cam.data.shift_y = 0
    bpy.context.view_layer.update()
    if view_type == "ORTHO":
        inv = cam.matrix_world.inverted()
        points = [inv @ p for p in corners(fit_bounds)]
        cam.data.ortho_scale = 2.20 * max(max(abs(p.x), abs(p.y)) for p in points)
    elif fit_bounds is not None:
        # Move on the selected ray until the representative AABB is inside a 10% margin.
        for _ in range(30):
            coords = [world_to_camera_view(scene, cam, p) for p in corners(fit_bounds)]
            if all(p.z > 0 and 0.10 <= p.x <= 0.90 and 0.10 <= p.y <= 0.90 for p in coords):
                break
            cam.location = Vector(target) + (cam.location - Vector(target)) * 1.10
            bpy.context.view_layer.update()
    bpy.context.view_layer.update()
    result = camera_record(cam)
    result["target"] = list(target)
    return result


CLOSEUP_PREFIXES = {
    "classroom": ("Desk.3.2.", "Chair.3.2.", "Fix.ChairArmPost.3.2"),
    "canteen": ("PanelItem.蓝橘连体餐桌椅.0.2.", "Fix.CanteenPedestal.0.2", "Fix.CanteenPedestal.Base.0.2"),
    "dorm-building": ("PanelItem.公共洗漱槽.2", "WashTap.2", "PanelItem.饮水机"),
    "dorm-interior": ("PanelItem.上床下桌.2.",),
    "sports-field": ("PanelItem.户外篮球架.1.", "Fix.BackboardArm.1.", "Fix.RimMount.1"),
    "teaching-building": ("PanelItem.楼层外挂楼梯", "StairStep.", "Fix.StairRiser."),
}


def render_views(name, scene, audit_report, dest):
    params = json.loads(R5_PARAMS.read_text(encoding="utf-8"))["scenes"][name]
    light = apply_target_light(scene, params)
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = 24
    # EEVEE has no independent RNG seed in versions that expose no seed property.
    # Record actual support and set the shared Cycles seed for configuration provenance.
    scene.cycles.seed = 0
    eevee_seed = None
    if hasattr(scene.eevee, "seed"):
        scene.eevee.seed = 0
        eevee_seed = scene.eevee.seed
    scene.view_settings.view_transform = "AgX"
    scene.render.resolution_x = scene.render.resolution_y = 1024
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.render.film_transparent = True
    cam = scene.camera
    if cam is None:
        raise RuntimeError("R7 fixed scene has no camera")
    bounds = audit_report["bounds"]
    lo, hi = map(Vector, bounds)
    center, span = (lo + hi) / 2, hi - lo
    floor_rows = [m for m in audit_report["meshes"] if m["name"] in ("Scene.Floor", "Room.Floor")]
    floor_z = max(m["bounds"][1][2] for m in floor_rows)
    matched = [m for m in audit_report["meshes"] if m["name"].startswith(CLOSEUP_PREFIXES[name])]
    if not matched:
        raise RuntimeError(f"closeup representative group missing in {name}")
    local = union_box([m["bounds"] for m in matched])
    local_center = (Vector(local[0]) + Vector(local[1])) / 2
    local_span = (Vector(local[1]) - Vector(local[0])).length
    # Front opening is negative Y in all six R5 scenes. Sports stands occupy the front,
    # so use the open right side at eye height to reveal the court equipment.
    low_loc = Vector((center.x + 0.08 * span.x, lo.y - 0.20 * span.y, floor_z + 1.6))
    low_target = Vector((center.x, center.y + 0.15 * span.y, floor_z + 1.15))
    if name == "sports-field":
        low_loc = Vector((hi.x + 0.18 * span.x, center.y - 0.10 * span.y, floor_z + 1.6))
        low_target = Vector((center.x, center.y, floor_z + 1.15))
    local_dir = Vector((0.38, -1.0, 0.45)).normalized()
    if name == "teaching-building":
        local_dir = Vector((0.9, -1.0, 0.55)).normalized()
    local_loc = local_center + local_dir * max(1.8, local_span * 1.2)
    iso = params["camera"]["views"]["iso"]
    views = [
        ("same-camera", Vector(iso["location"]), Vector(iso["target"]), iso["lens"], "PERSP", None),
        ("top-axon", center + Vector((0, -0.28 * span.y, 1.8 * max(span))), center, 42, "ORTHO", bounds),
        ("eye-low", low_loc, low_target, 30, "PERSP", None),
        ("detail", local_loc, local_center, 50, "PERSP", local),
    ]
    report = {"scene": name, "sourceBlend": audit_report["blend"], "sourceSha256": audit_report["sha256"],
              "lighting": light, "bounds": bounds, "localGroup": [m["name"] for m in matched],
              "localBounds": local, "floorZ": floor_z, "views": {},
              "settings": {"engine": scene.render.engine, "backendArgument": "--gpu-backend opengl",
                           "resolution": [1024, 1024], "samples": scene.eevee.taa_render_samples,
                           "seedRequested": 0, "eeveeSeedProperty": eevee_seed,
                           "cyclesSeedPropertyUnusedByEEVEE": scene.cycles.seed,
                           "viewTransform": scene.view_settings.view_transform, "look": scene.view_settings.look,
                           "exposure": scene.view_settings.exposure, "gamma": scene.view_settings.gamma,
                           "transparentBackground": scene.render.film_transparent, "frame": scene.frame_current},
              "sameCameraMethod": "R5 exact camera position, target and lens; same 36 mm horizontal sensor fit. Square output extends vertical FOV. The central 1024x576 region can be matched to the old 1280x720 frame resized to 1024x576."}
    for key, location, target, lens, kind, fit in views:
        camera = frame_camera(scene, cam, location, target, lens, kind, fit)
        scene.render.filepath = str(dest / (key + ".png"))
        report["views"][key] = {"camera": camera, "file": key + ".png", "status": "started"}
        dump(dest / "render.json", report)
        bpy.ops.render.render(write_still=True)
        file = dest / (key + ".png")
        report["views"][key].update(status="rendered", sha256=sha(file))
        dump(dest / "render.json", report)
        print("R8_05_RENDERED", name, key, flush=True)


def repair_rims(scene, source, dest):
    sys.path.insert(0, str(ROOT / "tests/acceptance/v9/r7"))
    import r7_03_common as r7

    def measure():
        objs = r7.scene_objects(scene)
        snaps = {o.name: r7.mesh_snapshot(o) for o in objs}
        floor_z, floor_name = r7.floor_surface(scene, objs)
        return {"meshCount": len(objs), "floor": {"z": floor_z, "name": floor_name},
                "contact": r7.contact_graph(scene, snaps, objs, floor_z),
                "passage": r7.passage_report(scene, snaps, objs, floor_z),
                "panels": r7.panel_aggregates(scene, snaps, r7.scene_panel_rows("sports-field")),
                "objectDims": r7.object_dims(scene, snaps)}

    def fingerprints():
        records = {}
        for obj in scene.objects:
            if obj.type != "MESH":
                continue
            local_geometry = {"vertices": [list(v.co) for v in obj.data.vertices],
                              "polygons": [list(p.vertices) for p in obj.data.polygons],
                              "materialIndices": [p.material_index for p in obj.data.polygons],
                              "materials": [s.material.name if s.material else None for s in obj.material_slots]}
            records[obj.name] = {"localGeometrySha256": hashlib.sha256(json.dumps(local_geometry, sort_keys=True).encode()).hexdigest(),
                                 "worldMatrix": [list(row) for row in obj.matrix_world], "bounds": box(obj)}
        return records

    before, f_before = measure(), fingerprints()
    source_hash = sha(source)
    changes = []
    for i in (0, 1):
        mount = scene.objects[f"Fix.RimMount.{i}"]
        rim = scene.objects[f"PanelItem.户外篮球架.{i}.Hoop"]
        board = scene.objects[f"PanelItem.户外篮球架.{i}.Board"]
        before_mount, rim_bounds, board_bounds = box(mount), box(rim), box(board)
        if abs(before_mount[0][1] - rim_bounds[0][1]) > 1e-5:
            raise RuntimeError("expected coplanar front surfaces")
        matrix = mount.matrix_world.copy()
        matrix.translation = matrix.translation + Vector((0, 0.001, 0))
        mount.matrix_world = matrix
        bpy.context.view_layer.update()
        after_mount = box(mount)
        changes.append({"object": mount.name, "worldTranslationDelta_m": [0, 0.001, 0],
                        "beforeBounds": before_mount, "afterBounds": after_mount,
                        "orangeHoopBounds": rim_bounds, "boardBounds": board_bounds,
                        "frontFaceClearanceAfter_m": after_mount[0][1] - rim_bounds[0][1],
                        "rimYOverlapAfter_m": min(after_mount[1][1], rim_bounds[1][1]) - max(after_mount[0][1], rim_bounds[0][1]),
                        "boardYOverlapAfter_m": min(after_mount[1][1], board_bounds[1][1]) - max(after_mount[0][1], board_bounds[0][1])})
    after, f_after = measure(), fingerprints()
    changed = sorted(k for k in f_before if f_before[k] != f_after.get(k))
    local_same = all(f_before[k]["localGeometrySha256"] == f_after[k]["localGeometrySha256"] for k in f_before)
    prior = json.loads((ROOT / "tests/acceptance/evidence/v9/r7/r7-03/sports-field/fixed/measure.json").read_text(encoding="utf-8"))
    prior_matches = (before["contact"]["classCounts"] == prior["contact"]["classCounts"] and
                     before["contact"]["floatingObjects"] == prior["contact"]["floatingObjects"] and
                     before["contact"]["sunkObjects"] == prior["contact"]["sunkObjects"] and
                     before["panels"] == prior["panels"] and before["objectDims"] == prior["objectDims"])
    contact_delta = r7.contact_delta(before, after)
    old_clashes = {(c["objectA"], c["objectB"]) for c in before["contact"]["clashes"]}
    new_clashes = {(c["objectA"], c["objectB"]) for c in after["contact"]["clashes"]}
    gates = {"matchesR7RecordedBefore": prior_matches,
             "onlyTwoMountsMoved": changed == ["Fix.RimMount.0", "Fix.RimMount.1"],
             "allLocalMeshFingerprintsUnchanged": local_same,
             "objectSetUnchanged": set(f_before) == set(f_after),
             "noFloatingOrSunk": not after["contact"]["floatingObjects"] and not after["contact"]["sunkObjects"],
             "contactClassesUnchanged": not contact_delta["changes"] and not contact_delta["removed"],
             "noNewClashes": new_clashes <= old_clashes,
             "panelAggregatesExactlyUnchanged": before["panels"] == after["panels"],
             "clearanceUnchanged": before["passage"]["maxContinuousClearance_m"] == after["passage"]["maxContinuousClearance_m"]
                                   and before["passage"]["status"] == after["passage"]["status"],
             "bothMountsStillOverlapRimAndBoard": all(c["rimYOverlapAfter_m"] > 0 and c["boardYOverlapAfter_m"] > 0 for c in changes)}
    report = {"source": str(source), "sourceSha256": source_hash, "changes": changes,
              "changedObjectNames": changed, "gates": gates, "contactDelta": contact_delta,
              "clashesBefore": len(old_clashes), "clashesAfter": len(new_clashes), "r7Tolerances": r7.TOL,
              "beforeFingerprints": f_before, "afterFingerprints": f_after,
              "beforeMeasure": "measure-before.json", "afterMeasure": "measure-after.json"}
    dump(dest / "measure-before.json", before)
    dump(dest / "measure-after.json", after)
    dump(dest / "repair.json", report)
    if not all(gates.values()):
        raise RuntimeError(f"repair regressed R7 structural gates: {gates}")
    blend = dest / "sports-field-r8.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    report.update(repairedBlend=str(blend), repairedSha256=sha(blend), sourceUnchanged=sha(source) == source_hash)
    dump(dest / "repair.json", report)
    if not report["sourceUnchanged"]:
        raise RuntimeError("R7 fixed input hash changed")
    return blend


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("audit", "render", "repair"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("scenes", nargs="+")
    args = parser.parse_intermixed_args(sys.argv[sys.argv.index("--") + 1:])
    for name in args.scenes:
        path = RUN / name / "fixed.blend"
        dest = args.out / name
        dest.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
        scene = bpy.context.scene
        if args.mode == "repair":
            dest = dest / "repaired"
            dest.mkdir(exist_ok=True)
            path = repair_rims(scene, path, dest)
        report = audit(scene, path)
        dump(dest / "audit.json", report)
        print("R8_05_AUDITED", name, report["counts"], flush=True)
        if args.mode in ("render", "repair"):
            render_views(name, scene, report, dest)


if __name__ == "__main__":
    main()
