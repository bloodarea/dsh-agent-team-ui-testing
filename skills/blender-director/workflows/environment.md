# 场景 Workflow

```json
{"id":"environment","version":"1.0.0","requiredOps":[]}
```

## 输入与输出

输入为 `assetType=environment` 的 Brief：空间用途与故事气氛（室内、建筑外立面、庭院/街角、模块化关卡）、人机通行尺度与模块网格、参考图与构图要求、面数与实例预算、以及交付格式。输出按 [Director](../SKILL.md) 交付工程、场景资产清单、渲染作品图或导出包、`checks` 与 `blockers`（缺依据项记 `unknown`）。

## 好场景的三件事：建筑尺度、构图层次与故事聚集

不要在平板上孤零零放几根纯色柱子和一堆散球凑数。哪怕小场景也按下面三层组织：
1. **建筑人机尺度真实**：天花板高度 `2.4–3.5m`、门 `2.1 × 0.9m`、窗台高 `0.9m`、餐桌/柜台高 `0.72–0.90m`、座面 `0.45m`、走廊净宽 `≥ 1.5m`。结构件按 `0.5m / 1m / 2m` 模块模数对齐拼缝。
2. **构图引导与层次**：建立清晰 **视觉中心（Focal Point，如主柜台/主建筑门头）+ 引导线（路面/地毯/立柱排/光影带）+ 留白呼吸区**；同时拉开前景/中景/背景纵深，确保角色或镜头主要位置有足够空间通行。
3. **成组陈设（Story Clusters，而非全屋撒胡椒面）**：围绕一个使用场景放置 `3–7` 件互相有联系的小道具组（例如桌上的咖啡杯+花瓶+小餐盘、工作台旁的落地灯+双椅），每一组有主有次、地面与桌面物都通过 `kit.qa.place_on` 精准落稳。

## 制作流程

1. **灰盒空间与机位先行**：切 `modeling` / `SOLID`，先搭地面、墙体、门窗洞口与大件体块；用下方 Lookdev 配方对场景焦点与关键建筑取景，确认空间纵深、动线和构图占位（主体占画面约 55%–75%）；如有正视/平面参考图先过 `whitebox_v2` 与 `reference_diff`。
2. **模块化资产与 GN 分布**：建筑重复构件用共享网格或 `kit.gn.grid_array` / `kit.gn.curve_array` 排列；自然碎石、草丛、地面落叶用 `kit.gn.scatter_on_surface`（源集合包含 2–3 个变体并加入随机旋转缩放，避免看起来完全一样），柱/线缆使用 `kit.geo.lathe_profile(points, segments)` 与 `kit.geo.sweep_tube(points, radius, bevel)`，严格估算实例数 × 单件面数防超预算。
3. **有界物理摆位（仅当需要自然散落或织物垂挂时）**：按 [物理](../systems/physics.md) 将地面/梁柱设 `PASSIVE`，可动摆件设 `ACTIVE`，布料横幅/桌布建好密度与 `PIN_Cloth` 后用 `kit.physics.step_simulation_bounded` 推进到稳定帧，确保垂褶自然、无穿透或悬空木板感。
4. **统一质感与环境打光**：在 `uv-editing` 检查方向性木纹/墙砖 UV 密度，区分粗糙墙灰、温润木桌面、拉丝金属与玻璃质感；石质建筑可用 `kit.material.pbr_stone(name=stone_name, base_color=stone_color, roughness=stone_roughness)`，陶瓷摆件可用 `kit.material.pbr_ceramic(name=ceramic_name, base_color=ceramic_color, roughness=ceramic_roughness)`，再按 [Lookdev 与服装配方](../references/lookdev-and-garment.md) 的三步取景/布光/背景流程执行；需要真实环境反射时用 `blender_project.action=loadAsset` 接入 HDRI。若切到 `rendering` / `compositing` 得到 `viewAvailable:false`，正常走 `source=render` 出图，需要四视图时先切回 `modeling` / `shading`。
5. **终检与交付**：`blender_verify` 检查全局 `dimensions`、`grounded`、`contact/clearance`、`no_overlap`、`assembly`、`topology` 与 `material`（或物理多帧状态），用 `kit.qa.world_bbox(obj)`、`kit.qa.check_external_images` 与 `kit.qa.check_connectivity` 复核，然后按 [优化导出 QA](../systems/optimization-export-qa.md) 保存并回导检查。

## Lookdev：取景 → 布光 → 背景

灰盒定出场景主焦点后，把镜头需要完整呈现的主体与建筑关键件放入 `lookdev_targets`。`fill_ratio=0.65` 是 55%–75% 占屏目标的可执行起点（可在 `0.3–0.9` 合理微调），三步必须按顺序走：

```python
import dsh_blender_kit as kit

# focal_building 为主体对象；其余两项为需入镜的扁平对象列表。
lookdev_targets = [focal_building] + foreground_props + framing_elements
world_color = brief.get('world_color', (0.14, 0.14, 0.16))
world_strength = brief.get('world_strength', 0.6)
camera = kit.lookdev.frame_camera(lookdev_targets, fill_ratio=0.65)
light_rig = kit.lookdev.setup_lighting(lookdev_targets, mood='warm')
world = kit.lookdev.clean_world_bg(color=world_color, strength=world_strength)
```

`setup_lighting` 会按包围盒尺度建立 Key/Fill/Rim，随后 `clean_world_bg` 定下背景色与强度；若主体仍偏小或裁切，调整 `fill_ratio` 后重看相机画面，不要以“55%–75%”口号代替画面检查。

## 成本控制提示

参考 `costProfile`：改局部小物件只查 `ids`/`fields`（如 `nodes`/`physics`），切忌每步拉 `full`；大场面布景优先在 `SOLID`/`MATERIAL` 下跑一次 `inspection_sheet` 检查全局不穿帮，定光定影后再用 Cycles 跑作品渲染并经 `blender_job` 对账。

## 阶段门槛

| 阶段 | 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- | --- |
| 空间尺度与动线 | `bboxWorld`、通行净宽与拼缝 | m | Brief 模数与净空公差 | 尺寸/间隙断言、灰盒相机图 |
| 模块、GN 与物理 | 实例数、求值面数、稳定接触 | 个 / triangles / m | 预算上限、物理无穿透不僵硬 | `nodes`/`physics` 查询、起止帧对照图 |
| 质感、照明与交付 | 构图占屏、缺失贴图、回导差 | % / 个 / hash | 主体 55%–75%、外链缺失 0 | `render`、四视图与保存/回导摘要 |

若建筑拼缝错位、物体悬浮半空或镜头缩在屏幕中心太小，立刻定点返修，不带缺陷进入导出。
