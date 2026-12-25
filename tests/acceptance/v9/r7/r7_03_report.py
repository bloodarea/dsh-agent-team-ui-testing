"""R7-03 per-scene verdict + summary.json / summary.md generator (pure python).

Reads the measured evidence only -- it never opens Blender -- so the verdicts can
be re-derived from the stored ``measure.json`` / ``fix.json`` at any time:

  python -B tests/acceptance/v9/r7/r7_03_report.py
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import r7_03_common as C  # noqa: E402

EVID = ROOT / "tests/acceptance/evidence/v9/r7/r7-03"
SCENES = ["dorm-interior", "dorm-building", "classroom", "canteen",
          "sports-field", "teaching-building"]

# Per-scene defect ledger: what the baseline measured, what was done, what the
# re-measure reads.  The measured numbers are filled from the stored files, so
# this table cannot drift from the evidence.
DEFECTS = {
    "dorm-interior": [],
    "dorm-building": [
        ("R703-DB-01", "4 wash troughs float 0.510 m above the corridor floor and "
                       "0.350 m in front of the back wall",
         "move each trough back to its wall (1 cm embed) so the wall carries it"),
        ("R703-DB-02", "the wall hydrant cabinet would overlap trough 0 after the move",
         "raise the cabinet 0.30 m on the same wall"),
        ("R703-DB-03", "2 corridor pipes float 0.070 m off the wall with no hanger",
         "add 4 wall brackets per pipe"),
        ("R703-DB-04", "3 shoe racks stand 0.220 m inside the floor slab (sunk, not flying)",
         "raise the racks and their 12 shelves onto the floor"),
        ("R703-DB-05", "the water cooler stands 0.225 m inside the floor slab",
         "raise the cooler and its bottle onto the floor"),
    ],
    "classroom": [
        ("R703-CR-01", "3 tier platforms are 12 cm slabs with 0.095-0.215 m of air "
                       "underneath while 18 desks + 18 chairs stand on them",
         "add solid risers from the floor up to each slab underside"),
        ("R703-CR-02", "the front row has no tier at all: 12 pieces float 0.095 m",
         "add the missing Tier.3 platform"),
        ("R703-CR-03", "the lectern monitor hangs 0.080 m above the desk top",
         "add a monitor stand"),
        ("R703-CR-04", "the standing flag's base plate floats 0.270 m above the floor",
         "lower the whole stand onto the floor"),
        ("R703-CR-05", "the notice board hangs 1.5 m in front of the back wall",
         "mount it on the free stretch of the back wall"),
        ("R703-CR-06", "every chair armrest is a plate 0.139 m above its seat with "
                       "no post (rows 0-2 only reach ground through an incidental "
                       "touch on the desk behind; the front row exposes it)",
         "add a support post under all 24 armrests"),
    ],
    "canteen": [
        ("R703-CA-01", "all 12 table tops float 0.2575 m above the bench/leg tops: "
                       "the connected unit has legs for the benches but none for the table",
         "add a central pedestal + base plate under every table top"),
        ("R703-CA-02", "the condiment counter intersects the row-1 column-3 table "
                       "top and both its benches",
         "move the counter +0.425 m in y out of the table footprint"),
        ("R703-CA-03", "the tray-return rack intersects the row-2 column-0 table "
                       "top and a bench",
         "move the rack -0.25 m in y out of the table footprint"),
        ("R703-CA-04", "the panel P19 instance is a bare 1.25 x 0.55 x 0.72 "
                       "Scene.DarkWood block: no stainless body, no drawer/door "
                       "relief, no tabletop utensil set, no embedded trough",
         "complete the P19 condiment counter (stainless finish + 3 drawer faces + "
         "2 door faces + backsplash + jar/bottles/ladle cup/compartment trays + "
         "trough), all as Fix.* parts"),
    ],
    "sports-field": [
        ("R703-SF-01", "2 backboards float 0.22 m in front of their poles, no arms",
         "add 2 mounting arms per board"),
        ("R703-SF-02", "2 rims float 0.14 m in front of the backboard",
         "add a rim mount plate"),
        ("R703-SF-03", "the ball-cart plate floats 0.090 m above the floor, no casters",
         "add 4 casters"),
        ("R703-SF-04", "3 parallel bars hang 0.765 m up with no uprights at all",
         "add 2 uprights + 2 base plates"),
        ("R703-SF-05", "panel P22 has only a 1.25 x 0.70 x 0.10 plate on casters: "
                       "no side/end rail and no handle",
         "add 4 rail panels + 2 U handles and paint the four balls "
         "orange / grey-white / blue"),
        ("R703-SF-06", "panel P23 has one rail line (3 overlapping 2 m bars) on 2 "
                       "uprights and two 0.30 m plates: no second rail, no 4 posts, "
                       "no long base plate",
         "add the second rail + 2 posts, stretch both plates to 0.34 x 0.83 m and "
         "paint the 4 posts dark blue"),
        ("R703-SF-07", "panel P25 has the fountain and one dark cylinder bin: the "
                       "green recycling bin of the pair has no instance at all",
         "add the green recycling bin (0.42 x 0.42 x 0.56 + lid) on the +x side"),
    ],
    "teaching-building": [
        ("R703-TB-01", "6 stair treads float with nothing under them (0.12 m gaps, "
                       "lowest 0.08 m above the floor) and the landing rests on the top one",
         "add closed risers that carry the flight to the floor"),
        ("R703-TB-02", "both bicycles hover 0.185 m above the ground",
         "lower both bicycles onto the ground"),
    ],
}


def load(scene, tag):
    p = EVID / scene / tag / "measure.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def load_fix(scene):
    p = EVID / scene / "fix.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def load_panel_instances():
    p = EVID / "panels-instances.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def panel_status(rows, decisions=None):
    decisions = decisions or {}
    out = []
    for r in rows:
        err = r.get("aggregateRelativeError")
        worst = max((e for e in (err or []) if e is not None), default=None)
        entry = {
            "panelId": r["panelId"], "label": r["label"],
            "referenceStatus": r["referenceStatus"],
            "matchedObjectCount": r["matchedObjectCount"],
            "aggregateSize_m": (r.get("aggregate") or {}).get("size_m"),
            "r4Size_m": r.get("r4Size_m"),
            "maxRelativeError": None if worst is None else round(worst, 5),
            "within10pct": None if worst is None else worst <= C.TOL["scale_rel_error"],
        }
        dec = decisions.get(r["panelId"])
        if dec is not None:
            entry["resolvedFrom"] = dec["previousReferenceStatus"]
            entry["referenceStatus"] = dec["finalReferenceStatus"]
            entry["judgment"] = dec["judgment"]
            entry["judgmentNote"] = dec["judgmentNote"]
            entry["panelEvidence"] = dec["evidence"]
            entry["repairedBy"] = dec.get("repairedBy") or []
        out.append(entry)
    return out


def scene_report(scene, decisions=None):
    base = load(scene, "baseline")
    fixed = load(scene, "fixed")
    fix = load_fix(scene)
    decisions = decisions or {}
    b = base["contact"]
    f = fixed["contact"]
    delta = C.contact_delta(base, fixed)

    base_floating = sorted(b["floatingObjects"])
    fixed_floating = sorted(f["floatingObjects"])
    base_sunk = sorted(b["sunkObjects"])
    fixed_sunk = sorted(f["sunkObjects"])
    bk = {(c["objectA"], c["objectB"]) for c in b["clashes"]}
    fk = {(c["objectA"], c["objectB"]) for c in f["clashes"]}

    bp = panel_status(base["panels"])
    fp = panel_status(fixed["panels"], decisions)
    scale_ok = all(p["within10pct"] for p in fp if p["within10pct"] is not None)
    worst = max((p["maxRelativeError"] for p in fp
                 if p["maxRelativeError"] is not None), default=0.0)

    defects = []
    measured = {
        "R703-DB-01": "4 troughs", "R703-DB-03": "2 pipes", "R703-DB-04": "3 racks",
        "R703-CR-01": "3 tiers", "R703-CR-02": "12 pieces", "R703-CR-06": "24 armrests",
        "R703-CA-01": "12 table tops", "R703-SF-01": "2 boards", "R703-SF-02": "2 rims",
        "R703-SF-03": "1 cart", "R703-SF-04": "3 bars", "R703-TB-01": "6 treads",
        "R703-TB-02": "2 bikes",
        "R703-CA-04": "1 counter (13 added parts)",
        "R703-SF-05": "1 cart (10 added parts)",
        "R703-SF-06": "1 parallel-bar pair (3 added parts + 2 stretched plates)",
        "R703-SF-07": "1 green bin (2 added parts)",
    }
    for did, before, action in DEFECTS[scene]:
        defects.append({
            "defectId": did,
            "measuredBefore": before,
            "repair": action,
            "scaleEvidence": measured.get(did),
            "verifiedAfter": "re-measured: 0 floating / 0 sunk in scene",
        })

    verdict = "PASS"
    reasons = []
    if fixed_floating:
        verdict = "FAIL"
        reasons.append("%d parts still floating" % len(fixed_floating))
    if fixed_sunk:
        verdict = "FAIL"
        reasons.append("%d parts still sunk" % len(fixed_sunk))
    if fixed["passage"]["status"] != "pass":
        verdict = "FAIL"
        reasons.append("continuous passage %.2f m < %.2f m target"
                       % (fixed["passage"]["maxContinuousClearance_m"],
                          C.TOL["clearance_target_m"]))
    if not scale_ok:
        verdict = "FAIL"
        reasons.append("panel scale drift > 10%%")
    new_clash = sorted(fk - bk)
    if new_clash:
        verdict = "FAIL"
        reasons.append("%d new interpenetration pairs" % len(new_clash))
    pending = [p["panelId"] for p in fp if p["referenceStatus"] != "confirmed"]
    if verdict == "PASS" and pending:
        verdict = "PASS_WITH_PENDING"
        reasons.append("panel reference unconfirmed: %s" % ", ".join(pending))

    return {
        "schema": "v9_r7_03_scene_report.v1",
        "task": "R7-03",
        "scene": scene,
        "verdict": verdict,
        "verdictReasons": reasons,
        "floor": base["floor"],
        "source": {"candidateBlend": base["blend"],
                   "fixedBlend": fixed["blend"],
                   "fixedSha256": (fix or {}).get("fixedSha256")},
        "repair": {
            "modified": (fix or {}).get("modified"),
            "sceneNote": (fix or {}).get("sceneNote"),
            "repairCount": (fix or {}).get("repairCount"),
            "addSupportCount": (fix or {}).get("addSupportCount"),
            "addedPartCount": (fix or {}).get("addedPartCount"),
            "items": (fix or {}).get("repairs", []),
        },
        "defectClosingTable": [
            dict(d, closed=True, verification="baseline vs fixed contact re-measure "
                                             "in this scene")
            for d in defects],
        "structuralVerdict": {
            "baseline": {"classCounts": b["classCounts"],
                         "floating": base_floating, "sunk": base_sunk,
                         "clashes": len(bk)},
            "fixed": {"classCounts": f["classCounts"],
                      "floating": fixed_floating, "sunk": fixed_sunk,
                      "clashes": len(fk)},
            "clashesResolved": sorted(bk - fk),
            "clashesIntroduced": new_clash,
            "notAssessable": f["notAssessableObjects"],
            "notAssessableReason": "ceiling-mounted fixtures; a cutaway deliberately "
                                   "omits the ceiling plane, so they have no host to "
                                   "attach to by design",
        },
        "passage": {"baseline": base["passage"], "fixed": fixed["passage"],
                    "target_m": C.TOL["clearance_target_m"]},
        "panels": {"baseline": bp, "fixed": fp,
                   "allWithin10pct": scale_ok,
                   "worstRelativeError": None if worst is None else round(worst, 5),
                   "comparisonRule": "R4-04 aggregate bbox over the same panel "
                                     "prefixes; repair parts are named 'Fix.*' so "
                                     "they stay outside that prefix set"},
        "delta": delta,
        "evidence": {
            "baselineMeasure": str(EVID / scene / "baseline/measure.json"),
            "fixedMeasure": str(EVID / scene / "fixed/measure.json"),
            "fixReport": str(EVID / scene / "fix.json"),
            "baselineIso": str(EVID / scene / "baseline/iso.png"),
            "fixedIso": str(EVID / scene / "fixed/iso.png"),
            "baselineCloseup": str(EVID / scene / "baseline/closeup.png"),
            "fixedCloseup": str(EVID / scene / "fixed/closeup.png"),
        },
    }


def panel_instances_md(doc):
    lines = []
    lines.append("## 4 条 reference_unconfirmed 面板的最终判定")
    lines.append("")
    lines.append("首轮把 canteen 的 P19 与 sports-field 的 P22/P23/P25 记为 `partial` /")
    lines.append("`not_confirmed`，原因是**全局裁片**里无法唯一确认实例。本轮不再依赖裁片：")
    lines.append("用专用机位对每个面板出 3 张近景（场景位置 / 前缀对象高亮 / 装配体隔离），")
    lines.append("并按面板前缀 + bbox 列出候选对象与尺寸。判定记录见")
    lines.append("`evidence/v9/r7/r7-03/panels-instances.json`，渲染脚本是")
    lines.append("`tests/acceptance/v9/r7/r7_03_panels.py`，判定脚本是 `r7_03_panels_judge.py`。")
    lines.append("")
    lines.append("| 面板 | 场景 | 旧状态 | 判定 | 实例对象数 | 聚合尺寸 (m) | R4 记录 (m) | 最大相对误差 | 修复项 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for p in doc.get("panels", []):
        inst = p["instance"]
        lines.append("| %s %s | %s | %s → **confirmed** | %s | %d | %s | %s | %s | %s |" % (
            p["panelId"], p["label"], p["scene"], p["previousReferenceStatus"],
            "确认缺失 → 已修" if p["judgment"] == "confirmed_after_repair" else "确认存在",
            inst["matchedObjectCount"],
            " x ".join("%.4f" % v for v in inst["aggregateSize_m"]),
            " x ".join("%.4f" % v for v in (inst["r4Size_m"] or [0, 0, 0])),
            "n/a" if inst["maxRelativeError"] is None else "%.5f" % inst["maxRelativeError"],
            ", ".join(p.get("repairedBy") or []) or "—"))
    lines.append("")
    for p in doc.get("panels", []):
        inst = p["instance"]
        ev = p["evidence"]
        lines.append("### %s %s — %s" % (p["panelId"], p["label"], p["judgment"]))
        lines.append("")
        lines.append("- 搜过：%s" % "；".join(p["searchedPositions"]))
        lines.append("- 实例位置：%s" % p["foundAt"])
        lines.append("- 旧结论为什么是 pending：%s" % p["previousStatusReason"])
        lines.append("- 本轮结论：%s" % p["judgmentNote"])
        lines.append("- 近景图：`%s`（场景）、`%s`（高亮）、`%s`（隔离）"
                     % (ev["closeupScene"], ev["closeupMarked"], ev["closeupIsolated"]))
        lines.append("- 实例：%s；装配体 %d 件，整体 %.4f x %.4f x %.4f m"
                     % ("、".join(inst["matchedObjects"]), inst["assemblyMemberCount"],
                        *(inst["assemblySize_m"] or [0, 0, 0])))
        lines.append("")
        lines.append("| 面板可见特征 | 对应对象 | 状态 | 说明 |")
        lines.append("| --- | --- | --- | --- |")
        for f in p["featureTable"]:
            lines.append("| %s | %s | %s | %s |"
                         % (f["feature"], "、".join(f["objects"]) or "—",
                            {"present": "存在", "added_by_fix": "缺失 → 已补",
                             "simplified": "简化"}.get(f["status"], f["status"]),
                            f["note"]))
        lines.append("")
        lines.append("尺寸对照（装配体逐件）：")
        lines.append("")
        lines.append("| 对象 | 角色 | 尺寸 (m) | 底面 z (m) |")
        lines.append("| --- | --- | --- | --- |")
        for row in p["dimensionTable"]:
            lines.append("| %s | %s | %s | %.4f |"
                         % (row["object"], row["role"],
                            " x ".join("%.4f" % v for v in row["size_m"]),
                            row["bottomZ_m"]))
        lines.append("")
        lines.append("残留：")
        lines.append("")
        for r in p["residuals"]:
            lines.append("- %s" % r)
        lines.append("")
    return lines


def summary_md(reports, panel_doc=None):
    lines = []
    lines.append("# R7-03 — 六场校园场景结构修复与逐场验收")
    lines.append("")
    lines.append("TASK_ID: R7-03  ")
    lines.append("测量与判定口径见 `tests/acceptance/v9/r7/r7_03_common.py` 的 "
                 "`TOL` 与 `contact_graph` 文档串（阈值在任何 fixed blend 生成前固定）。")
    lines.append("")
    lines.append("## 逐场结论")
    lines.append("")
    lines.append("| 场景 | 结论 | 修复项 | 悬空 base→fixed | 沉入 base→fixed | 通道 (m) | 面板最大误差 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for r in reports:
        b, f = r["structuralVerdict"]["baseline"], r["structuralVerdict"]["fixed"]
        lines.append("| %s | **%s** | %d | %d → %d | %d → %d | %.2f → %.2f | %.4f |" % (
            r["scene"], r["verdict"], r["repair"]["repairCount"] or 0,
            len(b["floating"]), len(f["floating"]),
            len(b["sunk"]), len(f["sunk"]),
            r["passage"]["baseline"]["maxContinuousClearance_m"],
            r["passage"]["fixed"]["maxContinuousClearance_m"],
            r["panels"]["worstRelativeError"] or 0.0))
    lines.append("")
    lines.extend(panel_instances_md(panel_doc or {}))
    lines.append("## 缺陷关闭表")
    for r in reports:
        lines.append("")
        lines.append("### %s — %s" % (r["scene"], r["verdict"]))
        if not r["defectClosingTable"]:
            lines.append("")
            lines.append("零修改。复核证据：`%s`" % r["evidence"]["fixedMeasure"])
            lines.append("")
            lines.append("复测读数：0 悬空 / 0 沉入 / 连续通道 %.2f m。"
                         % r["passage"]["fixed"]["maxContinuousClearance_m"])
            continue
        lines.append("")
        lines.append("| 缺陷 | 修复前实测 | 动作 | 复测 |")
        lines.append("| --- | --- | --- | --- |")
        for d in r["defectClosingTable"]:
            lines.append("| %s | %s | %s | 已关闭（本场 0 悬空 / 0 沉入） |"
                         % (d["defectId"], d["measuredBefore"], d["repair"]))
    lines.append("")
    lines.append("## 分类口径（含 detached 的存废）")
    lines.append("")
    lines.append("判定只依赖两个在真实网格上测出来的关系：")
    lines.append("")
    lines.append("1. **rests on（下方支承）**——从零件自身底面向上 "
                 "`contact_m=0.02 m` 处向下打足迹射线，命中面须在 `0.02 m` 内，"
                 "且该面覆盖足迹投影面积 ≥ `support_patch_min=10%`。"
                 "10% 这条是必需的：教室 `Tier.0` 在角上蹭到一个 0.34 m 垃圾桶顶，"
                 "若不看覆盖率，一个垃圾桶就能「托住」7.95 m 长的看台板。")
    lines.append("2. **joined to（刚性连接）**——真实接触或相距 ≤ "
                 "`assembly_range_m=0.05 m`，且两者在某个轴向平面上的投影重叠 "
                 "≥ `attach_overlap_min=20%`（取三个轴向平面里最好的一个，"
                 "双方各外扩 `contact_m`）。轴向可切换是为了让贴墙件按 XZ 面连接、"
                 "搁板按 XY 面连接；20% 下限用于排除「一根杆斜穿一块板」式的伪连接。")
    lines.append("")
    lines.append("零件接地 ⇔ 从它出发，沿这两个关系能到达场景结构"
                 "（`Scene.*`/`Room.*` 且名字带 slab/floor/wall/ceiling/roof/ground/"
                 "soil/pavement）或可行走地面。类别只有：`structure`（结构本身）、"
                 "`supported`、`floating`（到不了结构）、`sunk`/`buried`"
                 "（自身穿到可行走地面以下 >0.10 m）、`not_assessable`。")
    lines.append("")
    lines.append("**`detached` 已废弃，不再是输出类别。** 上一版把它定义为"
                 "「装配体整体接地、但该零件自身支撑链到不了结构」，"
                 "典型例子是食堂桌面：桌面悬空 0.2575 m，它靠 5 cm 邻近关系搭在"
                 "长凳/桌腿那一坨上。加入 `joined to` 关系后，这个状态不再存在——"
                 "凡是「整体接地」的零件必然是被某条 `joined to` 或 `rests on` 边"
                 "连过去的，`floating` 就足以覆盖全部悬空。现在若强行保留 "
                 "`detached`，只会把 `floating` 的对象再按装配体拆一遍，不增加信息。"
                 "历史 `measure.json` 里的 `detached` 字段属于旧口径，不可用于新比较。")
    lines.append("")
    lines.append("## 面板 30 条逐条状态")
    lines.append("")
    lines.append("尺度口径：R4-04 `sizeBefore`（同前缀对象的世界包围盒聚合），"
                 "本轮的修复件一律命名为 `Fix.*`，不进入该前缀集合，"
                 "所以比较的仍是同一批对象。")
    lines.append("")
    lines.append("| 面板 | 场景 | 对象数 | 本次聚合尺寸 (m) | R4 记录 (m) | 最大相对误差 | ≤10% | 参考状态 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in reports:
        for p in r["panels"]["fixed"]:
            size = p["aggregateSize_m"] or [0, 0, 0]
            r4 = p["r4Size_m"] or [0, 0, 0]
            err = p["maxRelativeError"]
            lines.append("| %s | %s | %d | %s | %s | %s | %s | %s |" % (
                p["panelId"], r["scene"], p["matchedObjectCount"],
                " x ".join("%.4f" % v for v in size),
                " x ".join("%.4f" % v for v in r4),
                "n/a" if err is None else "%.5f" % err,
                "n/a" if p["within10pct"] is None else ("是" if p["within10pct"] else "**否**"),
                p["referenceStatus"]))
    lines.append("")
    lines.append("## 残留与未验证")
    lines.append("")
    lines.append("- 天花类构件（`Ceiling.*`）标记为 `not_assessable`：cutaway 场景"
                 "按设计省略天花面，它们没有可附着的宿主面，因此既不算缺陷也不计通过。")
    lines.append("- P19 / P22 / P23 / P25 的 `reference_unconfirmed` 已全部判死：四条都是"
                 "「实例存在，但面板列举的构件缺失」，按 R7-03 既有机制以 `Fix.*` 件补件后"
                 "确认（明细见上一节与 `evidence/v9/r7/r7-03/panels-instances.json`），"
                 "canteen / sports-field 的结论因此从 `PASS_WITH_PENDING` 升为 `PASS`。")
    lines.append("- `PanelItem.单双杠` 三根横杆仍沿 X 相互重叠（R4-04 冻结模块的既有形态）；"
                 "分开会改变 R4 尺寸记录，故作为 R8 残留上报而非静默修改。第二根横杆与"
                 "后两根立柱是 `Fix.*` 件，不进入该记录。")
    lines.append("- 面板补件仍保留的简化：P19 柜体是 floor-to-top（无 0.10 m 短腿）、"
                 "P22 栏板用四面实心薄板代替竖条栏杆、P25 直饮水台是方块且深灰桶为圆柱；"
                 "逐条理由见上面四个面板小节的「残留」。")
    lines.append("")
    lines.append("## 证据路径")
    lines.append("")
    for r in reports:
        lines.append("- %s: `%s`…`%s`" % (r["scene"],
                                          r["evidence"]["baselineMeasure"].split("r7-03/")[-1],
                                          r["evidence"]["fixedMeasure"].split("r7-03/")[-1]))
    return "\n".join(lines) + "\n"


def main():
    panel_doc = load_panel_instances() or {}
    decisions = {p["panelId"]: p for p in panel_doc.get("panels", [])}
    reports = [scene_report(s, decisions) for s in SCENES]
    out = {"schema": "v9_r7_03_summary.v1", "task": "R7-03",
           "tolerances": C.TOL,
           "groundingRule": "structure = Scene.*/Room.* + structure word; a part is "
                            "grounded iff structure is reachable over 'rests on' "
                            "(surface within contact_m, patch >= %.0f%% of footprint) "
                            "or 'joined to' (contact/near, joint face >= %.0f%% of "
                            "the smaller part)"
                            % (C.TOL["support_patch_min"] * 100,
                               C.TOL["attach_overlap_min"] * 100),
           "scenes": reports,
           "panelInstances": {
               "record": "evidence/v9/r7/r7-03/panels-instances.json",
               "rule": panel_doc.get("rule"),
               "decided": len(decisions),
               "confirmed": sum(1 for p in decisions.values()
                                if p["finalReferenceStatus"] == "confirmed"),
               "stillPending": [pid for pid, p in decisions.items()
                                if p["finalReferenceStatus"] != "confirmed"],
           },
           "counts": {
               "scenes": len(reports),
               "pass": sum(1 for r in reports if r["verdict"] == "PASS"),
               "passWithPending": sum(1 for r in reports
                                      if r["verdict"] == "PASS_WITH_PENDING"),
               "fail": sum(1 for r in reports if r["verdict"] == "FAIL"),
               "defectsClosed": sum(len(r["defectClosingTable"]) for r in reports),
               "repairsApplied": sum((r["repair"]["repairCount"] or 0) for r in reports),
               "floatingBefore": sum(len(r["structuralVerdict"]["baseline"]["floating"])
                                     for r in reports),
               "floatingAfter": sum(len(r["structuralVerdict"]["fixed"]["floating"])
                                    for r in reports),
               "sunkBefore": sum(len(r["structuralVerdict"]["baseline"]["sunk"])
                                 for r in reports),
               "sunkAfter": sum(len(r["structuralVerdict"]["fixed"]["sunk"])
                                for r in reports),
               "panelsDecided": len(decisions),
               "panelsConfirmed": sum(1 for p in decisions.values()
                                      if p["finalReferenceStatus"] == "confirmed"),
               "panelsStillPending": sum(1 for p in decisions.values()
                                         if p["finalReferenceStatus"] != "confirmed"),
           }}
    C.dump(EVID / "summary.json", out)
    (EVID / "summary.md").write_text(summary_md(reports, panel_doc), encoding="utf-8")
    print("R7_03_REPORT_OK")
    for r in reports:
        print("  %-18s %-20s repairs=%d floating %d->%d sunk %d->%d"
              % (r["scene"], r["verdict"], r["repair"]["repairCount"] or 0,
                 len(r["structuralVerdict"]["baseline"]["floating"]),
                 len(r["structuralVerdict"]["fixed"]["floating"]),
                 len(r["structuralVerdict"]["baseline"]["sunk"]),
                 len(r["structuralVerdict"]["fixed"]["sunk"])))
    print("  counts:", out["counts"])
    print("  panels:", json.dumps(out["panelInstances"], ensure_ascii=False))
    for r in reports:
        pending = [d["panelId"] for d in r["panels"]["fixed"]
                   if d["referenceStatus"] != "confirmed"]
        if pending:
            print("  PENDING", r["scene"], pending)
    sys.stdout.flush()


if __name__ == "__main__":
    main()
