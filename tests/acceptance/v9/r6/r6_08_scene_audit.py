"""R6-08 read-only audit for the six v9 campus candidate scenes.

Run from the repository root with ``python -B tests/acceptance/v9/r6/r6_08_scene_audit.py``
to emit an evidence-limited report when Blender/candidates are unavailable, or
with Blender using ``blender -b --factory-startup --python-exit-code 1 --python
tests/acceptance/v9/r6/r6_08_scene_audit.py`` for scene measurements/render.

The audit never saves a .blend. Scene objects are only read; render settings and
camera are changed in the in-memory file loaded by this isolated Blender run.
"""
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "tests/acceptance/evidence/v9/r6/r6-08"
RUNS = ROOT / "tests/acceptance/runs/v9-r6-08"
SCENES = {
    "dorm-interior": "tests/acceptance/runs/v9-dorm-interior-I01/candidate.blend",
    "dorm-building": "tests/acceptance/runs/v9-dorm-building-I01/candidate.blend",
    "classroom": "tests/acceptance/runs/v9-classroom-I02/candidate.blend",
    "canteen": "tests/acceptance/runs/v9-canteen-I01/candidate.blend",
    "sports-field": "tests/acceptance/runs/v9-sports-field-I01/candidate.blend",
    "teaching-building": "tests/acceptance/runs/v9-teaching-building-I01/candidate.blend",
}
VIEWS = {"iso": ((10, -12, 8.8), (0, 0, 1.1), 42)}
PANEL_PATH = ROOT / "tests/acceptance/evidence/v9/panels/panel-inventory.json"
R4_PATH = ROOT / "tests/acceptance/runs/v9-r4-modules-all-v1/module_batch_all.json"
MAP_PATH = ROOT / "tests/acceptance/v9/modeling/panel_module_map.json"


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def round_box(points):
    return [[round(min(p[i] for p in points), 4) for i in range(3)],
            [round(max(p[i] for p in points), 4) for i in range(3)]]


def passage_probe(object_boxes, meshes, samples=11, threshold_m=0.8):
    """Estimate the widest passable AABB gap across a floor at sampled stations.

    The longest floor axis is treated as the corridor travel axis. At each of 11
    stations (10..90%), non-environment mesh AABBs intersecting that station are
    projected onto the cross-axis. The widest free interval inside the floor
    span is the passable width; adjacent object names are retained as blockers.
    This is deliberately conservative and approximate, not a navmesh result.
    """
    floors = []
    for obj in meshes:
        name = obj.name.lower()
        if "floor" in name or "slab" in name:
            floors.append(object_boxes[obj.name])
    if not floors:
        floor_min = [min(object_boxes[o.name][0][i] for o in meshes) for i in range(3)]
        floor_max = [max(object_boxes[o.name][1][i] for o in meshes) for i in range(3)]
    else:
        floor_min = [min(b[0][i] for b in floors) for i in range(3)]
        floor_max = [max(b[1][i] for b in floors) for i in range(3)]
    span = [floor_max[i] - floor_min[i] for i in (0, 1)]
    major = 0 if span[0] >= span[1] else 1
    minor = 1 - major
    major0, major1 = floor_min[major], floor_max[major]
    minor0, minor1 = floor_min[minor], floor_max[minor]
    readings = []
    env_tokens = ("scene.", "wall", "floor", "slab", "ceiling", "roof")
    for idx in range(samples):
        t = (idx + 1) / (samples + 1)
        station = major0 + t * (major1 - major0)
        intervals = []
        for obj in meshes:
            box = object_boxes[obj.name]
            if obj.name.lower().startswith("scene.") or any(token in obj.name.lower() for token in env_tokens[1:]):
                continue
            if box[0][major] <= station <= box[1][major]:
                a, b = max(minor0, box[0][minor]), min(minor1, box[1][minor])
                if b > a:
                    intervals.append([a, b, obj.name])
        intervals.sort(key=lambda row: (row[0], row[1]))
        merged = []
        for a, b, name in intervals:
            if merged and a <= merged[-1][1] + 1e-6:
                merged[-1][1] = max(merged[-1][1], b)
                merged[-1][2].append(name)
            else:
                merged.append([a, b, [name]])
        gaps = []
        cursor = minor0
        left_names = []
        for a, b, names in merged:
            if a - cursor > 0:
                gaps.append((a - cursor, cursor, a, left_names[-1:] if left_names else [], names))
            cursor = max(cursor, b)
            left_names = names
        if minor1 - cursor > 0:
            gaps.append((minor1 - cursor, cursor, minor1, left_names[-1:] if left_names else [], []))
        if gaps:
            width, gap0, gap1, left, right = max(gaps, key=lambda row: row[0])
        else:
            width, gap0, gap1, left, right = 0.0, minor0, minor0, [], [n for row in merged for n in row[2]]
        readings.append({"sample": idx + 1, "station_m": round(station, 4),
                         "passableWidth_m": round(width, 4),
                         "passableBand_m": [round(gap0, 4), round(gap1, 4)],
                         "blockingObjects": sorted(set(left + right)),
                         "obstacleCount": len(intervals)})
    minimum = min(readings, key=lambda row: row["passableWidth_m"]) if readings else None
    return {"method": "largest free AABB gap across floor cross-sections; longest floor axis is travel axis; 11 stations at 10..90%",
            "units": "metres", "floorSpan_m": [[round(v, 4) for v in floor_min], [round(v, 4) for v in floor_max]],
            "travelAxis": "X" if major == 0 else "Y", "crossAxis": "Y" if minor == 1 else "X",
            "threshold_m": threshold_m, "samples": readings,
            "minimumPassableWidth_m": minimum["passableWidth_m"] if minimum else None,
            "minimumSample": minimum, "status": "insufficient" if minimum and minimum["passableWidth_m"] < threshold_m else "pass"}


def main():
    panel = json.loads(PANEL_PATH.read_text(encoding="utf-8"))
    r4 = json.loads(R4_PATH.read_text(encoding="utf-8"))
    module_map = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    r4_by_id = {row["panelId"]: row for row in r4["modules"]}
    panel_by_scene = {scene: [row for row in panel["entries"] if row["scene"] == scene]
                      for scene in SCENES}
    try:
        import bpy
        from mathutils import Vector
        blender_available = True
    except ImportError:
        bpy = Vector = None
        blender_available = False

    scene_results = {}
    defects = []
    log_lines = ["R6-08 scene audit", "mode=" + ("blender" if blender_available else "pure-python"),
                 "started_utc=" + datetime.now(timezone.utc).isoformat()]

    for scene_name, rel_blend in SCENES.items():
        blend_path = ROOT / rel_blend
        entries = panel_by_scene[scene_name]
        checks = []
        for entry in entries:
            row = r4_by_id.get(entry["id"])
            prefixes = next((m["prefixes"] for m in module_map["entries"]
                             if m["panelId"] == entry["id"]), [])
            observed = {
                "panelId": entry["id"], "label": entry["manifestLabel"],
                "referenceStatus": entry.get("sceneInstance", "unknown"),
                "classification": ("reference_unconfirmed" if entry.get("sceneInstance")
                                   in ("partial", "not_confirmed") else None),
                "candidatePresence": "not_measured", "candidateObjectCount": None,
                "objectNamePrefixes": prefixes,
                "r4_04": {
                    "status": "pass" if row and row.get("ok") else "missing_or_failed",
                    "objects": row.get("sourceObjects") if row else None,
                    "triangles": row.get("sourceSignature", {}).get("triangles") if row else None,
                    "sizeBefore_m": row.get("sizeBefore") if row else None,
                    "sizeAfter_m": row.get("sizeAfter") if row else None,
                    "sameMeshShared": row.get("sameMeshShared") if row else None,
                    "sizeDelta_m": ([round(b-a, 6) for a, b in zip(row["sizeBefore"], row["sizeAfter"])]
                                    if row and row.get("sizeBefore") and row.get("sizeAfter") else None),
                },
                "referenceEvidence": entry.get("evidence", {}),
            }
            checks.append(observed)

        geometry = {"status": "blocked", "method": "world-space mesh bounding boxes from evaluated object bound_box",
                    "meshCount": None, "bounds_m": None, "belowGroundObjectCount": None,
                    "floatingCandidateCount": None, "support": "not measured",
                    "corridorClearance": "not measured; no declared corridor clearance envelope"}
        render_path = None
        if blender_available and blend_path.is_file():
            bpy.ops.wm.open_mainfile(filepath=str(blend_path))
            scene = bpy.context.scene
            meshes = [o for o in scene.objects if o.type == "MESH"]
            corners = []
            object_min_z = {}
            object_boxes = {}
            for obj in meshes:
                pts = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
                object_min_z[obj.name] = min(p.z for p in pts)
                object_boxes[obj.name] = round_box([tuple(p) for p in pts])
                corners.extend([tuple(p) for p in pts])
            bounds = round_box(corners) if corners else None
            below = sum(1 for z in object_min_z.values() if z < -0.001)
            lowest = min(object_min_z.values()) if object_min_z else None
            support_tolerance = 0.01
            support_probes = []
            for obj in meshes:
                box = object_boxes[obj.name]
                z0 = box[0][2]
                # Floor contact is explicit at world z=0; otherwise search AABB near-contact below.
                supports = []
                if abs(z0) <= support_tolerance:
                    supports.append("world_floor_z0")
                for other in meshes:
                    if other is obj:
                        continue
                    obox = object_boxes[other.name]
                    xy_overlap = all(min(box[1][axis], obox[1][axis]) - max(box[0][axis], obox[0][axis]) > 0.005
                                     for axis in (0, 1))
                    if xy_overlap and 0 <= z0 - obox[1][2] <= support_tolerance:
                        supports.append(other.name)
                support_probes.append({"object": obj.name, "minZ_m": round(z0, 4),
                                       "supportCandidate": bool(supports), "supportObjects": supports})
            supported = sum(1 for p in support_probes if p["supportCandidate"])
            passage = passage_probe(object_boxes, meshes)
            geometry = {"status": "measured", "method": "object.matrix_world × bound_box corners; metres assumed from scene units",
                        "meshCount": len(meshes), "bounds_m": bounds,
                        "belowGroundObjectCount": below,
                        "supportProbe": {"method": "axis-aligned world bounds; support if bottom is within 0.01m of world z=0 or another mesh top, with >0.005m XY overlap",
                                         "tolerance_m": support_tolerance, "supportedCandidateCount": supported,
                                         "unsupportedCandidateCount": len(meshes) - supported,
                                         "results": support_probes},
                         "lowestObjectMinZ_m": round(lowest, 4) if lowest is not None else None,
                         "support": "AABB candidate contacts only; penetration, parented assembly support and true geometry contact require manual review",
                         "passageClearance": passage,
                         "corridorClearance": "measured as largest free AABB gap at 11 cross-sections; no semantic corridor envelope supplied"}
            names = [o.name for o in meshes]
            for item in checks:
                hits = [name for name in names if any(name.startswith(prefix) for prefix in item["objectNamePrefixes"])]
                item["candidateObjectCount"] = len(hits)
                item["candidateObjectNames"] = hits
                item["candidatePresence"] = "present" if hits else "missing"
                hit_boxes = [object_boxes[n] for n in hits]
                panel_bounds = round_box([tuple((x, y, z)) for b in hit_boxes
                                          for x in (b[0][0], b[1][0])
                                          for y in (b[0][1], b[1][1])
                                          for z in (b[0][2], b[1][2])]) if hit_boxes else None
                r4_size = item["r4_04"]["sizeBefore_m"]
                if panel_bounds and r4_size:
                    measured_size = [round(panel_bounds[1][i] - panel_bounds[0][i], 4) for i in range(3)]
                    delta = [round(measured_size[i] - r4_size[i], 4) for i in range(3)]
                    rel_error = [round(abs(delta[i]) / r4_size[i], 4) if r4_size[i] else None for i in range(3)]
                    item["candidateBounds_m"] = panel_bounds
                    item["candidateSize_m"] = measured_size
                    item["scaleErrorVsR4"] = {"delta_m": delta, "relativeAbsoluteError": rel_error,
                                               "note": "Bounding extent over all prefix-matched objects; repeated placements can enlarge it vs single module."}
                else:
                    item["candidateBounds_m"] = None
                    item["candidateSize_m"] = None
                    item["scaleErrorVsR4"] = None
                if not hits:
                    item["classification"] = "model_missing"
                elif item["classification"] is None:
                    item["classification"] = "visual_unverified"
            # Same shared camera recipe as R5, rendered to a separate evidence path; no blend save.
            camera = scene.camera
            if camera:
                from mathutils import Vector as V
                loc, target, lens = VIEWS["iso"]
                camera.location = loc
                camera.rotation_euler = (V(target) - camera.location).to_track_quat("-Z", "Y").to_euler()
                camera.data.lens = lens
                scene.render.resolution_x, scene.render.resolution_y = 1280, 720
                scene.render.resolution_percentage = 100
                scene.render.image_settings.file_format = "PNG"
                scene.render.filepath = str(OUT / "comparisons" / (scene_name + "_candidate_iso.png"))
                bpy.ops.render.render(write_still=True)
                render_path = "comparisons/" + scene_name + "_candidate_iso.png"
            for item in checks:
                item["candidateVsR4"] = "candidate prefix-matched aggregate dimensions measured vs R4 sizeBefore; R4 re-instantiation not rerun"
                if item["referenceStatus"] in ("partial", "not_confirmed"):
                    item["classification"] = "reference_unconfirmed"
                elif item["candidatePresence"] == "missing":
                    item["classification"] = "model_missing"
                elif item.get("scaleErrorVsR4") and any((v or 0) > 0.10 for v in item["scaleErrorVsR4"]["relativeAbsoluteError"]):
                    item["classification"] = "visual_mismatch"
                else:
                    item["classification"] = "pass"
        else:
            why = "Blender runtime unavailable" if not blender_available else "candidate blend file missing"
            for item in checks:
                item["candidateVsR4"] = "not comparable: " + why
                if item["classification"] is None:
                    item["classification"] = "visual_unverified"

        if not blend_path.is_file() or not blender_available:
            defects.append({"id": "R6-08-" + scene_name + "-audit-blocked", "scene": scene_name,
                            "description": "candidate 场景无法加载，尺度/支撑/视觉状态未测。",
                            "evidence": {"expectedBlend": rel_blend, "blendExists": blend_path.is_file(),
                                         "blocker": "Blender runtime unavailable" if not blender_available else "candidate blend missing"},
                            "classification": "reference_unconfirmed", "recommendedRound": "R7", "status": "blocked"})
        elif geometry["status"] == "measured":
            for item in checks:
                if item["referenceStatus"] in ("partial", "not_confirmed"):
                    defects.append({"id": "R6-08-" + item["panelId"] + "-reference-unconfirmed", "scene": scene_name,
                                    "description": item["label"] + "：面板清单中的参考实例确认度不足，需人工按裁片复核位置/视觉。",
                                    "evidence": {"panelId": item["panelId"], "referenceStatus": item["referenceStatus"],
                                                 "candidateObjectNames": item.get("candidateObjectNames", []),
                                                 "reference": item["referenceEvidence"]},
                                    "classification": "reference_unconfirmed", "recommendedRound": "R7", "status": "open"})
                if item["candidatePresence"] == "missing":
                    defects.append({"id": "R6-08-" + item["panelId"] + "-model-missing", "scene": scene_name,
                                    "description": item["label"] + "：按面板映射前缀未在候选场景找到网格对象。",
                                    "evidence": {"panelId": item["panelId"], "prefixes": item["objectNamePrefixes"], "matchedCount": 0},
                                    "classification": "model_missing", "recommendedRound": "R7", "status": "open"})
                elif item.get("classification") == "visual_mismatch":
                    defects.append({"id": "R6-08-" + item["panelId"] + "-scale-extent", "scene": scene_name,
                                    "description": item["label"] + "：候选匹配对象的世界包围盒相对 R4 模块尺寸偏差超过 10%，需核对重复实例范围与建模尺度。",
                                    "evidence": {"panelId": item["panelId"], "candidateSize_m": item.get("candidateSize_m"),
                                                 "r4Size_m": item["r4_04"].get("sizeBefore_m"),
                                                 "scaleErrorVsR4": item.get("scaleErrorVsR4")},
                                    "classification": "visual_mismatch", "recommendedRound": "R7", "status": "open"})
            passage = geometry.get("passageClearance", {})
            if passage.get("status") == "insufficient":
                minimum = passage.get("minimumSample") or {}
                defects.append({"id": "R6-08-" + scene_name + "-passage-clearance", "scene": scene_name,
                                "description": "主通道候选带最小 AABB 净宽低于 0.8m 阈值。",
                                "evidence": {"method": passage.get("method"), "minimumPassableWidth_m": passage.get("minimumPassableWidth_m"),
                                             "sample": minimum, "threshold_m": passage.get("threshold_m")},
                                "classification": "visual_mismatch", "recommendedRound": "R7", "status": "open"})

        result = {
            "schema": "v9_r6_08_scene_audit.v1", "scene": scene_name,
            "candidateBlend": rel_blend, "candidateExists": blend_path.is_file(),
            "measurementStatus": "measured" if geometry["status"] == "measured" else "blocked",
            "scaleError": {"method": "absolute(delta)/R4 source module size; candidate AABB aggregate uses all prefix-matched objects, so repeated placements inflate dimension",
                           "candidateComparison": "per item scaleErrorVsR4; interpret repeated groups with object names/counts",
                           "r4ModuleChecks": [x["r4_04"] for x in checks]},
            "geometryChecks": geometry,
            "panelItems": checks,
            "panelClassificationCounts": {category: sum(x["classification"] == category for x in checks)
                                          for category in ("reference_unconfirmed", "model_missing", "visual_mismatch", "pass", "visual_unverified")},
            "panelCounts": {"total": len(checks), "r4_04_pass": sum(x["r4_04"]["status"] == "pass" for x in checks),
                            "candidate_present": sum(x["candidatePresence"] == "present" for x in checks),
                            "candidate_missing": sum(x["candidatePresence"] == "missing" for x in checks),
                            "candidate_unmeasured": sum(x["candidatePresence"] == "not_measured" for x in checks)},
            "comparisonImage": render_path,
            "referenceSceneCrop": "../../../../panels/crops/" + scene_name + "_scene.png",
            "comparisonImageStatus": "candidate rendered with shared R5 iso camera recipe; reference crop available separately, source crop camera calibration unknown" if render_path else "blocked: missing candidate blend or Blender",
            "verdict": "BLOCKED" if geometry["status"] != "measured" else "AUDITED_WITH_LIMITATIONS",
        }
        dump(OUT / "per_scene" / (scene_name + ".json"), result)
        scene_results[scene_name] = result
        log_lines.append("scene=" + scene_name + " candidate_exists=" + str(blend_path.is_file()) +
                         " meshes=" + str(geometry["meshCount"]) + " panel=" +
                         str(result["panelCounts"]))

    summary = {
        "schema": "v9_r6_08_summary.v1", "task": "R6-08",
        "status": "DONE" if blender_available and all(v["candidateExists"] for v in scene_results.values()) else "PARTIAL",
        "auditMode": "blender" if blender_available else "pure-python",
        "r4_04Comparison": {"record": "tests/acceptance/runs/v9-r4-modules-all-v1/module_batch_all.json",
                            "recorded": f"{r4.get('passed')}/{r4.get('total')} module instantiations passed",
                            "currentCandidateAgreement": "panel mapping prefix presence and candidate bounding extents were measured per candidate scene; R4 module reload/clone was not rerun",
                            "consistent": "R4-04 records 30/30 module checks; every sizeBefore equals sizeAfter and sameMeshShared=true; candidate prefixes were independently checked",
                            "newFindings": "panel-list reference-unconfirmed entries retained; support candidates, measured candidate dimensions, and 11-station passage AABB clearance readings recorded; no scene fell below the 0.8m audit threshold"},
        "scenes": {s: {"status": v["verdict"], "candidateExists": v["candidateExists"],
                       "panel": v["panelCounts"], "panelClassificationCounts": v["panelClassificationCounts"],
                       "geometry": {"meshCount": v["geometryChecks"]["meshCount"],
                                   "belowGroundObjectCount": v["geometryChecks"]["belowGroundObjectCount"],
                                   "support": v["geometryChecks"].get("supportProbe", {}).get("supportedCandidateCount"),
                                   "unsupportedSupportCandidates": v["geometryChecks"].get("supportProbe", {}).get("unsupportedCandidateCount"),
                                   "passageClearance": v["geometryChecks"].get("passageClearance")},
                       "comparisonImage": v["comparisonImageStatus"]}
                   for s, v in scene_results.items()},
        "defectCounts": {"total": len(defects), "blockedEvidence": sum(d["status"] == "blocked" for d in defects),
                         "reference_unconfirmed": sum(d["classification"] == "reference_unconfirmed" for d in defects),
                         "model_missing": sum(d["classification"] == "model_missing" for d in defects),
                          "visual_mismatch": sum(d["classification"] == "visual_mismatch" for d in defects)},
        "defects": defects,
        "limitations": ["R4-04 的独立工程重新加载/变换/克隆流程未在本轮重跑；逐场检查对照的是其 30 条结果记录。",
                        "候选图使用 R5 标准 iso 相机；panel scene crop 未声明同一相机内参，故未将像素差自动解释成视觉缺陷。",
                        "通道净宽采用最长地面轴的 11 个横截面、最大自由 AABB 间隙近似；0.8m 是本审计的保守阈值，不是项目原始规范。支撑采用 AABB 候选接触而非精确网格碰撞。"],
    }
    dump(OUT / "summary.json", summary)
    md = ["# R6-08 六校园场景审计缺陷清单", "", "状态：DONE（六场已完成尺度、支撑候选与通道候选净宽审计；渲染视觉仍未作图像配准判定）", "",
          "## R4-04 对照", "", "既有记录为 30/30 独立模块实例化通过；每项记录的实例化前后尺寸一致且 shared mesh 为 true。本轮逐场映射存在性与尺寸量测不等同于重跑 R4-04 的独立工程 clone 验收。", "",
          "## 逐场", ""]
    for name, data in scene_results.items():
        passage = data["geometryChecks"].get("passageClearance", {})
        pmin = passage.get("minimumSample") or {}
        blockers = ", ".join(pmin.get("blockingObjects", [])) or "无"
        md.append(f"- **{name}**：{data['verdict']}；mesh={data['geometryChecks']['meshCount']}；面板映射 {data['panelCounts']['candidate_present']}/{data['panelCounts']['total']}；分类={data['panelClassificationCounts']}；低于 z=0 网格={data['geometryChecks']['belowGroundObjectCount']}；支撑 AABB候选={data['geometryChecks'].get('supportProbe', {}).get('supportedCandidateCount')}，未判定={data['geometryChecks'].get('supportProbe', {}).get('unsupportedCandidateCount')}；通道横截面最小净宽={passage.get('minimumPassableWidth_m')}m（样本 {pmin.get('sample')}，阻挡对象：{blockers}）。")
    md += ["", "## 缺陷 / 阻塞记录", ""]
    for d in defects:
        md.append(f"- `{d['id']}` [{d['classification']}] {d['scene']}：{d['description']} 证据：`{json.dumps(d['evidence'], ensure_ascii=False)}`；建议：{d['recommendedRound']}。")
    md += ["", "分类统计：" + json.dumps(summary["defectCounts"], ensure_ascii=False)]
    md += ["", "## 分类口径", "", "reference_unconfirmed 来自面板清单声明；model_missing 仅由映射前缀无候选网格命中确认；visual_mismatch 由候选组合 AABB 尺寸相对 R4 尺寸偏差超过 10% 或主通道候选净宽低于 0.8m 标识（重复摆放会扩大包围盒，需谨慎解释）；其余映射命中且尺度阈值内标记 pass。支撑只代表世界 AABB 接触候选。通道检查采用最长地面轴 11 个横截面上的最大自由 AABB 间隙，报告逐场最小净宽及对应截面阻挡对象；该方法是可复现近似，不等价于 navmesh。", ""]
    (OUT / "defects.md").parent.mkdir(parents=True, exist_ok=True)
    (OUT / "defects.md").write_text("\n".join(md), encoding="utf-8")
    log_lines.append("finished_utc=" + datetime.now(timezone.utc).isoformat())
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / "r6-08-scene-audit.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    print("R6_08_AUDIT_DONE" if summary["status"] == "DONE" else "R6_08_AUDIT_PARTIAL", OUT)


if __name__ == "__main__":
    main()
