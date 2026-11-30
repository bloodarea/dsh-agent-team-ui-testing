# 建模、雕刻与拓扑

```json
{"id":"modeling-topology","version":"1.0.0","requiredOps":[{"opId":"script.exec","minOpVersion":1}]}
```

## 输入

任务 Brief 的参考图、真实尺寸/比例、部件连接方式、风格精度与三角面预算；改模任务另带 `blender_scene_query.kind=full` 读回的对象清单、父子关系与 `bboxWorld`。

## 好模型怎么长出来（造型工艺规范）

1. **三层形体顺序（Primary → Secondary → Tertiary）**：
   - 先立主形与剪影（在 `modeling` / `SOLID` 下用 `script.exec` 调 `dsh_blender_kit` 快速起型），确认整体长宽高比例与世界 `bboxWorld` 对头后再切细节；
   - 再做二级结构：**功能壁厚、分件拼缝、法兰/箍环、底座阶梯、机械合页、衣领袖口**；不要把所有部位做成光秃秃一根柱或一块扁砖；
   - 最后补三级细节：边缘小倒角（产生高光带）、凹槽、螺栓、按键等小件（重复小件尽量实例化或共享网格）。
2. **真连通与实壁厚（反悬空、反纸片）**：
   - 功能相连的零件必须有明确的插入重叠或表面接触（例如灯杆必须插进底座和灯罩接口、灯泡与灯座必须被灯罩妥善包裹并与灯杆末端连通、桌腿底面与桌面底面相接、门把手贴合门板）；
   - 有开口的器皿/灯罩/衣袖必须建出合理壁厚或用 `SOLIDIFY`，不得留单层无厚度纸片冒充实心结构。
3. **光滑与棱面控制**：
   - 所有曲线旋转体、圆筒、球体、有机网格在建好后默认设置平滑着色（`face.use_smooth = True`），配合足够的圆周段数（英雄件回转一般 32–64 段，背景件 16–24 段），杜绝渲染时出现粗粝的多边形横竖棱面；
   - 硬表面同时保留受控锐边/倒角支撑线（参见 [修改器与 GN](modifiers-geometry-nodes.md)），不能全模无脑模糊成肥皂块。

## `dsh_blender_kit` 造型配方

| 造型场景 | 首选 API | 工艺要点与易错坑 |
| --- | --- | --- |
| 规则盒/柱/球/环 | `kit.geo.make_box`、`kit.geo.make_cylinder`、`kit.geo.make_sphere`、`kit.geo.make_torus` | 创建后立刻调整位置或尺寸，有曲面高光的圆筒/圆环记得加端面倒角与平滑着色 |
| 灯罩、花瓶、酒杯、柱脚 | `kit.geo.lathe_profile(points, segments)` | `points` 按从底到顶的 `(radius, z)` 剖面绘制，**把内外壁厚度和口沿倒角一并画进剖面**，避免只有一个薄壳或粗平顶圆台 |
| 躯干、四肢、流线外壳 | `kit.geo.loft_sections(sections)` | 用多道不等宽、有起伏的椭圆/自定义截面表达肌肉、关节或流线收腰；各截面顶点数与绕序须一致，避免拧成麻花 |
| 电线、管路、发束、扶手 | `kit.geo.sweep_tube(points, radius, bevel)` | 路径拐弯处多放控制点让弧线顺滑，两端务必插进接口/墙面内部几毫米，防止末端悬空 |
| 硬表面倒角/开槽 | `kit.geo.hard_surface_bevel_cut` | 倒角宽度按特征尺度走（主体倒角 5–15mm，面板缝 1–3mm），绝不大于最薄壁厚造成自交 |
| 开孔、卡槽、拼接融并 | `kit.geo.boolean_clean` | 切割体必须比目标稍微突出（避免共面闪烁），执行后配合 `check_manifold` 检查是否出现狭长废面 |
| 对称物件与中缝合并 | `kit.geo.mirror_and_weld` | 镜面边界点贴近中轴，焊接容差控制在微米/毫米级，避免把本该分开的小细节焊死 |

```python
import dsh_blender_kit as kit
kit.geo.lathe_profile(points, segments)
kit.geo.loft_sections(sections)
kit.geo.sweep_tube(points, radius, bevel)
```

## 拓扑与法线检查

- **硬表面**：大平面尽量用少而整洁的多边形，转折边缘靠 `Bevel` 或 1–2 圈支撑边收光，不用暴力的 4 级细分硬掩盖坏拓扑。
- **有机体与可变形结构**：眼睛、嘴部周围保持闭合环形布线；肩、肘、髋、膝在弯曲处留足至少 3 圈环线；极点尽量挪出正面高光和强拉伸区。
- **法线与封闭性**：脚本完成实体造型后统一执行 `kit.qa.recalc_normals_outside` 修复反面，封闭体用 `kit.qa.check_manifold` 检查非流形边；贴地或堆叠用 `kit.qa.place_on` 与 `kit.qa.world_bbox(obj)` 按真实包围盒计算，**不要自己手算 `location.z` 瞎猜贴地**。
- **视觉复核**：打开 `overlays.showWireframes` 与 `overlays.showFaceOrientation` 拍四视图（`inspection_sheet`），直观确认没有大面积蓝色背面翻成红色、没有孤立碎面与悬空部件后再进材质阶段。

## 输出与下一阶段门槛

输出修改的对象清单、`checkpoint`、原始与 `evaluated` 面数统计、`changes`、`checks` 与 `blockers`（若某些特征缺数据或能力无法确认则记 `unknown`）。

| 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- |
| 主尺寸与装配位置 | m | Brief 硬尺寸与公差 | `bboxWorld`、dimensions / assembly 断言 |
| 剪影、倒角高光与连贯性 | 比值/评审 | 同视角参考或 Brief 标准 | `inspection_sheet` 与 `reference_diff` |
| 拓扑与平滑质量 | triangles / 异常边 | Brief 预算；封闭件非流形边为 0 | `scene_query`、`topology` 与光滑度读数 |

比例或连接关系不对必须回到白模立刻修正，禁止带着悬空部件进入精细贴图或渲染阶段。
