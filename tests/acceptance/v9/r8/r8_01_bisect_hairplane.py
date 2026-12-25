"""Actually cut the R7 mesh at the horizontal hair boundary z=0.30 so no
triangle spans upper-hair (head) and lower-hair (torso) weights. BMesh bisect
interpolates deform layers for new edge vertices; all elements stay."""
import argparse, sys, time
from pathlib import Path
import bpy, bmesh
if "--" in sys.argv:
    i = sys.argv.index("--"); sys.argv = [sys.argv[0]] + sys.argv[i + 1:]
ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--z", type=float, default=0.30); args = ap.parse_args()
ob = bpy.data.objects["R7AnimeMerged"]; me = ob.data
t0=time.monotonic(); bm=bmesh.new(); bm.from_mesh(me); print("BMESH_LOADED", round(time.monotonic()-t0,1), "verts",len(bm.verts),"faces",len(bm.faces), flush=True)
geom=bm.verts[:]+bm.edges[:]+bm.faces[:]
t1=time.monotonic(); res=bmesh.ops.bisect_plane(bm, geom=geom, dist=0.0001, plane_co=(0.0,0.0,args.z), plane_no=(0.0,0.0,1.0), clear_inner=False, clear_outer=False)
print("BISECT_DONE", round(time.monotonic()-t1,1), "verts",len(bm.verts),"faces",len(bm.faces),"geom_out",len(res.get("geom_cut",[])), flush=True)
bm.to_mesh(me); bm.free(); me.update()
bpy.ops.wm.save_as_mainfile(filepath=args.out, check_existing=False, compress=False)
print("BISECT_SAVED", args.out, flush=True)
