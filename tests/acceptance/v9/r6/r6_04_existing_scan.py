#!/usr/bin/env python3
"""Read-only broad topology/anomaly scan of original Tripo GLBs for R6-04.
Run: python -B tests/acceptance/v9/r6/r6_04_existing_scan.py
No source files are modified; only JSON evidence is written under r6-04.
"""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[4]
IN_DIR = ROOT / "tests/acceptance/evidence/v9/tripo-input"
OUT = ROOT / "tests/acceptance/evidence/v9/r6/r6-04"
BLENDER = Path(r"D:\Blender 5.3\blender.exe")
ASSETS = [
    ("tripo_head", "tripo_head_meshopt.glb"),
    ("realistic_body", "tripo_realistic_body_meshopt.glb"),
]


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def run_one(name, filename):
    src = IN_DIR / filename
    hash_before = sha256(src)
    code = r'''import bpy, json, math, time, traceback
import numpy as np
from pathlib import Path
src = Path(r"__SOURCE__")
bpy.ops.wm.read_factory_settings(use_empty=True)
t0=time.perf_counter()
bpy.ops.import_scene.gltf(filepath=str(src))
imports=[o for o in bpy.context.scene.objects if o.type=="MESH" and len(o.data.vertices)]
if not imports: raise RuntimeError("no mesh imported")
obj=max(imports,key=lambda o:len(o.data.vertices)); me=obj.data
nv,ne,nf,nl=len(me.vertices),len(me.edges),len(me.polygons),len(me.loops)
print("SCAN_IMPORTED",json.dumps({"asset":"__NAME__","mesh":obj.name,"vertices":nv,"edges":ne,"faces":nf,"loops":nl}),flush=True)
# Geometry arrays from Blender RNA; source datablock remains unchanged.
coords=np.empty((nv,3),dtype=np.float64); me.vertices.foreach_get("co",coords.ravel())
epairs=np.empty((ne,2),dtype=np.int32); me.edges.foreach_get("vertices",epairs.ravel())
lengths=np.linalg.norm(coords[epairs[:,0]]-coords[epairs[:,1]],axis=1)
median=float(np.median(lengths)); q99=float(np.quantile(lengths,.99)); q999=float(np.quantile(lengths,.999)); maxlen=float(lengths.max())
# Face area, vertex count, face normals.
areas=np.empty(nf,dtype=np.float64); me.polygons.foreach_get("area",areas)
ptot=np.empty(nf,dtype=np.int32); me.polygons.foreach_get("loop_total",ptot)
pstart=np.empty(nf,dtype=np.int32); me.polygons.foreach_get("loop_start",pstart)
fnorm=np.empty((nf,3),dtype=np.float64); me.polygons.foreach_get("normal",fnorm.ravel())
zero_area=int(np.count_nonzero(areas<=1e-12)); tiny_area=int(np.count_nonzero(areas<=1e-9))
face_centers=np.empty((nf,3),dtype=np.float64); me.polygons.foreach_get("center",face_centers.ravel())
degenerate_ids=np.flatnonzero(areas<=1e-12); tiny_ids=np.flatnonzero((areas>1e-12)&(areas<=1e-9))
def face_rows(ids):
    rows=[]
    for ix in ids:
        poly=me.polygons[int(ix)]
        rows.append({"face_index":int(ix),"area_m2":float(areas[ix]),"center_local_m":[float(x) for x in face_centers[ix]],"vertex_indices":[int(x) for x in poly.vertices]})
    return rows
# Edge incidences by undirected packed vertex pair, with each corner's face and direction.
loop_vi=np.empty(nl,dtype=np.int32); me.loops.foreach_get("vertex_index",loop_vi)
starts=np.repeat(pstart,ptot); totals=np.repeat(ptot,ptot)
idx=np.arange(nl,dtype=np.int64); local=idx-starts
v0=loop_vi; v1=loop_vi[starts+(local+1)%totals]
lo=np.minimum(v0,v1).astype(np.uint64); hi=np.maximum(v0,v1).astype(np.uint64)
keys=(lo<<np.uint64(32))|hi
face_ids=np.repeat(np.arange(nf,dtype=np.int32),ptot)
# direction=1 means polygon traverses low->high; opposite traversal is expected for manifold neighbors.
direction=(v0<v1).astype(np.int8)
order=np.argsort(keys,kind="quicksort"); sk=keys[order]
bounds=np.r_[0,np.flatnonzero(sk[1:]!=sk[:-1])+1,len(sk)]
counts=np.diff(bounds)
# Count across actual mesh edge keys as well; missing edge-table relationships are recorded.
actual_lo=np.minimum(epairs[:,0],epairs[:,1]).astype(np.uint64); actual_hi=np.maximum(epairs[:,0],epairs[:,1]).astype(np.uint64)
ekeys=(actual_lo<<np.uint64(32))|actual_hi
sekeys=np.sort(ekeys)
pos=np.searchsorted(sekeys,sk[bounds[:-1]])
found=(pos<len(sekeys))
found[found] &= sekeys[pos[found]]==sk[bounds[:-1]][found]
missing_edge_keys=int(np.count_nonzero(~found))
# All polygon edge incidences group by packed key; >2 is nonmanifold; ==1 boundary.
incidence_hist={str(int(k)):int(np.count_nonzero(counts==k)) for k in (1,2,3,4)}
boundary=int(np.count_nonzero(counts==1)); nonmanifold=int(np.count_nonzero(counts>2))
loose_edges=int(ne-len(bounds)+1)
# Adjacent-face winding consistency and normal angle candidates on exactly 2-face edges.
pair_starts=bounds[:-1][counts==2]
i0=order[pair_starts]; i1=order[pair_starts+1]
f0=face_ids[i0]; f1=face_ids[i1]
paired=len(pair_starts)
normal_flip_candidates=int(np.count_nonzero(direction[i0]==direction[i1]))
dots=np.einsum("ij,ij->i",fnorm[f0],fnorm[f1]); dots=np.clip(dots,-1.0,1.0)
high_curv_120=int(np.count_nonzero(dots<math.cos(math.radians(120))))
high_curv_150=int(np.count_nonzero(dots<math.cos(math.radians(150))))
# Edge-length outlier thresholds: screen candidates, not defects by themselves.
out10=int(np.count_nonzero(lengths>10*median)) if median else 0
out25=int(np.count_nonzero(lengths>25*median)) if median else 0
# Vertex valence/outlier candidates and loose vertices.
valence=np.zeros(nv,dtype=np.int32); np.add.at(valence,epairs[:,0],1); np.add.at(valence,epairs[:,1],1)
loose_vertices=int(np.count_nonzero(valence==0)); valence_gt64=int(np.count_nonzero(valence>64)); valence_gt128=int(np.count_nonzero(valence>128))
# Self-intersection has no complete subquadratic proof under this bounded scan. Sampled face-box overlaps are deliberately not misreported as no intersections.
# Connected components likewise require a full graph traversal; report only truly isolated/loose vertices and leave component count unresolved.
res={"asset":"__NAME__","source_path":str(src.relative_to(Path(r"__ROOT__"))),"mesh_name":obj.name,"mesh_counts":{"vertices":nv,"edges":ne,"faces":nf,"loops":nl,"triangles":sum(max(0,int(x)-2) for x in ptot)},"scan":{"boundary_edges":{"count":boundary,"threshold":"polygon edge incidence == 1"},"nonmanifold_edges":{"count":nonmanifold,"threshold":"polygon edge incidence > 2"},"loose_edges":{"count":loose_edges,"threshold":"edge table minus unique polygon edge keys"},"missing_edge_key_relations":{"count":missing_edge_keys,"threshold":"polygon edge key absent in Blender mesh edge table"},"face_area":{"zero_or_degenerate_count":zero_area,"tiny_area_count":tiny_area,"thresholds_m2":{"degenerate_le":1e-12,"tiny_le":1e-9},"degenerate_faces":face_rows(degenerate_ids),"tiny_face_samples":face_rows(tiny_ids[:64]),"tiny_face_sample_limit":64},"winding_conflict_candidates":{"count":normal_flip_candidates,"threshold":"two incident faces traverse common edge in same direction; candidate, not automatic normal defect"},"adjacent_normal_angle_candidates":{"under_120_deg_count":high_curv_120,"under_150_deg_count":high_curv_150,"thresholds":"two-face adjacent face-normal dot < cos(120°) / cos(150°); curvature candidates, not automatic defect"},"edge_length_outlier_candidates":{"median_m":median,"p99_m":q99,"p999_m":q999,"max_m":maxlen,"over_10x_median_count":out10,"over_25x_median_count":out25,"threshold":"edge length > 10x or >25x global median; candidates only"},"vertex_valence":{"loose_vertex_count":loose_vertices,"valence_gt64_count":valence_gt64,"valence_gt128_count":valence_gt128,"threshold":"valence 0 / >64 / >128"},"small_connected_components":{"status":"not_computed","reason":"full 2.5M-vertex component labeling exceeds bounded scan memory/time; loose vertices and edge/face islands are counted only where directly available"},"self_intersections":{"status":"not_computed","reason":"exhaustive triangle self-intersection requires large BVH; no claim of absence. Face-sample-only test omitted to avoid false negative evidence"}},"timing_seconds":time.perf_counter()-t0}
print("R604_SCAN_RESULT="+json.dumps(res,separators=(",",":")),flush=True)
'''.replace("__SOURCE__", str(src)).replace("__NAME__", name).replace("__ROOT__", str(ROOT))
    proc = subprocess.run([str(BLENDER), "-b", "--factory-startup", "--python-expr", code], cwd=ROOT, capture_output=True, text=True, timeout=1800)
    line = next((s[len("R604_SCAN_RESULT="):] for s in proc.stdout.splitlines() if s.startswith("R604_SCAN_RESULT=")), None)
    if proc.returncode or line is None:
        return {"asset": name, "source_path": str(src.relative_to(ROOT)), "source_sha256": sha256(src), "status": "failed", "returncode": proc.returncode, "stdout_tail": proc.stdout[-4000:], "stderr_tail": proc.stderr[-4000:]}
    result=json.loads(line); result["status"]="scanned"; result["source_sha256_before"]=hash_before; result["source_sha256_after"]=sha256(src); result["source_unchanged"]=result["source_sha256_before"]==result["source_sha256_after"]
    return result


def main():
    if not BLENDER.is_file():
        print("BLOCKED: Blender not found", BLENDER); return 2
    OUT.mkdir(parents=True,exist_ok=True)
    results=[run_one(name,fn) for name,fn in ASSETS]
    report={"schema":"r6_04_existing_defect_scan.v1","task_id":"R6-04-supplement","status":"COMPLETE_SCAN_WITH_LIMITATIONS" if all(r.get("status")=="scanned" for r in results) else "PARTIAL","source_asset_read_only":True,"method":"Blender 5.3.0 background glTF import; original Tripo GLBs hashed before/after and not edited","decision":"NO_PREEXISTING_LOCAL_DEFECT_ESTABLISHED" if all(r.get("status")=="scanned" for r in results) else "INCOMPLETE_SCAN","decision_note":"Structural/topology counts and candidate thresholds are explicit. Candidate hits are not automatically defects; no controlled synthetic defect is used to assert a pre-existing flaw. Connected components and exhaustive self-intersection are explicitly uncomputed.","assets":results}
    path=OUT/"existing_defect_scan.json"; path.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    main_report=OUT/"report.json"
    if main_report.exists():
        prior=json.loads(main_report.read_text(encoding="utf-8"))
        prior["existing_defect_scan"]={"evidence":"existing_defect_scan.json","decision":report["decision"],"statement":"R6-04 既有局部缺陷未证" if report["decision"]=="NO_PREEXISTING_LOCAL_DEFECT_ESTABLISHED" else "扫描不完整，不对既有缺陷有无作结论","asset_results":[{"asset":r.get("asset"),"status":r.get("status"),"source_sha256_before":r.get("source_sha256_before",r.get("source_sha256")),"source_sha256_after":r.get("source_sha256_after",r.get("source_sha256")),"source_unchanged":r.get("source_unchanged"),"mesh_counts":r.get("mesh_counts"),"scan":r.get("scan")} for r in results]}
        prior["evidence"]=[str(x.relative_to(ROOT)).replace("\\\\","/") for x in sorted(OUT.rglob("*")) if x.is_file() and x.name!="report.json"]
        main_report.write_text(json.dumps(prior,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps({"status":report["status"],"decision":report["decision"],"path":str(path.relative_to(ROOT)),"asset_summaries":[{"asset":r.get("asset"),"status":r.get("status"),"counts":r.get("mesh_counts"),"hits":r.get("scan")} for r in results]},indent=2))
    return 0 if report["status"]=="COMPLETE_SCAN_WITH_LIMITATIONS" else 1

if __name__=="__main__": raise SystemExit(main())
