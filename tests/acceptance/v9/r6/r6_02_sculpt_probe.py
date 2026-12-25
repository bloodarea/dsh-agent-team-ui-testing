import bpy, sys, json, os
from mathutils import Vector

def main():
    out = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else None
    n = 31
    verts = [(-1.0 + 2.0 * i / (n - 1), -1.0 + 2.0 * j / (n - 1), 0.0) for i in range(n) for j in range(n)]
    faces = []
    for i in range(n - 1):
        for j in range(n - 1):
            a = i * n + j
            faces.append((a, a + 1, a + n + 1, a + n))
    me = bpy.data.meshes.new("G1_probe")
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new("G1_probe", me)
    bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)

    bpy.ops.ed.undo_push()
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.mode_set(mode="SCULPT")
    brush = bpy.context.tool_settings.sculpt.brush
    brush_info = (brush.name if brush else None, round(brush.size, 2) if brush else None, round(brush.strength, 2) if brush else None)

    win = bpy.context.window_manager.windows[0]
    scr = win.screen
    area = None
    for a in scr.areas:
        if a.type == "VIEW_3D":
            area = a
    region = None
    for r in area.regions:
        if r.type == "WINDOW":
            region = r
    ctx = bpy.context.copy()
    ctx["window"] = win
    ctx["screen"] = scr
    ctx["area"] = area
    ctx["region"] = region

    before = [v.co.copy() for v in me.vertices]
    N = 250
    w = area.width
    h = area.height
    stroke = []
    for i in range(N):
        x = w * (1.0 - i / (N - 1))
        y = h * (1.0 - i / (N - 1))
        stroke.append({"name": "stroke", "mouse": (x, y), "mouse_event": (x, y), "location": (0.0, 0.0, 0.0), "is_start": True, "pressure": 1.0, "time": float(i), "size": 1.0, "x_tilt": 0.0, "y_tilt": 0.0})

    with bpy.context.temp_override(**ctx):
        poll = bool(bpy.ops.sculpt.brush_stroke.poll())
        res = bpy.ops.sculpt.brush_stroke(stroke=stroke, override_location=True)

    bpy.ops.object.mode_set(mode="OBJECT")
    after = [v.co.copy() for v in me.vertices]
    cnt = 0
    mx = 0.0
    for i in range(len(before)):
        d = (after[i] - before[i]).length
        if d > 1e-7:
            cnt += 1
        if d > mx:
            mx = d
    info = {"background": bool(bpy.app.background), "windows": len(bpy.context.window_manager.windows),
            "areas": [a.type for a in win.screen.areas], "area": [w, h], "poll": poll,
            "res": list(res), "brush": brush_info, "cnt": cnt, "max": mx, "mode": bpy.context.mode}
    print("PROBE_RESULT " + json.dumps(info))
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(info, f)
    sys.stdout.flush()
    os._exit(0)

main()
