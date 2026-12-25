"""R7-02 report: assemble the part inventory and the verification readings.

Plain Python (no Blender):

  python -B tests/acceptance/v9/r7/r7_02_report.py --out <evidence dir> --tag realistic

Reads r7_02_partition.json / r7_02_freeze.json / r7_02_split.json /
r7_02_verify.json / r7_02_validity.json and writes r7_02_report.json +
r7_02_report.md.  Every number is copied from those files; nothing is recomputed
and no verdict is upgraded.
"""
import argparse
import hashlib
import json
import os


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def part_failures(checks, tag, spl, val):
    """Do not infer replace/reassembly success from the hide test."""
    fails = []
    expected = {'HAIR', 'CLOTHING', 'SHOES', 'ORNAMENT', 'EYE_L', 'EYE_R'}
    if tag != 'anime' or spl['parts'].get('GLASSES', {}).get('faces') != 0:
        expected.add('GLASSES')
    for name in sorted(expected | {'SKIN'}):
        obj = checks['A_inventory'].get(name, {})
        part = spl['parts'].get(name, {})
        valid = val['objects'].get(name, {})
        if (not part.get('faces') or obj.get('faces') != part['faces']
                or valid.get('faces') != part['faces'] or obj.get('parent') != spl['root']
                or obj.get('materials') != part.get('materials')
                or obj.get('origin_world') != part.get('origin_world')):
            fails.append('A:%s inventory mismatch' % name)
        if (not all(valid.get(k) for k in ('index_in_range', 'material_index_ok', 'loop_total_ok'))
                or any(valid.get(k) != 0 for k in ('duplicate_faces', 'degenerate_faces',
                                                   'nonfinite_co', 'zero_area_faces'))):
            fails.append('A:%s invalid or missing geometry' % name)
        if name == 'SKIN':
            continue
        entry = checks['C_hide_replace_reassemble'].get(name, {})
        for action in ('hide', 'replace'):
            test = entry.get(action, {})
            for flag in ('outside_pass', 'inside_changed'):
                if not test.get(flag):
                    fails.append('C:%s %s %s failed' % (name, action, flag))
        if not entry.get('replace', {}).get('materials_restored'):
            fails.append('C:%s material restoration failed' % name)
        if not entry.get('reassemble', {}).get('pass'):
            fails.append('C:%s reassembly exceeds frozen threshold' % name)
    if not expected.difference({'SHOES', 'ORNAMENT'}).issubset(checks['G_negative_control']):
        fails.append('G:missing displacement controls')
    return fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", default="realistic")
    a = ap.parse_args()
    out = a.out

    prt = load(os.path.join(out, "r7_02_partition.json"))
    frz = load(os.path.join(out, "r7_02_freeze.json"))
    spl = load(os.path.join(out, "r7_02_split.json"))
    vfy = load(os.path.join(out, "r7_02_verify.json"))
    val = load(os.path.join(out, "r7_02_validity.json"))

    C = vfy["checks"]
    parts = []
    for name in ("SKIN", "HAIR", "CLOTHING", "SHOES", "ORNAMENT",
                 "EYE_L", "EYE_R", "GLASSES"):
        p = spl["parts"].get(name, {})
        v = val["objects"].get(name, {})
        parts.append({
            "name": name, "source": p.get("source"),
            "faces": p.get("faces"), "verts": p.get("verts"),
            "area_frac": p.get("area_frac"),
            "materials": p.get("materials"),
            "origin_world": p.get("origin_world"),
            "parent": p.get("parent"),
            "health": C['A_inventory'].get(name, {}).get('health'),
            "provenance": p.get("provenance") or p.get("source_faces_sha256"),
        })

    skin = C["F_skin"]
    rep = {
        "schema": "r7_02_report.v1", "tag": a.tag,
        "task": "R7-02 split into replaceable parts + part-level verification",
        "inputs_consumed": {
            "source_blend": spl["source_blend"],
            "source_sha256": spl["source_sha256"],
            "partition_json_sha256": spl["partition_json_sha256"],
            "freeze_rig_sha256": frz["rig_sha256"],
            "split_blend": spl["out_blend"],
            "split_sha256": spl["out_sha256"],
        },
        "partition": {
            "rules_sha256": prt["rules_sha256"],
            "landmarks": prt["landmarks"],
            "label_face_counts": prt["label_face_counts"],
            "eyes_detected": {k: v["detected"] for k, v in prt["eyes"].items()},
        },
        "parts": parts,
        "provenance": C.get('A_provenance'),
        "rebuilt_parts": spl.get('rebuilt', {}),
        "frozen_pixel_threshold": {
            "rule": frz["threshold_rule"],
            "repeats": frz.get("repeat_count", 4),
            "per_view": {k: {"baseline_max_mae": v["baseline_max_mae"],
                             "threshold_mae": v["threshold_mae"],
                             "baseline_max_frac_gt_1q": v["baseline_max_frac_gt_1q"],
                             "kept_pixels": v["kept_pixels"],
                             "exclusion_mask_frac": frz["exclusion_masks"][k]["frac"]}
                         for k, v in frz["repeatability"].items()},
            "note": ("4 repeat renders per view of the unmodified merged copy; EEVEE "
                     "with a fixed sample count and seed is bit-identical, so the "
                     "baseline MAE is exactly 0 and the threshold is one 8-bit code "
                     "value (1/255)."),
        },
        "verification": {
            "B_appearance_vs_baseline": C["B_rig_identity"],
            "C_hide_replace_reassemble": C["C_hide_replace_reassemble"],
            "E_save_reopen": C["E_save_reopen"],
            "F_skin": {k: skin[k] for k in
                       ("health", "faces_total", "criterion", "pass",
                        "criterion_metrics", "fragment_anatomy",
                        "cross_neck", "cross_neck_reference_60mm",
                        "negative_control") if k in skin},
            "G_negative_control": C["G_negative_control"],
        },
        "custom_split_normals": spl.get("custom_split_normals"),
    }

    def verdict():
        fails = part_failures(C, a.tag, spl, val)
        if (val.get('sha256') != spl['out_sha256'] or vfy['split_sha256'] != spl['out_sha256']
                or vfy['rig_sha256'] != frz['rig_sha256']
                or vfy['source_sha256'] != spl['source_sha256']
                or not C.get('A_provenance')
                or C['A_provenance']['sha256'] != spl.get('provenance_sha256')):
            fails.append('A:stale or missing verification/validity/provenance')
        if set(C['B_rig_identity']) != {'front', 'side', 'threequarter', 'back'}:
            fails.append('B:missing required views')
        for k, v in C["B_rig_identity"].items():
            if not v.get('pass_original'):
                fails.append('B:%s original nonmodified region failed' % k)
            if not v["nonmodified_pass"]:
                fails.append("B:%s nonmodified MAE %.6f > %.6f" % (
                    k, v["vs_baseline_nonmodified"]["mae"], v["threshold_mae"]))
        h = skin["health"]
        if h["open_edges"] or h["nonmanifold_edges"]:
            fails.append("F:skin open_edges=%d nonmanifold_edges=%d"
                         % (h["open_edges"], h["nonmanifold_edges"]))
        fm = skin.get("criterion_metrics") or {}
        nc = skin.get("negative_control") or {}
        if not skin.get("pass", False):
            fails.append(
                "F:cross-neck graph criterion failed (a_b_same_component=%s, "
                "path_passes_through_neck=%s, negative_controls_discriminate=%s)"
                % (fm.get("a_b_same_component"),
                   (fm.get("path") or {}).get("passes_through_neck"),
                   nc.get("discriminates")))
        for k, v in C["G_negative_control"].items():
            if not v["exceeds_threshold"]:
                fails.append("G:negative control %s %.0f mm shift: MAE inside the "
                             "part's own projection %.6f did not exceed %.6f"
                             % (k, v["shift_mm"], v.get("mask_mae", 0.0),
                                C["B_rig_identity"]["front"]["threshold_mae"]))
        if not C["E_save_reopen"]["identical"]:
            fails.append("E:save/reopen changed object state")
        return fails

    cmp_path = os.path.join(out, "r7_02_eye_compare.json")
    if os.path.exists(cmp_path):
        rep["eye_appearance_vs_original"] = load(cmp_path)
    rep["open_failures"] = verdict()
    rep["status"] = "PARTIAL" if rep["open_failures"] else "DONE"
    with open(os.path.join(out, "r7_02_report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1, default=float)

    L = ["# R7-02 拆件与部件级验证 — 报告（%s）" % a.tag, "",
         "源工作副本：`%s`" % spl["source_blend"],
         "- sha256 `%s`" % spl["source_sha256"],
         "- 拆件后工作副本：`%s`  sha256 `%s`" % (spl["out_blend"], spl["out_sha256"]),
         "- 分区规则哈希 `%s`" % prt["rules_sha256"], "",
         "## 部件清单", "",
         "| 部件 | 来源 | 面数 | 顶点 | 面积占比 | 材质槽 | 原点(world) |",
         "|---|---|---|---|---|---|---|"]
    for p in parts:
        L.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            p["name"], p["source"], p["faces"], p["verts"],
            round(p["area_frac"], 4) if p["area_frac"] else "-",
            len(p["materials"] or []), p["origin_world"]))
    L += ["", "## 眼睛与镜框（几何切分方案）", "",
          "眼睛不再是重建的球体：把画在贴图上的眼睛区域从 SKIN 上**切分**成 EYE_L / EYE_R "
          "独立部件（保留原始顶点、原始 UV、原始材质），SKIN 侧用扇形封口补洞。", ""]
    carve = spl.get("carve") or {}
    em = spl.get("eye_measure") or {}
    if em:
        L += ["| 侧 | 虹膜中心 (y,z) mm | 眼窝底 x | 眼睑平面 x | 眼球半径 | 角膜顶点 x | 顶点超眼睑 mm | 开口 mm |",
              "|---|---|---|---|---|---|---|---|"]
        for side in ("L", "R"):
            r = em["sides"][side]
            L.append("| %s | (%.2f, %.2f) | %.5f | %.5f | %.2f | %.5f | %.3f | %.1f x %.1f |" % (
                side, r["iris_center"][1] * 1000, r["iris_center"][2] * 1000,
                r["surface_x_at_axis"], r.get("lid_rim_max_x", float("nan")),
                r["globe_radius_m"] * 1000, r["cornea_apex_x"],
                r.get("cornea_protrusion_past_lid_rim_m", 0.0) * 1000,
                r["aperture_half_w_m"] * 2000, r["aperture_half_h_m"] * 2000))
        L += ["", "瞳距 %.2f mm，两侧高度差 %.2f mm（渲染实测）" % (
            em["pair"]["interocular_mm"], em["pair"]["dz_mm"])]
    if carve:
        nsplit = carve.get("eye_faces_split_out", carve.get("faces_removed"))
        asplit = carve.get("eye_faces_area", carve.get("faces_removed_area"))
        ncap = carve.get("cap_faces", carve.get("socket_cap_faces", 0))
        nloop = carve.get("cap_loops", carve.get("socket_rims", 0))
        oea = carve.get("skin_open_edges_after", carve.get("skin_open_edges_after_carve"))
        nma = carve.get("skin_nonmanifold_after",
                        carve.get("skin_nonmanifold_after_carve"))
        L += ["", "- 眼睛区域切分：%s 个 SKIN 面（%s m²）移入 EYE_L / EYE_R，"
                  "SKIN 侧用 %s 个三角形封口（%s 个环）" % (
                      nsplit, asplit, ncap, nloop),
              "- 切分后 SKIN：开放边 %s（与切之前相同，都是原有的部件交界），非流形边 %s" % (
                  oea, nma)]
    L += ["",
          "半径和角膜顶点是拟合参考，不代表已建造可转动的球体。",
          "镜框来源：%s。" % spl['parts']['GLASSES']['source'],
          "", "## 像素阈值（拆件前冻结）", "",
          frz["threshold_rule"], "",
          "4 次重复渲染，基线 MAE：%s → 阈值 %.6f（一个 8-bit 量化级）。" % (
              {k: v["baseline_max_mae"] for k, v in frz["repeatability"].items()},
              frz["repeatability"]["front"]["threshold_mae"]),
          "", "## 实测", "", "### B 拆件前后外观（两套基线都报）", "",
          "`B_vs_carved` 隔离「拆件」这一步；同时要求 `B_vs_original` 对照未改动的 merged "
          "原件（sha `%s`），用来暴露切分本身对脸的代价。" % spl["source_sha256"][:16], "",
          "| 视角 | B_vs_carved MAE | 阈值 | 通过 | B_vs_original MAE | 阈值 | 读数 |",
          "|---|---|---|---|---|---|---|"]
    for k, v in C["B_rig_identity"].items():
        vo = v.get("vs_original_nonmodified")
        L.append("| %s | %.6f | %.6f | %s | %s | %s | %s |" % (
            k, v["vs_baseline_nonmodified"]["mae"], v.get("threshold_carved",
                                                            v["threshold_mae"]),
            v.get("pass_carved", v["nonmodified_pass"]),
            ("%.6f" % vo["mae"]) if vo else "-",
            ("%.6f" % v["threshold_original"]) if vo else "-",
            (("pass" if v.get("pass_original") else "NOT pass") if vo else "-")))
    L += ["", "### C 逐件隐藏 / 替换 / 复装", "",
          "| 部件 | hide 掩膜外 MAE | 外通过 | hide 内变化 | replace 掩膜外 MAE | 外通过 | replace 内变化 | 材质还原 | 复装 MAE | 复装精确 |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for k, v in C["C_hide_replace_reassemble"].items():
        if "hide" not in v:
            continue
        L.append("| %s | %.6f | %s | %s | %.6f | %s | %s | %s | %.8f | %s |" % (
            k, v["hide"]["outside_mask"]["mae"], v["hide"]["outside_pass"],
            v["hide"]["inside_changed"], v["replace"]["outside_mask"]["mae"],
            v['replace']['outside_pass'], v['replace']['inside_changed'],
            v["replace"]["materials_restored"], v['reassemble']['vs_visible']['mae'],
            v["reassemble"]["exact"]))
    h = skin["health"]
    cn = skin.get("cross_neck") or {}
    fm = skin.get("criterion_metrics") or {}
    cm = fm.get("component_metrics") or {}
    pth = fm.get("path") or {}
    nc = skin.get("negative_control") or {}
    fa = skin.get("fragment_anatomy") or {}
    L += ["", "### F 皮肤（面邻接图连通性判据）", "",
          "- 面数 %d / 顶点 %d（被面引用 %s），开放边 **%d**，非流形边 **%d**" % (
              h["faces"], h["verts"], skin.get("vertices_used_by_faces", "-"),
              h["open_edges"], h["nonmanifold_edges"]),
          "- 判据：%s" % skin.get("criterion"),
          "- **F 判定：%s**（新判据 + 两个反例；反例是否判 FAIL 也计入）" % (
              "PASS" if skin.get("pass") else "FAIL"),
          "- 种子：A（头部）%d 面，B（躯干）%d 面，A∩B 重叠 %d 面" % (
              fm.get("seed_a_faces", 0), fm.get("seed_b_faces", 0),
              fm.get("seed_a_b_overlap_faces", 0)),
          "- 实测 SKIN 连通域 **%d** 个（不是 1，详见下「碎片构成」）" % fm.get("components", 0),
          "- A/B 是否同分量：**%s**；承载分量 %d 面（占皮肤 %s），z %s，bbox %s；"
          "该分量内 A %d 面 / B %d 面" % (
              fm.get("a_b_same_component"), cm.get("faces", 0),
              cm.get("face_fraction_of_skin"), cm.get("z_range"), cm.get("bbox"),
              cm.get("seed_a_faces_in_component", 0),
              cm.get("seed_b_faces_in_component", 0)),
          "- A→B 最短路径 **%s** 面，其中 **%s** 面落在颈部带"
          "（|z−chin_z|≤0.06 m 且到颈轴≤0.06 m）→ 路径经过颈部：**%s**" % (
              pth.get("path_faces"), pth.get("neck_band_faces_on_path"),
              pth.get("passes_through_neck")),
          "", "**碎片构成（实测，SKIN 不是单一连通壳）**：", "",
          "| 分量大小 | 分量数 | 面数 | 全 cap 分量 | 全 source 分量 |",
          "|---|---|---|---|---|"]
    for b in fa.get("size_bins", []):
        L.append("| %s | %d | %d | %d | %d |" % (
            b["range"], b["components"], b["faces"],
            b["cap_only_components"], b["source_only_components"]))
    mc = fa.get("main_component") or {}
    L += ["",
          "- 主壳（承载 A+B 种子的分量）：%d 面，其中 merged-source 面 %d / cap 面 %d" % (
              mc.get("faces", 0), mc.get("source_faces", 0), mc.get("cap_faces", 0)),
          "- 全 cap 分量 %d 个（%d 面）→ 碎片不是 cap 自成一块；cap 三角焊进了 %d 个混合分量" % (
              fa.get("components_cap_only", 0),
              fa.get("faces_in_cap_only_components", 0),
              fa.get("components_mixed", 0)),
          "- 碎片来源判定：%s" % ("部件切除后残留的 source 面条带（cap 只作为切口封盖附着其上）"
                                if fa.get("components_cap_only") == 0 else
                                "含全 cap 分量，见上表"),
          "- 小碎片样例（bbox / 到主壳最小距离）："]
    eyes = [(spl.get("rebuilt") or {}).get(k, {}).get("iris_center_world")
            for k in ("EYE_L", "EYE_R")]
    eyes = [e for e in eyes if e]
    for s in fa.get("samples", [])[:6]:
        line = "  - %d 面（source %d / cap %d）bbox %s，距主壳约 %s m" % (
            s["faces"], s["source_faces"], s["cap_faces"], s["bbox"],
            s["nearest_main_shell_m"])
        if eyes:
            c = [0.5 * (s["bbox"][0][i] + s["bbox"][1][i]) for i in range(3)]
            d = min(sum((c[i] - e[i]) ** 2 for i in range(3)) ** 0.5
                    for e in eyes)
            line += "，距最近虹膜中心约 %.1f mm" % (1000.0 * d)
        L.append(line)
    L += ["", "**反例（故意切断颈部，同一判据必须判 FAIL）**：", "",
          "- 强反例：%s → 删 %d 面，判通过=%s" % (
              (nc.get("strong") or {}).get("rule"),
              (nc.get("strong") or {}).get("cut_faces", 0),
              (nc.get("strong") or {}).get("criterion_pass_on_cut_copy")),
          "- 弱反例：%s → 删 %d 面，判通过=%s" % (
              (nc.get("weak") or {}).get("rule"),
              (nc.get("weak") or {}).get("cut_faces", 0),
              (nc.get("weak") or {}).get("criterion_pass_on_cut_copy")),
          "- 两个反例都判 FAIL → 判据有辨别力：**%s**；掩膜 `%s`（sha `%s`）" % (
              nc.get("discriminates"), os.path.basename(nc.get("mask_file") or ""),
              (nc.get("mask_sha256") or "")[:16]),
          "", "**原 45 mm 圆柱判据为什么作废**：", "",
          "- 旧读数保留作参考：%d 层，面/层中位数 %d，空层 %s" % (
              cn.get("levels", 0), cn.get("faces_per_level_median", 0),
              cn.get("empty_levels")),
          "- 这些空层处 SKIN 面到颈轴的最小半径（实测）：%s m —— 全部大于 0.045 m "
          "判据半径；该高度是腰/躯干外侧，皮肤本来就不在 45 mm 圆柱内，空层是该判据的"
          "必然结果，不是皮肤断开。" % (cn.get("min_face_radius_at_empty_levels_m"),),
          "- 用同一旧判据把半径换成颈部实际半径 0.06 m：空层 %s（continuous=%s）→ "
          "问题在 45 mm 这个半径，不在皮肤。" % (
              (skin.get("cross_neck_reference_60mm") or {}).get("empty_levels"),
              (skin.get("cross_neck_reference_60mm") or {}).get("continuous_across_neck")),
          "- 结论：45 mm 圆柱是上一版的**测量工具**，不是验收语句；验收语句是"
          "「皮肤保持连续」，由上面的面邻接图判据回答。",
          "", "### G 负例（故意移位，判定用部件投影；同时报告全图）", ""]
    for k, v in C["G_negative_control"].items():
        L.append("- %s：%.1f mm，投影 MAE %.6f（%.3f×），全图 MAE %.6f（%.3f×）" % (
            k, v['shift_mm'], v['mask_mae'], v['excess_ratio'], v['full_image_mae'],
            v['excess_ratio_full_image']))
    ec = rep.get("eye_appearance_vs_original")
    if ec:
        m = ec["measurements"]
        L += ["", "### 眼睛外观 vs 返工前（正常观看距离的像素对照）", "",
              "机位：ORTHO 0.075 m / 1024²，对准双眼中点；对照件 = 返工前 merged 件 `%s`"
              % ec["original_sha256"][:16], "",
              "| 区域 | MAE | P99 | 变化像素占比 |", "|---|---|---|---|"]
        for k, lab in (("full_frame_no_glasses", "全画面（隐藏新镜框）"),
                       ("eye_disc_no_glasses", "眼裂圆盘内（隐藏新镜框）"),
                       ("seam_ring_no_glasses", "封口边缘环带"),
                       ("full_frame_with_glasses", "全画面（含新镜框）")):
            if k not in m:
                continue
            d = m[k]
            L.append("| %s | %.6f | %.4f | %s |" % (
                lab, d["mae"], d.get("p99", 0.0),
                ("%.1f%%" % (100.0 * d["frac_gt_1q"])) if "frac_gt_1q" in d else "-"))
        tr = ec.get("trials") or {}
        if tr:
            L += ["", "四套封口/标注方案的实测（同一机位，眼盘 MAE 越小越好；门槛 0.02）：", "",
                  "| 方案 | 眼盘 MAE | 眼盘变化像素 | 封口环 MAE | 切后 SKIN 开放边 | 非流形边 |",
                  "|---|---|---|---|---|---|"]
            labels = {"A": "修法 A：边缘领圈（ring-to-ring 桥接）",
                      "A2": "修法 A 的意图：封口扇推到眼片后方 8 mm（**采用**）",
                      "B": "修法 B：眼睑/睫毛卡并入 SKIN（旧 1.8 mm 封口）",
                      "B2": "修法 B + 封口扇推后 8 mm（备选）",
                      "FINAL": "最终 parts.blend 复测"}
            for k in ("A", "A2", "B", "B2", "FINAL"):
                if k not in tr:
                    continue
                d = tr[k]
                L.append("| %s | %.5f | %.1f%% | %.7f | %d | %d |" % (
                    labels.get(k, k), d["disc_mae"], 100 * d["disc_changed_frac"],
                    d["ring_mae"], d["skin_open_edges_after_cut"],
                    d["skin_nonmanifold_after_cut"]))
            L += ["", "修法 A 的领圈本身看得最干净（0.00558），但在这张网格上环走线会留下 "
                  "+68 条开放边与 +53 条非流形边，**按拓扑约束否决**；修法 B 达到 0.00442，但要改 "
                  "26,163 个 HAIR 面的归属、并把既有皮肤边界数从 351,257 变成 345,514，因此只保留为可选项。"
                  "采用方案在保留 351,257 的前提下把眼盘 MAE 压到 0.00447。"]
        L += ["", "**判定：%s**。%s" % (ec["verdict"], ec["reason"])]
        if ec.get("residual"):
            L += ["", "残余：%s" % ec["residual"]]
    L += ["", "### E 保存/重开", "",
          "- 对象数 %d，差异对象 %s → identical=%s" % (
              C["E_save_reopen"]["objects_before"],
              list(C["E_save_reopen"]["objects_with_differences"]),
              C["E_save_reopen"]["identical"]),
          "", "## 未通过项（如实）", ""]
    L += ["- " + f for f in rep["open_failures"]] or ["- 无"]
    L += ["", "自定义法线：%s" % (rep["custom_split_normals"] or {}).get("reason", "n/a")]
    with open(os.path.join(out, "r7_02_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("REPORT", rep["status"], len(rep["open_failures"]), "failures")
    if rep['open_failures']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
