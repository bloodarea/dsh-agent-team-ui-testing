"""Rebuild R7-04 defect-closure.json for the v3 (third re-issue) anime asset.

Why this is a script and not a hand edit: the table carries 9 defect rows + the
observation list, every anime evidence item pins a sha256 prefix to a specific
PNG, and the tallies must stay consistent with the rows or r7_04_verify.py fails
the run. Deriving it keeps the sha prefixes tied to the files actually on disk.

Input : evidence/v9/r7/r7-04/defect-closure.json   (v2 table, kept as basis)
Output: same path, schema bumped to v4, round changed to v3

What changes vs v2:
  * captures.anime      -> new blend sha / vertex+face counts / topology note
  * D01 residual        -> adds "body hair shell is now an independent part
                           (17 self-connected components, 881,943 faces) while the
                           merged object is still a single closed manifold"
  * O-01                -> re-verified on the v3 images (prefixes updated)
  * O-05                -> stays OPEN: the dark collar band is still on the v3
                           picture. Evidence re-pinned + the two probes that
                           explain why the upstream texel-space fix did not
                           remove it are attached.
  * O-06                -> NEW: torn/sharded brooch+ruffle geometry (clay pass)
  * knownResiduals      -> NEW section: hair-root 0.5 mm inset layer contacts and
                           the 492 same-layer garment self-intersections, both
                           taken from the R7-01 rework report, not re-measured here

Usage:  python -B tests/acceptance/v9/r7/r7_04_table_v3.py
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
EV = ROOT / "tests" / "acceptance" / "evidence" / "v9" / "r7" / "r7-04"
TABLE = EV / "defect-closure.json"
ANIME = EV / "assembled" / "anime"

NEW_ANIME_SHA = "0cfcd8377cc813d0afc50f0f3ee04b9a22f7a4d790e9f41bc6ec3525e5adc696"
OLD_ANIME_SHA = "28f31ef0cec73dea6ca636f7460723af0e4380fb72813add4cdff47a074e1134"
V1_ANIME_SHA = "84394e2fab9dc15b9bcb6e45c407477c36bf337c677dfa4d9171417e801ede40"


def sha_prefix(path, n=16):
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    return h[:n]


def ev_item(kind, rel, note, view=None, pas=None):
    path = ROOT / rel
    rec = {"kind": kind, "path": rel, "sha256Prefix": sha_prefix(path), "note": note}
    if view:
        rec["view"] = view
    if pas:
        rec["pass"] = pas
    return rec


A = "tests/acceptance/evidence/v9/r7/r7-04/"
ANIME_NECK_TEX = A + "assembled/anime/anime_neck_closeup_tex.png"
ANIME_NECK_CLAY = A + "assembled/anime/anime_neck_closeup_clay.png"
ANIME_FACE_TEX = A + "assembled/anime/anime_face_closeup_tex.png"
ANIME_FACE_CLAY = A + "assembled/anime/anime_face_closeup_clay.png"
ANIME_FRONT_TEX = A + "assembled/anime/anime_front_tex.png"
ANIME_BACK_TEX = A + "assembled/anime/anime_back_tex.png"
REAL_NECK_CLAY = A + "assembled/realistic/realistic_neck_closeup_clay.png"
REAL_FACE_TEX = A + "assembled/realistic/realistic_face_closeup_tex.png"
REAL_FACE_CLAY = A + "assembled/realistic/realistic_face_closeup_clay.png"
REAL_FRONT_TEX = A + "assembled/realistic/realistic_front_tex.png"
REAL_SIDE_TEX = A + "assembled/realistic/realistic_side_tex.png"
REAL_BACK_TEX = A + "assembled/realistic/realistic_back_tex.png"

CROPS = A + "review-crops/"
PROBE = A + "probe/"

doc = json.loads(TABLE.read_text(encoding="utf-8"))

# Idempotency: this script APPENDS to the observation list, so re-running it
# would stack duplicate O-06 (and a duplicate changeLog entry). Drop anything
# this script itself owns before rebuilding it.
doc["observationsOutsideDefectList"] = [
    o for o in doc["observationsOutsideDefectList"] if o["id"] != "O-06"]
doc["changeLog"] = [c for c in doc["changeLog"] if c.get("at") != "2026-12-18"
                    or "二次元件第二次返工" not in str(c.get("what", ""))]

# ---------------------------------------------------------------- metadata
doc["schema"] = "r7-04-defect-closure/v4"
doc["round"] = ("R7-04 第三段 v3（二次元件第二次返工后重出；写实线仍未变）")
doc["generatedAt"] = "2026-12-18"

doc["changeLog"].append({
    "at": "2026-12-18",
    "what": ("二次元件第二次返工（body 发壳分离 + O-05 领口带 541 面重投影 + 发根环内推 "
             "0.5 mm），重出 assembled/anime/ 14 张；写实线 14 张未重渲，sha256 仍为 v1/v2 值。"),
    "why": ("v2 遗留两条问题：①body 头发与裙面仍共壳；②O-05 领口暗带在正式图上一眼可见。"
            "R7-01 为此把 body 发壳切成 17 个自连通域（881,943 面）并与裙面分手，"
            "同时把领口带 541 个桥接面重投影到白区（texel 空间 darkFrac 29.08%→0.00%）。"),
    "inputSha256": {
        "superseded": OLD_ANIME_SHA,
        "supersededV1": V1_ANIME_SHA,
        "current": NEW_ANIME_SHA,
    },
    "effects": [
        "O-05 复判：**未修复**。v3 图上暗红褐锯齿带仍在，宽度与形态与 v2 基本一致；"
        "实测暗色像素占比 0.3982（v2）→ 0.3798（v3），暗带未消失。",
        "新增 O-06：胸针/领口褶边上出现撕裂状碎片几何（clay 版可见，属几何非贴图）。",
        "O-01 在 v3 图上复核仍为 fixed（胸口完整，无星扇/破洞/污渍）。",
        "D01 残留补写：body 发壳已分离为独立部件（17 个自连通域 / 881,943 面），"
        "合并对象仍是单一闭合流形（连通域 1）。",
        "新增 knownResiduals：发根 0.5 mm 内推造成的层接触、492 条衣料组件内同层自交。",
        "9 条 D 判定状态未变（D01 closed / D02,D04,D08 still_open / D07,D09 deferred_to_R8 / "
        "D03,D05,D06 not_verifiable）；变的是 O-05 与新增 O-06。",
    ],
    "supersededEvidenceKept": (
        "assembled/anime/_superseded_before_O05fix/（v2 的 neck_closeup tex/clay、face_closeup tex "
        "与 manifest.v2_28f31ef0.json），供 O-05 / O-06 前后对照追溯。"
        "更早的 v1 前证据仍在 assembled/anime/_superseded_before_O01fix/。"),
})

# ---------------------------------------------------------------- captures
anime_cap = doc["sources"]["captures"]["anime"]
anime_cap.update({
    "blendSha256": NEW_ANIME_SHA,
    "supersededBlendSha256": OLD_ANIME_SHA,
    "supersededV1BlendSha256": V1_ANIME_SHA,
    "images": 14,
    "purpose": "r7_04_formal_review",
    "vertexCount": 3883892,
    "faceCount": 7768038,
    "connectedComponents": 1,
    "topology": "0/0/0/0, cleanup 后 incidence 全 2（单一闭合流形）",
    "partStructure": (
        "单对象 R7AnimeMerged，但 body 发壳已与裙面分离为独立部件："
        "17 个自连通域 / 881,943 面（R7-01 返工报告 partSeparation），"
        "合并对象整体仍是单一闭合流形（连通域 1）。"),
    "byteSize": 308239409,
})

# ---------------------------------------------------------------- D01
d01 = next(i for i in doc["items"] if i["id"] == "D01")
for e in d01["evidence"]:
    if e["path"] == ANIME_NECK_CLAY:
        e["sha256Prefix"] = sha_prefix(ROOT / ANIME_NECK_CLAY)
    elif e["path"] == ANIME_FRONT_TEX:
        e["sha256Prefix"] = sha_prefix(ROOT / ANIME_FRONT_TEX)
d01["residual"] = (
    "【v3 再写】v1 记录的『二次元连通域 56（8 个独立发壳未与主体缝合）』早已不成立；"
    "v2 写的『单一闭合流形（连通域 1）』**仍然成立**（v3 实测 connectedComponents=1、"
    "topology 0/0/0/0、cleanup 后 incidence 全 2）。"
    "v3 需要补充的是**部件结构**：body 发壳已从裙面分离，成为独立部件——"
    "17 个自连通域 / 881,943 面，与裙面不再共壳；发根环顶点内推 0.5 mm。"
    "**合并对象整体仍是单一闭合流形**，即『单壳 + 已分离的头发部件』，不是『多个散件』。"
    "仍成立的覆盖边界：**颈后接合环不在本工装覆盖范围**——neck_closeup 仅 az=90 正面；"
    "back 机位虽含颈后但线性放大率仅约 neck_closeup 的 1/8，不足以作验收证据，"
    "须引用 R7-01 的 after_neck_back_tex.png。不得据此宣称整圈接合全部干净。")
d01["evidence"].append(ev_item(
    "review_crop", CROPS + "O-05_v3_collar_band_clay_2x.png",
    "v3 clay 领口近景：褶边连续、无环形断裂，头身接合本身在 v3 仍成立；"
    "本图同时用来说明『暗带不是几何缺口』（见 O-05）。"))

# ---------------------------------------------------------------- O-01
o01 = next(o for o in doc["observationsOutsideDefectList"] if o["id"] == "O-01")
o01["statusNote"] = ("v1 由本工装发现并上报；经两次返工换版，v3 在新图上再次逐项复核确认"
                     "（不是引用他人结论）。")
o01["sawText"] = o01["sawText"].replace(
    "AFTER（新件 28f31ef0…）", "AFTER（v2 件 28f31ef0… / v3 件 0cfcd837… 均复核）")
for e in o01["evidence"]:
    if e.get("path") == ANIME_FACE_TEX:
        e["sha256Prefix"] = sha_prefix(ROOT / ANIME_FACE_TEX)
        e["note"] = "AFTER（v3）：胸口完整（白裙 + 向日葵胸针 + 黑金胸饰），无星扇/破洞/污渍。"
o01["evidence"].append(ev_item(
    "review_crop", CROPS + "anime_sternum_v3_2x.png",
    "v3 同框 2× 裁图：胸口中线两侧完整，胸针成形，未见 v1 的放射扇/破洞/褐色污渍。"))

# ---------------------------------------------------------------- D 表里其余引用 anime 的行，重钉 sha
for item in doc["items"]:
    for e in item.get("evidence") or []:
        p = e.get("path", "")
        if "assembled/anime/" in p and (ROOT / p).exists():
            e["sha256Prefix"] = sha_prefix(ROOT / p)

# ---------------------------------------------------------------- O-05 (STILL OPEN)
o05 = next(o for o in doc["observationsOutsideDefectList"] if o["id"] == "O-05")
o05["status"] = "open"
o05["statusNote"] = (
    "v3 复判：**未修复**。R7-01 报告称领口带 541 个桥接面已重投影到白色区、"
    "texel 空间 darkFrac 29.08%→0.00%，但正式图上的暗带**没有消失**——"
    "以本轮重出的 v3 图为准，不以报告为准。")
o05["severity"] = "medium"
o05["where"] = ("anime_neck_closeup_tex.png（下颌下方、白色褶边领上缘，横贯全宽）；"
                "review-crops/O-05_before_after_2x.png（左 v2 / 右 v3，同框同放大）")
o05["what"] = (
    "白色褶边领的上缘仍有一条深红褐色、边缘锯齿状的窄带，形态与 v2 基本一致。"
    "同机位 clay 版（anime_neck_closeup_clay.png）在该处是连续浅灰褶边、没有任何暗带，"
    "且两版之间该区域的 clay 像素**逐像素完全相同**（collar 框 max|Δ|=8，gt8 计数 0），"
    "说明几何未动、暗带不是缺口也不是新增几何。")
o05["measurement"] = {
    "darkBandPixelFraction": {
        "v2_28f31ef0": 0.3982,
        "v3_0cfcd837": 0.3798,
        "box": "review-image px x240..790, y690..790, min-channel<90",
        "note": "只降了 1.8 个百分点，属噪声量级；暗带仍在。",
    },
    "clayPassHasNoBand": True,
    "clayCollarRegionIdenticalToV2": True,
    "bandMedianSrgb255_v3": [125.9, 99.4, 94.6],
    "bandMedianSrgb255_v2": [125.5, 98.7, 93.8],
}
o05["evidence"] = [
    ev_item("capture", ANIME_NECK_TEX,
            "v3 领口近景：暗红褐锯齿带仍横贯领口上缘。", "neck_closeup", "tex"),
    ev_item("capture", ANIME_NECK_CLAY,
            "同机位 clay 反向对照：褶边连续、无暗带 → 不是几何缺口。",
            "neck_closeup", "clay"),
    ev_item("review_crop", CROPS + "O-05_before_after_2x.png",
            "同裁框 (180,650,860,800)、同 2× 放大的 v2/v3 对照；左右都有暗带。"),
    ev_item("review_crop", CROPS + "O-05_v3_collar_band_2x.png",
            "v3 暗带 2× 局部：暗带边缘锯齿清晰。"),
    ev_item("probe", PROBE + "o05-unlit.json",
            "无光照基色通道：暗带像素的 base colour 是亮的（中位 sRGB 198,63,28 vs 正式图 81,24,12；"
            "Rec.709 luma 88.8 vs 36.0，亮 2.38×，99.2% 的暗带像素亮过 1.8×）。"
            "所以暗带**不是**『面片采到深色 texel』，而是着色乘下去的结果——这推翻了 v2 记录的解释。"
            "（判据用 luma 而非 min-channel：发色橙 198,63,28 的 min-channel 仅 28，会被 min-channel 误判成暗。）"),
    ev_item("probe", PROBE + "o05-isolate.json",
            "在原始材质上逐项切断 Metallic / Roughness / Normal 三个输入，暗带均仍在"
            "（fracDark 恒为 1.000，中位仍在 81,24,12 附近）；只有整套 clay 配方"
            "（灰底+metallic0+rough0.5+去法线）才把它变成中性灰（中位 90,92,95，fracDark 0.447）。"
            "→ 暗带是着色结果，不是单一贴图通道错误。"),
    ev_item("probe", PROBE + "o05-material-id.json",
            "材质 ID 通道：暗带像素中 58.7% 由 slot1（头/发）几何绘制、41.2% 由 slot0（身）绘制，"
            "与『541 个桥接面重投影』覆盖的面集不是同一批——这解释了 texel 空间修好了、"
            "图上的带子却没动。"),
    ev_item("superseded_capture",
            A + "assembled/anime/_superseded_before_O05fix/anime_neck_closeup_tex.png",
            "v2（已废弃件）同机位图，仅作前后对照，不得当作现行验收图。"),
]
o05["why_not_in_D01_D09"] = (
    "D 表 9 条来自 R5.md 与契约 §4.0；本项是 R7-04 工装自己看到的，不在原表内。")
o05["needs"] = (
    "沿『暗带像素由哪些面绘制』这条线继续：541 面重投影没有覆盖真正的可见面。"
    "建议 R8 在 base colour 之外同时核对 ORM/法线对领口折边的着色，"
    "并用本轮 o05-isolate.py 的四变体做回归门槛（切断单通道不得消除暗带 → 说明配方仍不完整）。")
o05["owner"] = "R8（贴图/UV + 材质复核）"

# ---------------------------------------------------------------- O-06 (NEW)
doc["observationsOutsideDefectList"].append({
    "id": "O-06",
    "severity": "medium",
    "status": "open",
    "statusNote": "本轮新登记（v3 首次出现）：必须新登记，不得并入 O-01/O-05。",
    "line": "anime",
    "title": "领口褶边与向日葵胸针上出现撕裂状碎片几何",
    "where": ("anime_neck_closeup_clay.png / anime_neck_closeup_tex.png 的下部"
              "（胸针与褶边交界，图内 y≈880–1024、x≈400–620）；"
              "review-crops/O-06_brooch_before_after_4x.png"),
    "what": (
        "v3 图上，胸针花瓣上缘与褶边之间多出一批**薄片状、锐角三角形**的碎片："
        "clay 版呈浅灰平板压在花瓣上、边缘是硬直多边形边，tex 版则表现为"
        "盖在橙色花瓣上的苍白平片。v2 同区域没有这么多碎片。"),
    "measurement": {
        "region": "review-image px x400..620, y880..1024",
        "strongEdgePixels_gt20": {"v2": 102, "v3": 177},
        "meanAbsDiff_texVsV2": {"clay": 1.97, "tex": 4.51},
        "maxAbsDiff": {"clay": 90, "tex": 155},
        "note": ("clay 版差异说明是**几何**问题（材质被中性灰覆盖后差异仍在）；"
                 "强边像素 102→177，即碎片边明显增多。"),
    },
    "evidence": [
        ev_item("review_crop", CROPS + "O-06_brooch_before_after_4x.png",
                "clay 同框 4× 前后对照：v3 花瓣上缘多出薄片碎片。"),
        ev_item("review_crop", CROPS + "O-06_brooch_tears_clay_4x.png",
                "v3 clay 4×：碎片为平板状、硬直多边形边，非贴图。"),
        ev_item("review_crop", CROPS + "O-06_brooch_tears_tex_4x.png",
                "v3 tex 4×：同一批碎片在贴图下呈苍白平片。"),
        ev_item("capture", ANIME_NECK_CLAY,
                "来源机位（clay 版，几何证据）。", "neck_closeup", "clay"),
    ],
    "why": (
        "与二次元件本轮的两处改动时间吻合（body 发壳分离后发根环内推 0.5 mm、"
        "领口带面重投影），但本轮**没有**做改动前后只差一个变量的隔离实验，"
        "因此只登记现象与量测，**不指认是哪一处改动造成**。"),
    "needs": ("R8 定位：确认这些都属同一批薄片（可用 R7-01 的 partSeparation 面集对照），"
              "再决定是移动/回缩这些面还是重新封盖。"),
    "owner": "R8（几何/接合返工）",
})

# ---------------------------------------------------------------- known residuals
doc["knownResiduals"] = [
    {
        "id": "K-01",
        "title": "发根环 0.5 mm 内推造成的层接触（静止自交 1,292 → 3,702）",
        "value": {"before": 1292, "after": 3702},
        "source": "tests/acceptance/runs/v9-r7-01-anime/fix/report_v1_backup.json + verify 日志",
        "measuredBy": "R7-01 返工（不是本轮量测）",
        "meaning": (
            "发根环顶点内推 0.5 mm 后，静止姿态下 250k 三角带内的自交对数由 1,292 升到 3,702，"
            "以发根与衣领/肩部的**层接触**为主，不是裂缝（截面无角度间隙、开放边为 0）。"),
        "roundStatus": "登记为已知残留，不在本轮重新量测；不影响 D01 的接合判定。",
    },
    {
        "id": "K-02",
        "title": "492 条衣料组件内同层自交未解决",
        "value": {"sameComponentPairs": 492, "componentIndex": 31},
        "source": "tests/acceptance/runs/v9-r7-01-anime/fix/selfx.json（sameComponentBreakdown）",
        "measuredBy": "R7-01 返工（不是本轮量测）",
        "meaning": ("同一组件内部（非组件之间）的自交 1,136 对里，component 31 占 492 对；"
                    "属衣料自身同层自交，未在本轮修复。"),
        "roundStatus": "登记为已知残留；表现在 clay 版可能可见细小穿插，本轮不据此另立观察项。",
    },
]

# ---------------------------------------------------------------- summary
obs = doc["observationsOutsideDefectList"]
doc["summary"]["observationsFound"] = len(obs)
doc["summary"]["observationsFixed"] = sum(1 for o in obs if o["status"] == "fixed")
doc["summary"]["observationsOpen"] = sum(1 for o in obs if o["status"] == "open")
doc["summary"]["observationsStatus"] = {
    "fixed": [o["id"] for o in obs if o["status"] == "fixed"],
    "open": [o["id"] for o in obs if o["status"] == "open"],
    "accepted": [o["id"] for o in obs if o["status"] == "accepted"],
}
doc["summary"]["honestyNotes"] = [
    "O-05 判**未修复**：依据是本轮重出的 v3 正式复核图（暗带仍在，实测占比 0.3982→0.3798），"
    "不是引用 R7-01 报告里 texel 空间 29.08%→0.00% 的结论。两者不矛盾——"
    "报告量的是 541 个面的 texel，而图上暗带由另一批面绘制（见 probe/o05-material-id.json）。",
    "O-05 的机制解释被本轮量测**推翻**：v2 记录写『褶边带上缘面片采到深红色 texel』，"
    "但无光照基色通道显示暗带像素的 base colour 是亮的（中位 198,63,28；比正式图亮 2.38×，"
    "probe/o05-unlit.json），"
    "逐通道切断 Metallic/Roughness/Normal 也都不能消除暗带（probe/o05-isolate.json）。"
    "因此把机制改写为『着色结果，且未定位到单一输入』，不沿用旧解释。",
    "无光照探针的暗度判据用 Rec.709 luma 而非 min-channel：发色橙 (198,63,28) 的 min-channel "
    "只有 28，用 min-channel 会把亮橙色误判成『暗』，从而把着色问题误判成贴图问题。"
    "初版探针就是这样误判的，已改正并重跑。",
    "二次元连通域仍是 1，但 v3 的部件结构变了（body 发壳拆成 17 个自连通域 / 881,943 面），"
    "两条都写进 D01 残留，避免『连通域 1』被读成『一个壳、没有独立部件』。",
    "颈后接合环仍不在本工装覆盖范围（neck_closeup 仅 az=90），O-04 只作低倍率旁证，"
    "须引用 R7-01 的 after_neck_back_tex.png；未被任何结论引用为『整圈干净』。",
    "D03/D05 判 not_verifiable 是因为缺 R5 对照裁片，不是因为看不到就默认修好。",
    "D07/D09 本轮未做任何量测，因此不出『已改善』结论。",
    "O-06 只登记现象与量测（强边 102→177、clay 版差异仍在），**不指认**是哪一处返工改动造成，"
    "因为本轮没做只差一个变量的隔离实验。",
    "K-01/K-02 两条残留的数值来自 R7-01 返工报告，本轮**没有**重新量测，"
    "只作登记以免消失；不得当成本轮实测。",
    "写实线 14 张本轮未重渲，sha256 与 v2 完全一致（realistic_neck_closeup_clay 仍为 9958a3d4…），"
    "因此写实相关的 D02/D04/D08 判定与 O-02/O-03 结论原样保留。",
]

TABLE.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("wrote", TABLE)
print("items", len(doc["items"]), "obs", len(obs), "residuals", len(doc["knownResiduals"]))
print("obs status:", doc["summary"]["observationsStatus"])
