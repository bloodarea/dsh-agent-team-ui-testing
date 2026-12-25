"""R7-03 panel-instance closeup probe (one scene per invocation).

Purpose: decide the four panels R7-03 left as ``reference_unconfirmed`` by
looking at them **with a dedicated camera** instead of the global iso/closeup
frames:

  P19 调料台与餐具箱     (canteen)
  P22 移动球车           (sports-field)
  P23 单双杠             (sports-field)
  P25 直饮水台与垃圾桶   (sports-field)

The script never guesses: it enumerates the ``PanelItem.*`` objects that the
panel prefix map matches, measures their real world AABB / size / piece count /
material set, lists the neighbouring parts that belong to the same assembly,
and renders three passes per panel:

  <panel>_scene.png     the panel in place (dedicated camera, surroundings kept)
  <panel>_marked.png     same camera, the prefix-matched objects in emissive red
  <panel>_isolated.png   the assembly alone on a neutral background, framed like
                         the panel reference strip

Run inside Blender, one scene per invocation:

  "D:/Blender 5.3/blender.exe" -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_03_panels.py -- \
      --scene sports-field --blend <fixed.blend> --out <dir> \
      --panels P22,P23,P25 [--render] [--res 1024]

Read-only: the .blend is never saved.
"""
import argparse
import math
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

import r7_03_common as C  # noqa: E402

# Dedicated in-place camera per panel: location, aim point, focal length.
SCENE_VIEWS = {
    "P19": {"location": (4.15, -1.30, 1.55), "target": (3.50, 0.78, 0.55), "lens": 50},
    "P22": {"location": (-2.60, 1.05, 1.55), "target": (-0.35, -0.30, 0.50), "lens": 50},
    "P23": {"location": (2.40, 3.60, 2.20), "target": (1.90, 1.15, 0.70), "lens": 32},
    "P25": {"location": (2.30, -2.60, 1.60), "target": (3.20, -0.45, 0.55), "lens": 45},
}
DEFAULT_VIEW = {"location": (2.6, -3.2, 1.9), "target": (0.0, 0.0, 0.6), "lens": 45}
# Isolated reference-style view: azimuth from -Y toward +X, elevation, lens.
ISO_VIEW = {"azimuth_deg": 24, "elevation_deg": 18, "lens": 50, "fill": 0.86}
SENSOR_MM = 36.0
NEUTRAL_BG = (0.30, 0.32, 0.36, 1.0)


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def ensure_camera(scene):
    cam = scene.camera
    if cam is None:
        data = bpy.data.cameras.new("R703PanelCamera")
        cam = bpy.data.objects.new("R703PanelCamera", data)
        scene.collection.objects.link(cam)
        scene.camera = cam
    cam.data.type = "PERSP"
    return cam


def ensure_lights(scene):
    """Reuse the studio rig baked into the candidate; only build one if absent."""
    names = [o.name for o in scene.objects if o.type == "LIGHT"]
    if names:
        return names, "scene_rig"
    for role, pos, energy, size in (("Key", (-2.5, -4, 3.4), 420, 2.0),
                                    ("Fill", (2.6, -3.5, 2.4), 220, 2.5),
                                    ("Rim", (.5, 2.7, 3.4), 300, 1.6)):
        d = bpy.data.lights.new("Studio." + role, "AREA")
        d.energy, d.size = energy, size
        d.color = (1, .95, .9) if role == "Key" else (.9, .95, 1)
        lo = bpy.data.objects.new("Studio." + role, d)
        scene.collection.objects.link(lo)
        lo.location = pos
        look_at(lo, (0, 0, 1.2))
    return [o.name for o in scene.objects if o.type == "LIGHT"], "added_studio_rig"


def world_aabb(obj):
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    return ([min(p[i] for p in pts) for i in range(3)],
            [max(p[i] for p in pts) for i in range(3)])


def union_aabb(boxes):
    if not boxes:
        return None
    lo = [min(b[0][i] for b in boxes) for i in range(3)]
    hi = [max(b[1][i] for b in boxes) for i in range(3)]
    return lo, hi


def aabb_distance(a, b):
    d = 0.0
    for i in range(3):
        gap = max(0.0, max(a[0][i], b[0][i]) - min(a[1][i], b[1][i]))
        d += gap * gap
    return math.sqrt(d)


def loose_part_count(mesh, cap=40000):
    """Connected components over mesh edges (union-find).  Coarse, not exact."""
    n = len(mesh.vertices)
    if n == 0 or n > cap:
        return None
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e in mesh.edges:
        a, b = e.vertices
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    return len({find(i) for i in range(n)})


def material_info(mat):
    base = None
    try:
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            base = [round(v, 4) for v in bsdf.inputs["Base Color"].default_value[:3]]
    except Exception:
        base = None
    if base is None:
        base = [round(v, 4) for v in mat.diffuse_color[:3]]
    return {"name": mat.name, "baseColorLinear": base}


def object_record(obj):
    lo, hi = world_aabb(obj)
    rec = {
        "name": obj.name,
        "type": obj.type,
        "parent": obj.parent.name if obj.parent else None,
        "aabbWorld": [[round(v, 4) for v in lo], [round(v, 4) for v in hi]],
        "center": [round((lo[i] + hi[i]) / 2.0, 4) for i in range(3)],
        "size_m": [round(hi[i] - lo[i], 4) for i in range(3)],
        "location": [round(v, 4) for v in obj.location],
        "customProps": {k: (obj[k] if isinstance(obj[k], (int, float, str)) else str(obj[k]))
                        for k in obj.keys() if k != "_RNA_UI"},
    }
    if obj.type == "MESH":
        me = obj.data
        rec["vertices"] = len(me.vertices)
        rec["faces"] = len(me.polygons)
        rec["looseParts"] = loose_part_count(me)
        rec["materials"] = [material_info(m) for m in me.materials if m is not None]
    return rec


def mesh_objects(scene):
    return [o for o in scene.objects if o.type == "MESH"]


def panel_aggregate(records, prefixes):
    matched = [r for r in records if any(r["name"].startswith(p) for p in prefixes)]
    agg = union_aabb([(r["aabbWorld"][0], r["aabbWorld"][1]) for r in matched])
    return matched, agg


def neighbours(records, agg, matched_names, radius=0.85):
    out = []
    for r in records:
        if r["name"] in matched_names:
            continue
        if C.is_structure(r["name"]):
            continue
        d = aabb_distance(agg, (r["aabbWorld"][0], r["aabbWorld"][1]))
        if d <= radius:
            out.append({"name": r["name"], "aabbDistance_m": round(d, 4),
                        "size_m": r["size_m"], "center": r["center"]})
    out.sort(key=lambda x: (x["aabbDistance_m"], x["name"]))
    return out


def fix_panel_map(fix):
    """panelId -> the Fix.* parts that a repair record ties to that panel."""
    out = {}
    for item in (fix or {}).get("repairs", []):
        detail = item.get("detail") or {}
        pids = []
        if detail.get("panelId"):
            pids.append(detail["panelId"])
        pids.extend(detail.get("panels") or [])
        names = set(detail.get("addedParts") or []) | set(detail.get("recoloured") or [])
        names |= set(detail.get("finishChanges") or [])
        for s in detail.get("stretchedParts") or []:
            if isinstance(s, dict) and s.get("object"):
                names.add(s["object"])
        for pid in pids:
            out.setdefault(pid, set()).update(names)
    return out


def assembly_members(records, agg, matched_names, wired, ball_rule=True):
    """Matched objects plus the parts a repair record says belong to the panel.

    ``wired`` is the panelId -> Fix.* part set from ``fix.json``; a part is only
    taken when the same repair names the panel, so a dining-table pedestal or a
    neighbouring cart rail does not leak into the isolation shot.  Balls are the
    one exception: they have no repair record, so a ball is taken when its centre
    sits inside the matched footprint and within the assembly height band.
    """
    keep = set(matched_names)
    for name in wired:
        if name in {r["name"] for r in records}:
            keep.add(name)
    if ball_rule:
        lo, hi = agg
        for r in records:
            if not r["name"].startswith("Ball."):
                continue
            cx, cy, cz = r["center"]
            if (lo[0] - 0.15 <= cx <= hi[0] + 0.15
                    and lo[1] - 0.15 <= cy <= hi[1] + 0.15
                    and lo[2] - 0.10 <= cz <= hi[2] + 0.60):
                keep.add(r["name"])
    return sorted(keep)


def place_camera_lookat(cam, location, target, lens):
    cam.location = Vector(location)
    look_at(cam, target)
    cam.data.lens = lens
    return {"location": [round(v, 4) for v in location],
            "target": [round(v, 4) for v in target], "lens_mm": lens}


def place_camera_auto(cam, box, az_deg, el_deg, lens, fill):
    lo, hi = box
    center = Vector(((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0,
                     (lo[2] + hi[2]) / 2.0))
    diag = math.sqrt(sum((hi[i] - lo[i]) ** 2 for i in range(3)))
    half = math.atan(SENSOR_MM / (2.0 * lens))
    dist = max(0.9, (diag * 1.15) / (2.0 * math.tan(half) * fill))
    az, el = math.radians(az_deg), math.radians(el_deg)
    loc = center + Vector((math.cos(el) * math.sin(az) * dist,
                           -math.cos(el) * math.cos(az) * dist,
                           math.sin(el) * dist))
    return place_camera_lookat(cam, loc, center, lens)


def render_setup(scene, res):
    engines = [i.identifier for i in
               bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    scene.render.engine = next(e for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE")
                               if e in engines)
    scene.render.resolution_x = res
    scene.render.resolution_y = res
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False


def render_to(scene, path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    return path.name


def make_marker_material():
    m = bpy.data.materials.get("R703PanelMarker")
    if m is not None:
        return m
    m = bpy.data.materials.new("R703PanelMarker")
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (1.0, 0.06, 0.02, 1.0)
    emit.inputs["Strength"].default_value = 1.6
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    m.diffuse_color = (1.0, 0.06, 0.02, 1.0)
    return m


class Marked:
    """Temporarily repaint a set of objects; restore exactly afterwards."""

    def __init__(self, objects, material):
        self.saved = []
        self.objects = objects
        self.material = material

    def __enter__(self):
        me_new = {}
        for o in self.objects:
            if o.type != "MESH":
                continue
            me = o.data
            if me.name in me_new:
                me = me_new[me.name]
            elif me.users > 1:
                me = me.copy()
                me_new[me.name] = me
            self.saved.append((me, [m for m in me.materials]))
            me.materials.clear()
            me.materials.append(self.material)
        return self

    def __exit__(self, *exc):
        for me, mats in self.saved:
            me.materials.clear()
            for m in mats:
                me.materials.append(m)
        return False


class Isolated:
    """Hide every mesh outside the assembly and paint a neutral world."""

    def __init__(self, scene, keep):
        self.scene = scene
        self.keep = set(keep)
        self.hidden = []
        self.world_state = None

    def __enter__(self):
        for o in self.scene.objects:
            if o.type == "MESH" and o.name not in self.keep:
                if not o.hide_render:
                    self.hidden.append(o)
                o.hide_render = True
        w = self.scene.world
        if w is not None:
            bg = None
            if w.use_nodes:
                bg = next((n for n in w.node_tree.nodes
                           if n.type == "BACKGROUND"), None)
            if bg is not None:
                self.world_state = ("node", list(bg.inputs["Color"].default_value),
                                    bg.inputs["Strength"].default_value)
                bg.inputs["Color"].default_value = NEUTRAL_BG
                bg.inputs["Strength"].default_value = 1.0
            else:
                self.world_state = ("color", list(w.color))
                w.color = NEUTRAL_BG[:3]
        return self

    def __exit__(self, *exc):
        for o in self.hidden:
            o.hide_render = False
        self.hidden = []
        if self.world_state is not None:
            w = self.scene.world
            if self.world_state[0] == "node":
                bg = next((n for n in w.node_tree.nodes
                           if n.type == "BACKGROUND"), None)
                if bg is not None:
                    bg.inputs["Color"].default_value = self.world_state[1]
                    bg.inputs["Strength"].default_value = self.world_state[2]
            else:
                w.color = self.world_state[1]
            self.world_state = None
        return False


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True)
    ap.add_argument("--blend", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--panels", required=True)
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--res", type=int, default=1024)
    opt = ap.parse_args(argv)

    pid_list = [p.strip() for p in opt.panels.split(",") if p.strip()]
    blend = Path(opt.blend)
    if not blend.is_absolute():
        blend = (ROOT / blend).resolve()
    out_dir = opt.out if opt.out.is_absolute() else (ROOT / opt.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    floor_z, floor_name = C.floor_surface(scene, mesh_objects(scene))
    records = [object_record(o) for o in mesh_objects(scene)]
    rec_by_name = {r["name"]: r for r in records}
    pmap = C.panel_map()

    cam = ensure_camera(scene)
    light_names, light_source = ensure_lights(scene)
    if opt.render:
        render_setup(scene, opt.res)
    marker = make_marker_material() if opt.render else None
    fix_path = out_dir.parent / "fix.json"
    fix = C.load_json(fix_path) if fix_path.is_file() else None
    fix_map = fix_panel_map(fix)

    payload = {
        "schema": "v9_r7_03_panels.v1",
        "task": "R7-03",
        "scene": opt.scene,
        "blend": str(blend),
        "blenderVersion": bpy.app.version_string,
        "floor": {"surfaceZ_m": round(floor_z, 4), "object": floor_name},
        "meshObjectCount": len(records),
        "lights": {"names": light_names, "source": light_source},
        "sceneMaterials": sorted({m.name: material_info(m)["baseColorLinear"]
                                  for o in scene.objects if o.type == "MESH"
                                  for m in o.data.materials if m is not None}.items()),
        "assemblyRule": "assembly = prefix-matched objects + the Fix.* parts that "
                        "fix.json ties to this panel (detail.panelId / panels / "
                        "addedParts / recoloured / finishChanges / stretchedParts) "
                        "+ balls whose centre sits inside the matched footprint",
        "fixRecord": None if fix is None else str(fix_path),
        "fixPanels": {k: sorted(v) for k, v in fix_map.items()},
        "panels": {},
    }

    for pid in pid_list:
        prefixes = pmap.get(pid, [])
        matched, agg = panel_aggregate(records, prefixes)
        entry = {
            "panelId": pid,
            "prefixes": prefixes,
            "matchedObjects": matched,
            "matchedObjectCount": len(matched),
            "aggregate": None if agg is None else {
                "size_m": [round(agg[1][i] - agg[0][i], 4) for i in range(3)],
                "aabbWorld": [[round(v, 4) for v in agg[0]],
                              [round(v, 4) for v in agg[1]]]},
            "neighbours": [] if agg is None else
                          neighbours(records, agg, {r["name"] for r in matched}),
            "render": {"files": []},
        }
        if opt.render and agg is not None:
            members = assembly_members(records, agg, {r["name"] for r in matched},
                                      fix_map.get(pid, set()))
            box = union_aabb([(rec_by_name[n]["aabbWorld"][0],
                               rec_by_name[n]["aabbWorld"][1]) for n in members])
            view = SCENE_VIEWS.get(pid, DEFAULT_VIEW)
            cam_info = place_camera_lookat(cam, view["location"], view["target"],
                                          view["lens"])
            name = render_to(scene, out_dir / ("%s_scene.png" % pid))
            entry["render"]["files"].append({"view": "scene", "path": name,
                                             "camera": cam_info})
            with Marked([scene.objects[r["name"]] for r in matched], marker):
                name = render_to(scene, out_dir / ("%s_marked.png" % pid))
            entry["render"]["files"].append({"view": "marked", "path": name,
                                             "camera": cam_info,
                                             "note": "prefix-matched objects "
                                                     "repainted emissive red"})
            with Isolated(scene, members):
                iso = place_camera_auto(cam, box, ISO_VIEW["azimuth_deg"],
                                       ISO_VIEW["elevation_deg"],
                                       ISO_VIEW["lens"], ISO_VIEW["fill"])
                name = render_to(scene, out_dir / ("%s_isolated.png" % pid))
            entry["render"]["files"].append({"view": "isolated", "path": name,
                                             "camera": iso,
                                             "members": members})
            entry["assembly"] = {
                "memberCount": len(members),
                "members": members,
                "aabbWorld": [[round(v, 4) for v in box[0]],
                              [round(v, 4) for v in box[1]]],
                "size_m": [round(box[1][i] - box[0][i], 4) for i in range(3)],
            }
        payload["panels"][pid] = entry
        print("PANEL", pid, "matched", [r["name"] for r in matched],
              "size", entry["aggregate"]["size_m"] if entry["aggregate"] else None,
              "assembly", entry.get("assembly", {}).get("memberCount"),
              "neighbours", [n["name"] for n in entry["neighbours"]][:14])

    C.dump(out_dir / "panels.json", payload)
    print("R7_03_PANELS_OK", opt.scene, pid_list)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
