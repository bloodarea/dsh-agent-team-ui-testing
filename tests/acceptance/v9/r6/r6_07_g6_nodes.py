"""R6-07 G6 material/modifier/node-link repair smoke.

The C2 repair boundary intentionally separates RNA property writes from
node-tree API operations.  ``native_channel`` is used for real Blender
operators where available; data writes are recorded as readbacks rather than
invented operator IDs.
"""
import bpy
import hashlib
import json
import math
import sys
import time
from pathlib import Path
from mathutils import Vector

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "tests/acceptance/evidence/v9/r6/r6-07"
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT / "tests/acceptance/v9/_internal_tools"))
try:
    import native_channel
except Exception:
    native_channel = None


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def call_op(records, op_id, kwargs=None, obj=None, label=None):
    """Call a real bpy operator and retain its native-channel record."""
    if native_channel is None:
        value = bpy.ops
        for part in op_id.split("."):
            value = getattr(value, part)
        result = value(**(kwargs or {}))
        rec = {"opId": op_id, "args": dict(kwargs or {}), "path": "C2",
               "result": sorted(str(x) for x in result), "error": None,
               "changed": None, "elapsedMs": None, "native": False}
    else:
        rec = native_channel.call_operator(op_id, kwargs or {}, obj=obj, label=label)
        rec["native"] = True
    records.append(rec)
    assert rec.get("error") is None and rec.get("result") == ["FINISHED"], rec
    return rec


def load_png_pixels(path):
    """Decode the saved PNG; Render Result is empty in background mode."""
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        rgba = list(image.pixels)
        width, height = int(image.size[0]), int(image.size[1])
        assert len(rgba) == width * height * 4, (path, width, height, len(rgba))
        rgb = [rgba[i + channel] for i in range(0, len(rgba), 4) for channel in range(3)]
        return {
            "file": path.name,
            "source": "saved PNG decoded with bpy.data.images.load(check_existing=False)",
            "width": width,
            "height": height,
            "meanRgb": sum(rgb) / len(rgb),
            "minRgb": min(rgb),
            "maxRgb": max(rgb),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }, rgb
    finally:
        bpy.data.images.remove(image)


def render(records, path):
    bpy.context.scene.render.filepath = str(path)
    call_op(records, "render.render", {"write_still": True}, label="R6-07 render")
    return load_png_pixels(path)


def pixel_difference(before, after):
    assert len(before) == len(after) and len(before) % 3 == 0
    deltas = [abs(a - b) for a, b in zip(before, after)]
    pixels = len(before) // 3
    return {
        "meanAbsoluteRgbDifference": sum(deltas) / len(deltas),
        "changedPixelRatio": sum(
            max(deltas[i:i + 3]) > (1.0 / 255.0) for i in range(0, len(deltas), 3)
        ) / pixels,
    }


def links(node_tree):
    return sorted(
        (link.from_node.name, link.from_socket.name, link.to_node.name, link.to_socket.name)
        for link in node_tree.links
    )


def main():
    started = time.perf_counter()
    records = []
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 320
    scene.render.resolution_y = 220
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.world = bpy.data.worlds.new("R6_07_World")
    scene.world.color = (0.025, 0.025, 0.025)

    call_op(records, "mesh.primitive_cube_add", {"size": 2, "location": (0, 0, 0)},
            label="R6-07 mesh primitive")
    obj = bpy.context.object
    obj.name = "R6_07_NodeTarget"
    bevel = obj.modifiers.new("R6_07_Bevel", "BEVEL")
    bevel.width = 0.08
    bevel.segments = 2

    material = bpy.data.materials.new("R6_07_NodeMaterial")
    material.use_nodes = True
    node_tree = material.node_tree
    node_tree.nodes.clear()
    output = node_tree.nodes.new("ShaderNodeOutputMaterial")
    principled = node_tree.nodes.new("ShaderNodeBsdfPrincipled")
    noise = node_tree.nodes.new("ShaderNodeTexNoise")
    bump = node_tree.nodes.new("ShaderNodeBump")
    texcoord = node_tree.nodes.new("ShaderNodeTexCoord")
    noise.inputs["Scale"].default_value = 4.0
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.12
    node_tree.links.new(texcoord.outputs["Generated"], noise.inputs["Vector"])
    node_tree.links.new(noise.outputs["Fac"], principled.inputs["Base Color"])
    node_tree.links.new(principled.outputs["BSDF"], output.inputs["Surface"])
    obj.data.materials.append(material)

    call_op(records, "object.camera_add", {"location": (3.5, -4.5, 3.0)}, label="R6-07 camera")
    camera = bpy.context.object
    look_at(camera, (0, 0, 0))
    scene.camera = camera
    camera.data.lens = 52
    call_op(records, "object.light_add", {"type": "AREA", "location": (2, -2, 4)},
            label="R6-07 area light")
    light = bpy.context.object
    light.data.energy = 850
    light.data.size = 4

    # C2 fixture readback before the repair boundary.
    before = {
        "baseColor": list(principled.inputs["Base Color"].default_value),
        "roughness": float(principled.inputs["Roughness"].default_value),
        "bevelWidth": float(bevel.width),
        "bevelSegments": int(bevel.segments),
        "links": links(node_tree),
    }
    before_render, before_pixels = render(records, OUT / "before.png")

    # Repair boundary: truthful RNA writes (not fake operator IDs).
    rna_writes = []
    def json_value(value):
        try:
            if isinstance(value, (str, int, float, bool)) or value is None:
                return value
            return [json_value(item) for item in value]
        except TypeError:
            return str(value)

    def write_rna(label, owner, attr, value):
        # Copy RNA arrays before assignment; bpy_prop_array is a live view.
        old_value = json_value(getattr(owner, attr))
        setattr(owner, attr, value)
        new_value = json_value(getattr(owner, attr))
        rec = {"label": label, "owner": owner.path_from_id() if hasattr(owner, "path_from_id") else str(owner),
               "property": attr, "before": old_value, "after": new_value}
        rna_writes.append(rec)
        return rec

    write_rna("Base Color", principled.inputs["Base Color"], "default_value", (0.12, 0.42, 0.9, 1.0))
    write_rna("Roughness", principled.inputs["Roughness"], "default_value", 0.28)
    write_rna("Bevel width", bevel, "width", 0.2)
    write_rna("Bevel segments", bevel, "segments", 4)

    # Node-tree API repair.  Compare stable names, not RNA wrapper identity.
    factor_socket_name = noise.outputs["Fac"].name
    node_ops = []
    removed = []
    for link in list(node_tree.links):
        # Match destination by stable node/socket names; RNA wrapper identity
        # and even source socket wrappers are not stable across access.
        if link.to_node.name == principled.name and link.to_socket.name == "Base Color":
            removed.append((link.from_node.name, link.from_socket.name, link.to_node.name, link.to_socket.name))
            node_tree.links.remove(link)
    node_ops.append({"op": "links.remove", "removed": removed})
    link1 = node_tree.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    node_ops.append({"op": "links.new", "link": [noise.name, factor_socket_name, bump.name, "Height"]})
    link2 = node_tree.links.new(bump.outputs["Normal"], principled.inputs["Normal"])
    node_ops.append({"op": "links.new", "link": [bump.name, "Normal", principled.name, "Normal"]})
    assert link1 and link2

    after = {
        "baseColor": list(principled.inputs["Base Color"].default_value),
        "roughness": float(principled.inputs["Roughness"].default_value),
        "bevelWidth": float(bevel.width),
        "bevelSegments": int(bevel.segments),
        "links": links(node_tree),
    }
    after_render, after_pixels = render(records, OUT / "after.png")

    expected_values = {
        "baseColor": [0.12, 0.42, 0.9, 1.0],
        "roughness": 0.28,
        "bevelWidth": 0.2,
        "bevelSegments": 4,
    }
    parameter_ok = (
        all(math.isclose(a, b, rel_tol=0, abs_tol=1e-6) for a, b in zip(after["baseColor"], expected_values["baseColor"]))
        and math.isclose(after["roughness"], expected_values["roughness"], rel_tol=0, abs_tol=1e-6)
        and math.isclose(after["bevelWidth"], expected_values["bevelWidth"], rel_tol=0, abs_tol=1e-6)
        and after["bevelSegments"] == expected_values["bevelSegments"]
    )
    wrong_link = (noise.name, factor_socket_name, principled.name, "Base Color")
    expected_links = [
        (noise.name, factor_socket_name, bump.name, "Height"),
        (bump.name, "Normal", principled.name, "Normal"),
    ]
    def has_link(signature):
        src, src_socket, dst, dst_socket = signature
        return any(link.from_node.name == src and link.from_socket.name == src_socket
                   and link.to_node.name == dst and link.to_socket.name == dst_socket
                   for link in node_tree.links)
    expected_present = [has_link(link) for link in expected_links]
    # No source is allowed to feed Principled Base Color after repair.
    wrong_absent = not any(link.to_node.name == principled.name and link.to_socket.name == "Base Color"
                           for link in node_tree.links)
    link_ok = wrong_absent and all(expected_present)
    pixels = pixel_difference(before_pixels, after_pixels)
    render_changed = pixels["changedPixelRatio"] > 0 and pixels["meanAbsoluteRgbDifference"] > 0
    report = {
        "schema": "v9_r6_07_g6_nodes.v2",
        "path": {"operators": "C2", "rnaWrites": "C3-RNA", "nodeOps": "C3-node-tree API"},
        "environment": native_channel.env_info() if native_channel else {"background": bool(bpy.app.background)},
        "operators": records,
        "rnaWrites": rna_writes,
        "nodeOps": node_ops,
        "before": {**before, "render": before_render},
        "after": {**after, "render": after_render},
        "expected": expected_values,
        "expectedLinks": [list(link) for link in expected_links],
        "linkMembership": {"wrongAbsent": wrong_absent, "expectedPresent": expected_present},
        "pixelDifferences": {"beforeToAfter": pixels},
        "readback": {"parametersMatchExpected": parameter_ok, "wrongBaseColorLinkAbsent": wrong_absent,
                     "linkRepairCorrect": link_ok, "renderChanged": render_changed},
        "elapsedMs": round((time.perf_counter() - started) * 1000, 3),
    }
    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    assert parameter_ok and link_ok and render_changed, report["readback"]
    print("R6_07_OK", json.dumps(report["readback"]), json.dumps(pixels))


if __name__ == "__main__":
    main()
