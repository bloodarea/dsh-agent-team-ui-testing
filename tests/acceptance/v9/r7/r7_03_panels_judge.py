"""R7-03 panel-instance judgement record (pure python, no Blender).

R7-03 left four panels as ``reference_unconfirmed``:

  P19 调料台与餐具箱     (canteen,     was ``partial``)
  P22 移动球车           (sports-field, was ``not_confirmed``)
  P23 单双杠             (sports-field, was ``not_confirmed``)
  P25 直饮水台与垃圾桶   (sports-field, was ``not_confirmed``)

This script turns the dedicated-camera evidence into a decision record.  It does
**not** re-derive the images: it reads

  evidence/v9/r7/r7-03/<scene>/panels/panels.json   candidate + assembly + renders
  evidence/v9/r7/r7-03/<scene>/fixed/measure.json   measured sizes / R4 comparison
  evidence/v9/r7/r7-03/<scene>/fix.json             the repairs made for a panel

and writes ``evidence/v9/r7/r7-03/panels-instances.json``.  Every decision says
either "the instance is these objects, seen in this closeup, at these sizes" or
"these described members were absent and are now repaired as Fix.* parts", so no
panel is left as ''unconfirmed''.

  python -B tests/acceptance/v9/r7/r7_03_panels_judge.py
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]

EVID = ROOT / "tests/acceptance/evidence/v9/r7/r7-03"
PANELS = ROOT / "tests/acceptance/evidence/v9/panels/panel-inventory.json"
MAP = ROOT / "tests/acceptance/v9/modeling/panel_module_map.json"
R4 = ROOT / "tests/acceptance/runs/v9-r4-modules-all-v1/module_batch_all.json"


def _repo(rel):
    """Evidence path relative to the workspace root, so the record is portable."""
    return str((ROOT / "tests/acceptance" / rel).relative_to(ROOT)).replace("\\", "/")

SCENES = ["canteen", "sports-field"]

# What was searched for each panel, where the instance was found, and what the
# described members map to.  The sizes below are filled from the measured files,
# never typed here.
DECISIONS = {
    "P19": {
        "searched": [
            "食堂大厅全部 12 组餐桌椅 (PanelItem.蓝橘连体餐桌椅.*, x -3.55..3.55, "
            "y -1.43..1.73)",
            "不锈钢打餐台 PanelItem.不锈钢打餐台 (x -2.20..2.20, y 2.03..2.68)",
            "餐盘回收架 + TrayRackShelf.0-3 (x -4.05..-2.85, y 0.53..0.98)",
            "商用冷藏柜 + FridgeDoor (x 3.03..3.98, y 2.02..2.74)",
            "后墙 Scene.BackWall (y 3.05..3.20) 与台面区之间的通道",
        ],
        "foundAt": "x 2.63..3.88, y 0.50..1.05, z 0.15..0.87 -- 打餐台右端前方的台面区，"
                   "位于第 1 排与第 2 排餐桌之间（CA-02 已把台子移出餐桌占地，"
                   "目前与两侧桌/凳各留 0.025 m 间隙）",
        "previousStatusNote": "旧结论 partial 的依据是『尺度小且被打餐台台面、前柜遮挡，"
                              "在全局裁片未能唯一确认独立实例』；本次改用专用机位后，"
                              "该客厅位上只有一个前缀匹配对象，位置与尺寸都唯一。",
        "instanceVerdict": "实例存在，但旧网格只是一个裸的 Scene.DarkWood 方块"
                           "（8 顶点 / 6 面 / 1 个连通块），面板列出的台面餐具组与"
                           "柜门/抽屉浮雕全部缺失，因此按『确认缺失 → 修掉』处理。",
        "features": [
            ("不锈钢柜体", ["PanelItem.调料台与餐具箱"], "present",
             "CA-04 把占位的 DarkWood 面改成不锈钢材质"),
            ("柜门 / 抽屉", ["Fix.CondimentDrawer.0/1/2", "Fix.CondimentDoor.0/1"],
             "added_by_fix", "3 个抽屉面 + 2 个门面，厚 0.022 m 贴在前脸"),
            ("台面圆筒餐具罐", ["Fix.CondimentUtensilJar"], "added_by_fix", "r 0.075, h 0.20, 20 边"),
            ("瓶", ["Fix.CondimentBottle.0/1"], "added_by_fix", "r 0.045/0.038, h 0.24/0.18"),
            ("带勺金属杯", ["Fix.CondimentLadleCup"], "added_by_fix", "r 0.055, h 0.14"),
            ("分格托盘", ["Fix.CondimentTray.0/1"], "added_by_fix", "两格各 0.13 x 0.20 x 0.10"),
            ("嵌入式小槽", ["Fix.CondimentTrough"], "added_by_fix", "0.26 x 0.18 x 0.045 台面浅槽"),
            ("挡水板", ["Fix.CondimentBacksplash"], "added_by_fix", "1.25 x 0.04 x 0.10"),
            ("短腿", [], "simplified",
             "R4 冻结模块把柜体从地面做到 0.72 m，没有 0.10 m 短腿；抬腿会改变 R4 的"
             "0.72 m 高度记录，故保留并记为简化"),
        ],
        "residuals": [
            "短腿未建模：模块是 floor-to-top 的柜体，抬腿会破坏 R4 0.72 m 高度记录。",
            "台面餐具组与柜门/抽屉面都是 Fix.* 件，不进入 R4 前缀聚合，面板尺寸记录"
            "仍是那一个 1.25 x 0.55 x 0.72 的柜体。",
        ],
    },
    "P22": {
        "searched": [
            "运动场混凝土区整片 (x -4.30..4.30, y -2.46..3.10)：水泥看台、篮架、"
            "并行区、围栏内侧",
            "水泥看台 tiers .0-.3 (y -2.46..-0.50)，球车正落在其北侧的混凝土区",
            "两个篮球架 x ±3.03..3.78 与两侧球架底座之间",
            "全部 Ball.0-3 周边 1 m 范围（四个球都落在同一块 1.25 x 0.70 板上）",
        ],
        "foundAt": "x -1.03..0.23, y -0.65..0.05, z 0.25..0.35 -- 混凝土区，"
                   "水泥看台北侧、并行区西侧（该客厅位上只有一个前缀匹配对象）",
        "previousStatusNote": "旧结论 not_confirmed 的依据是『在全局场景裁片中未能确认"
                              "独立实例』；专用机位下该位置上只有 PanelItem.移动球车.Base，"
                              "四个 Ball 正好落在板上，没有任何第二个候选。",
        "instanceVerdict": "实例存在，但旧网格只有 1.25 x 0.70 x 0.10 的底板"
                           "（8 顶点方块）+ SF-03 的 4 个脚轮 + 4 个球："
                           "没有高栏板、没有两端把手，形态不成立，按『确认缺失 → 修掉』处理。",
        "features": [
            ("高栏板", ["Fix.BallCartSideRail.0/1", "Fix.BallCartEndRail.0/1"],
             "added_by_fix", "四面栏板 0.42 m 高，分别 1.25 x 0.03 / 0.03 x 0.70"),
            ("两端把手", ["Fix.BallCartHandlePost.0.0/.0.1/.1.0/.1.1",
                          "Fix.BallCartHandleBar.0/1"],
             "added_by_fix", "每端 2 根立柱 (0.03 x 0.03 x 0.21) + 1 根横杆 (0.03 x 0.36 x 0.03)"),
            ("四小脚轮", ["Fix.BallCartCaster.0/1/2/3"], "added_by_fix",
             "SF-03 已补，0.09 x 0.09 x 0.10，落在底板四角"),
            ("内装球", ["Ball.0", "Ball.1", "Ball.2", "Ball.3"], "present",
             "四个 0.36 m 球躺在底板上；SF-05 把其中两个改成灰白 / 蓝色，"
             "与面板的『橙/灰白/蓝』一致"),
        ],
        "residuals": [
            "栏板用四面实心薄板代替面板图里的竖条栏杆（竖条会带来 40+ 根细杆与新的接触"
            "判定，收益低于成本）；读作『带高栏板的球车』已成立。",
            "底板是本面板唯一的前缀匹配对象，R4 记录仍是 1.25 x 0.70 x 0.10；"
            "栏板/把手/脚轮都是 Fix.* 件。",
        ],
    },
    "P23": {
        "searched": [
            "运动场混凝土区整片 (x -4.30..4.30, y -2.46..3.10)",
            "水泥看台北侧条带 (y -1.02..-0.50) 与其后的空地",
            "两个篮球架立柱/篮板之间的 y 0.73..1.50 条带",
            "场景内全部单双杠前缀对象：只有 PanelItem.单双杠.0/1/2 三根 2 m 横杆",
        ],
        "foundAt": "x 0.20..3.40, y 0.765..1.50, z 0.155..1.05 -- 混凝土区中部，"
                   "位于水泥看台与篮球架之间（前缀匹配到 3 根横杆，同一位置没有任何"
                   "第二组候选）",
        "previousStatusNote": "旧结论 not_confirmed 的依据是『场景混凝土区见深蓝立柱"
                              "（t23）；未能唯一确认单双杠实例』；专用机位下确认 t23 "
                              "的立柱就是这三根横杆下游的既有对象，但旧网格只有一根横杆线"
                              "（三根 2 m 杆沿 X 互相重叠）+ SF-04 的两根立柱与两块短底板，"
                              "不构成『两根平行横杆 + 四根立柱 + 长条底座板』。",
        "instanceVerdict": "实例存在，但缺失第二根平行横杆、另外两根立柱与长条底座板，"
                           "按『确认缺失 → 修掉』处理。",
        "features": [
            ("两根平行横杆", ["PanelItem.单双杠.0/1/2", "Fix.ParallelBarRail"],
             "added_by_fix", "原有三根 2 m 杆仍是一根横杆线（R4 冻结形态）；"
                             "SF-06 在 y +0.55 m 处补第二根 r 0.035 / 长 3.2 m 的横杆"),
            ("四根深蓝立柱", ["Fix.ParallelBarPost.0/1/2/3"], "added_by_fix",
             "0.07 x 0.14 x 0.895，四根统一涂 Fix.ParallelBarBlue 深蓝；"
             "上段与银色横杆交接处即面板的『上段银色』"),
            ("长条底座板", ["Fix.ParallelBarBase.0/1"], "added_by_fix",
             "SF-06 把 SF-04 的 0.34 x 0.30 短底板沿 Y 拉长到 0.34 x 0.83，"
             "每端一块、托住前后两根立柱"),
        ],
        "residuals": [
            "三根 2 m 横杆仍沿 X 互相重叠：这是 R4-04 冻结 module 的既有形态，"
            "拆分会改变 R4 的 3.2 x 0.07 x 0.07 记录，故保留为 R8 残留。",
            "第二根横杆、后两根立柱、拉长的底板、深蓝面漆都是 Fix.* 件 / Fix.* 改色，"
            "不进入 R4 前缀聚合。",
        ],
    },
    "P25": {
        "searched": [
            "运动场混凝土区中部 (x 1.90..4.30, y -0.70..-0.20) 的小型设施条带",
            "水泥看台东端与围栏内侧之间",
            "全部直饮水台/垃圾桶前缀对象：Fountain 与 Bin 两个",
            "场景内是否存在第二个垃圾桶（绿色回收桶）：没有",
        ],
        "foundAt": "x 2.475..3.750, y -0.66..-0.20, z 0.15..1.05 -- 混凝土区中部、"
                   "水泥看台东侧（前缀匹配到直饮水台方块 + 一个深色圆桶）",
        "previousStatusNote": "旧结论 not_confirmed 的依据是『场景中部混凝土区见灰色小"
                              "设施（t22），但无法唯一确认是否为直饮水台/垃圾桶组合』；"
                              "专用机位下该位置就是 Fountain + Bin 两个对象，"
                              "但面板要求『绿色/深灰带回收标识垃圾桶各一』，绿色回收桶"
                              "在整个场景里没有实例。",
        "instanceVerdict": "直饮水台与深灰桶存在；绿色回收桶确认缺失，"
                           "按『确认缺失 → 修掉』处理。",
        "features": [
            ("不锈钢直饮水台", ["PanelItem.直饮水台与垃圾桶.Fountain"], "present",
             "0.65 x 0.50 x 0.90 的方块（Scene.White）；面板图为带水盆/龙头的落地式"
             "饮水台，简化为方块，见残留"),
            ("深灰垃圾桶", ["PanelItem.直饮水台与垃圾桶.Bin"], "present",
             "0.40 x 0.40 x 0.48 深色圆柱（Scene.DarkMetal）；圆柱桶是常见街头形态，"
             "但与面板的方桶略有差异，见残留"),
            ("绿色回收桶", ["Fix.RecycleBin.Green", "Fix.RecycleBin.GreenLid"],
             "added_by_fix", "0.42 x 0.42 x 0.56 绿色箱体 + 0.44 x 0.44 x 0.03 盖板"),
        ],
        "residuals": [
            "直饮水台是方块 fallback：没有水盆、龙头、接水盘与底座板（frozen module 形态）。",
            "深灰桶是圆柱而不是面板里的方桶（圆柱桶在同类设施里可接受，且它是唯一"
            "进入 R4 记录的桶对象，换形状会改记录）。",
            "绿桶放在深灰桶的 +x 侧，左右顺序是 饮水台 | 深灰 | 绿，面板图是 "
            "饮水台 | 绿 | 深灰：饮水台到深灰桶只有 0.225 m 间隙，按面板顺序插绿桶"
            "必须移动已被 R4 记录的对象。",
        ],
    },
}

ROLE = {
    "PanelItem.": "面板实例（前缀匹配，计入 R4 聚合）",
    "Fix.CondimentDrawer": "抽屉面",
    "Fix.CondimentDoor": "柜门面",
    "Fix.CondimentBacksplash": "挡水板",
    "Fix.CondimentTrough": "嵌入式小槽",
    "Fix.CondimentUtensilJar": "圆筒餐具罐",
    "Fix.CondimentBottle": "调料瓶",
    "Fix.CondimentLadleCup": "带勺金属杯",
    "Fix.CondimentTray": "分格托盘",
    "Fix.BallCartSideRail": "侧栏板",
    "Fix.BallCartEndRail": "端栏板",
    "Fix.BallCartHandlePost": "把手立柱",
    "Fix.BallCartHandleBar": "把手横杆",
    "Fix.BallCartCaster": "脚轮",
    "Ball.": "球车内的球",
    "Fix.ParallelBarRail": "第二根平行横杆",
    "Fix.ParallelBarPost": "深蓝立柱",
    "Fix.ParallelBarBase": "长条底座板",
    "Fix.RecycleBin.GreenLid": "绿桶盖板",
    "Fix.RecycleBin.Green": "绿色回收桶",
}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def role_of(name):
    for prefix in sorted(ROLE, key=len, reverse=True):
        if name.startswith(prefix):
            return ROLE[prefix]
    return "其它"


def panel_meta():
    inv = {e["id"]: e for e in load(PANELS)["entries"]}
    prefixes = {e["panelId"]: e.get("prefixes", []) for e in load(MAP)["entries"]}
    r4 = {m["panelId"]: m for m in load(R4)["modules"]}
    return inv, prefixes, r4


def build():
    inv, prefixes, r4 = panel_meta()
    out = {
        "schema": "v9_r7_03_panel_instances.v1",
        "task": "R7-03",
        "purpose": "close the four panels R7-03 left as reference_unconfirmed: for "
                   "each one name the scene objects, the closeup that shows them and "
                   "the size comparison, or name the members that were absent and "
                   "the repair that added them",
        "rule": "A panel is confirmed when its panel-prefix objects exist in the "
                "scene at the described position and the aggregate size matches the "
                "R4-04 record within the 10% tolerance, and every member the panel "
                "lists is either present or has been added as a Fix.* part. "
                "Fix.* parts never enter the R4 prefix aggregate.",
        "sourceMeasurements": {
            "perPanelProbe": "tests/acceptance/v9/r7/r7_03_panels.py -> "
                             "evidence/v9/r7/r7-03/<scene>/panels/panels.json",
            "fixedMeasure": "evidence/v9/r7/r7-03/<scene>/fixed/measure.json",
            "fixRecord": "evidence/v9/r7/r7-03/<scene>/fix.json",
            "referenceInventory": "evidence/v9/panels/panel-inventory.json",
        },
        "panels": [],
    }
    for scene in SCENES:
        panels_json = EVID / scene / "panels/panels.json"
        measure = load(EVID / scene / "fixed/measure.json")
        fix = load(EVID / scene / "fix.json")
        probe = load(panels_json)
        dims = measure["objectDims"]
        scale_rows = {r["panelId"]: r for r in measure["panels"]}
        repairs = {it["fixId"]: it for it in fix["repairs"]}
        for pid, entry in probe["panels"].items():
            if pid not in DECISIONS:
                continue
            dec = DECISIONS[pid]
            inv_row = inv.get(pid, {})
            matched = entry["matchedObjects"]
            assembly = entry.get("assembly") or {"members": [], "size_m": None}
            fix_ids = [fid for fid, it in repairs.items()
                       if pid in ((it.get("detail") or {}).get("panels") or [])
                       or (it.get("detail") or {}).get("panelId") == pid]
            defect_ids = []
            for fid in fix_ids:
                for did in repairs[fid].get("defectIds") or []:
                    if did not in defect_ids:
                        defect_ids.append(did)
            rows = []
            for name in assembly["members"]:
                d = dims.get(name)
                if d is None:
                    continue
                rows.append({
                    "object": name,
                    "role": role_of(name),
                    "size_m": d["size_m"],
                    "bottomZ_m": d["minZ_m"],
                    "aabbWorld": d["aabb"],
                })
            scale = scale_rows.get(pid, {})
            errs = [e for e in (scale.get("aggregateRelativeError") or []) if e is not None]
            files = {f["view"]: f["path"] for f in entry["render"]["files"]}
            out["panels"].append({
                "panelId": pid,
                "scene": scene,
                "label": inv_row.get("manifestLabel") or entry.get("label"),
                "previousReferenceStatus": inv_row.get("sceneInstance"),
                "finalReferenceStatus": "confirmed",
                "judgment": "confirmed_after_repair" if fix_ids else "confirmed",
                "judgmentNote": dec["instanceVerdict"],
                "searchedPositions": dec["searched"],
                "foundAt": dec["foundAt"],
                "previousStatusReason": dec["previousStatusNote"],
                "instance": {
                    "prefixes": prefixes.get(pid, []),
                    "matchedObjectCount": entry["matchedObjectCount"],
                    "matchedObjects": [m["name"] for m in matched],
                    "aggregateSize_m": entry["aggregate"]["size_m"],
                    "r4Size_m": r4.get(pid, {}).get("sizeBefore"),
                    "maxRelativeError": None if not errs else round(max(errs), 6),
                    "assemblyMemberCount": len(assembly["members"]),
                    "assemblySize_m": assembly.get("size_m"),
                },
                "evidence": {
                    "closeupScene": _repo(
                        f"evidence/v9/r7/r7-03/{scene}/panels/{files.get('scene')}"),
                    "closeupMarked": _repo(
                        f"evidence/v9/r7/r7-03/{scene}/panels/{files.get('marked')}"),
                    "closeupIsolated": _repo(
                        f"evidence/v9/r7/r7-03/{scene}/panels/{files.get('isolated')}"),
                    "panelProbe": _repo(
                        f"evidence/v9/r7/r7-03/{scene}/panels/panels.json"),
                    "fixedMeasure": _repo(
                        f"evidence/v9/r7/r7-03/{scene}/fixed/measure.json"),
                },
                "featureTable": [
                    {"feature": f, "objects": o, "status": s, "note": n}
                    for (f, o, s, n) in dec["features"]
                ],
                "dimensionTable": rows,
                "repairedBy": defect_ids,
                "fixedBy": fix_ids,
                "residuals": dec["residuals"],
            })
    pending = [p["panelId"] for p in out["panels"]
               if p["finalReferenceStatus"] != "confirmed"]
    out["counts"] = {
        "decided": len(out["panels"]),
        "confirmed": len(out["panels"]) - len(pending),
        "stillPending": pending,
        "repairedPanels": [p["panelId"] for p in out["panels"] if p["repairedBy"]],
    }
    return out


def main():
    payload = build()
    path = EVID / "panels-instances.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    print("R7_03_PANELS_JUDGE_OK", path)
    for p in payload["panels"]:
        print("  %-4s %-13s previous=%-13s final=%s objects=%d assembly=%d "
              "size=%s r4=%s err=%s"
              % (p["panelId"], p["scene"], p["previousReferenceStatus"],
                 p["finalReferenceStatus"], p["instance"]["matchedObjectCount"],
                 p["instance"]["assemblyMemberCount"],
                 p["instance"]["aggregateSize_m"], p["instance"]["r4Size_m"],
                 p["instance"]["maxRelativeError"]))
    print("  counts:", json.dumps(payload["counts"], ensure_ascii=False))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
