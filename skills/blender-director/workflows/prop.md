# 道具 Workflow

```json
{"id":"prop","version":"1.0.0","requiredOps":[]}
```

## 输入与输出

输入为 `assetType=prop` 的 Brief：道具品类（家具/灯具/工具/器械/生活品）、参考图与尺度锚点、结构连接要求、材质方向、预算与交付格式。默认按高水准英雄道具（Hero Prop）制作，除非 Brief 要求低模占位。输出按 [Director](../SKILL.md) 交付可编辑 `.blend` 源工程、目标导出文件、阶段 `checks` 与 `blockers`（无法确认项标 `unknown`）。

## 高质量道具构造原则（避免“几根几何体硬拼”）

以常见道具（如台灯、机械仪、杯壶、桌椅）为例，真正耐看的道具靠三件事：
1. **真实解剖与机械逻辑**：灯具有底座配重台阶、转轴关节卡箍、内部穿线/灯杆接口、壁厚均匀且内外区分材质的灯罩、以及**确切被灯罩包住并接在灯杆末端的灯座和灯泡**；家具要有榫卯/连接角铁、座面微倒角、背板厚度。
2. **分段与高光边缘**：圆柱、灯罩等回转件用 32–64 段 + 平滑着色，金属/漆面棱边加 `1–5mm` 倒角吃高光；**绝不交差一个平顶粗糙多边形圆台配两个浮空圆柱**。
3. **材质分明且带微细节**：区分主壳烤漆、结构五金、半透玻璃、发光灯芯等材质；若使用外部贴图，须配合合理的 UV 密度，**禁用低清大格棋盘当最终材质**。

## 制作流程

1. **参考分析与定尺（有参考图时）**：用 `blender_reference_analyze` 调 `whitebox_v2`；若提供同平面物理标尺 `anchors`（归一化 `p1`/`p2` 与 `lengthMeters`），解算 `metersPerPixel` 锁定主宽度与主高度（单图无法确定背面与纵深时按合理结构假设建厚）。
2. **主体白模与零件连通**：在 `modeling` / `SOLID` 下通过 `script.exec` 建模：回转件优先 `kit.geo.lathe_profile(points, segments)`（直接把口沿壁厚画进剖面），弯曲管线用 `kit.geo.sweep_tube(points, radius, bevel)`，曲面外形用 `kit.geo.loft_sections(sections)`。用 `kit.qa.place_on(obj, target_or_z, offset)` 落位底座与上层部件，用 `kit.qa.world_bbox(obj)` 核对真实尺度，并确保部件间物理相连。
3. **剪影对齐门禁**：对准同视角预设机位拍截图，跑 `blender_verify` 的 `kind: "reference_diff"`（`mode: "silhouette"`）对照参考图 ROI，确认 `silhouetteIoU` 与长宽比通过门禁再投入细节；先调准大轮廓，不用装饰掩盖比例失真。
4. **细节倒角与材质**：使用 `kit.geo.hard_surface_bevel_cut` / `boolean_clean` / `mirror_and_weld` 做结构缝与倒角；在 `uv-editing` 下用 `kit.uv.smart_uv_project`（或语义接缝）展开并经 `kit.uv.uv_stats` 查零面积岛；通过 `loadAsset` 引入图像配合 `kit.material.pbr_pbr_maps`，或依器物表面选 `kit.material.pbr_ceramic(name=ceramic_name, base_color=ceramic_color, roughness=ceramic_roughness)`、`kit.material.pbr_stone(name=stone_name, base_color=stone_color, roughness=stone_roughness)` 及金属/木纹/玻璃配方；需兼容导出时调用 `kit.texture.bake_procedural_pbr`。
5. **布光、四视图挑刺与交付**：按 [灯光渲染](../systems/lighting-camera-render.md) 设光；成片必须按下方「三步 Lookdev」自动取景、布光、定背景，使主体占画幅 **55%–75%**。拍 `inspection_sheet` 和受控 `render` 视觉过关后，运行 `blender_verify`（`dimensions` / `grounded` / `contact` / `no_overlap` / `topology` / `material` / `assembly`），最后按 [优化导出 QA](../systems/optimization-export-qa.md) 保存并多格式回导校验。

## 三步 Lookdev：取景 → 布光 → 背景

将所有需要纳入画面的主体与关键部件组成 `lookdev_targets`，按顺序实际调用；`fill_ratio=0.65` 让主物占屏进入 55%–75% 目标范围，可在需要时按 API 的 `0.3–0.9` 范围调整。`setup_lighting` 会按主体尺度配置柔和 Key/Fill/Rim 与环境强度；最后指定 World 色彩和亮度：

```python
import dsh_blender_kit as kit

# hero_body/base 为已有对象；attached_parts 为其余部件的扁平对象列表。
lookdev_targets = [hero_body, base] + attached_parts
world_color = brief.get('world_color', (0.14, 0.14, 0.16))
world_strength = brief.get('world_strength', 0.6)
camera = kit.lookdev.frame_camera(lookdev_targets, fill_ratio=0.65)
light_rig = kit.lookdev.setup_lighting(lookdev_targets, mood='studio')
world = kit.lookdev.clean_world_bg(color=world_color, strength=world_strength)
```

## 成本控制提示

先读取 `blender_capabilities` 中的 `costProfile`：结构调整阶段只查询 `ids`/`kind`/`fields` 并优先一次 `inspection_sheet` 检查四面；局部精细调整用 `live`；Cycles `render` 只留给材质高光定稿与最终验收。

## 阶段门槛

| 阶段 | 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- | --- |
| 比例与剪影 | `dimensions`、`silhouetteIoU` | m / 比值 | Brief 尺寸与 `anchors` 公差、IoU 门槛 | `bboxWorld`、`reference_diff`、`inspection_sheet` |
| 细节与连接 | `assembly`、非流形边、平滑度 | 布尔 / 个 / 0–1 | 零悬空、封闭件非流形边为 0、曲面平滑 | `topology` / `assembly` 断言与线框图 |
| 材质与导出 | 纹理缺失数、回导尺寸与槽位差 | 个 / m / sha256 | 贴图缺失为 0，导出再导入保持完整 | `uv_stats`、`material` 断言与回导对照 |

剪影不达标退回白模改大形，零件悬空先改坐标嵌套，反光刺眼调灯光与粗糙度；缺数据或未测项诚实标注 `unknown` 与 `blockers`。
