# 修改器与 Geometry Nodes

```json
{"id":"modifiers-geometry-nodes","version":"1.0.0","requiredOps":[{"opId":"script.exec","minOpVersion":1}]}
```

## 输入

已完成主形的网格对象、对象 ID/名称、原有修改器栈（用 `blender_scene_query.kind=modifier` 或 `nodes` 读取）、场景空间范围以及总实例数与求值三角面预算。

## 非破坏性修改器栈规范

修改器尽量保留在非破坏栈中方便后续返修，仅在导出目标格式需要烘焙几何时在导出阶段应用。推荐顺序为 **Mirror → Subdivision → Bevel → WeightedNormal**（根据资产类型灵活裁剪）：

| 修改器 | 工艺定位与常见坑 |
| --- | --- |
| `MIRROR` | 放在栈最前先保证左右完整对称；开启 `use_clip` 防中缝扯裂，焊接阈值配合模型毫米尺度，不盲目放大 |
| `SUBSURF` | 视口预览 `levels=1`、终检 `2` 起步；高阶细分会让面数翻 `4^n` 倍，**禁止随意开到 4 级以上**，配合支撑边控制轮廓软硬 |
| `BEVEL` | 用于产生真实金属/木器/塑料的反光棱边；硬表面常用 `limit_method='ANGLE'`（约 30°–45°）或边权重，段数 `2–3`，宽度 `0.001–0.015m`；有机角色一般不加全模 Bevel |
| `WEIGHTED_NORMAL` | 放在 Bevel 之后并勾选 `keep_sharp`，能消除大平面上的渐变阴影畸变，让硬表面干净犀利 |

## Geometry Nodes（`kit.gn`）程序化批量分布

做地面散石、植被、栏杆阵列、路灯柱列或机械重复件时，不要写死 `for` 循环复制几百个独立网格对象，优先使用 [dsh_blender_kit] 提供的 `kit.gn` 安全接口或标准节点组（所有接口名使用 Blender 英文 `identifier`，禁止猜测翻译显示名）：

| API | 参数说明 | 实用技巧与预算保护 |
| --- | --- | --- |
| `kit.gn.scatter_on_surface(base, instance_col, density, seed, align_normal)` | `base` 为承载表面；`instance_col` 为源集合（**不能包含 `base` 本身**，且源集合不要额外直接 link 到可见场景中心防止多出一个孤立原型）；`density` 为单位面积密度 | 散落石块、草丛、桌面碎物时给实例做 2–3 个微调变体放入同一集合，并在节点或实例变体中拉开随机朝向与缩放差异，避免像复制粘贴排排站 |
| `kit.gn.grid_array(obj, counts, spacings)` | `counts=(nx, ny, nz)` 正整数三元组；`spacings=(dx, dy, dz)` 中心间距（m） | 适合立柱、格栅、货架、模块化墙板；间距算清楚对象自身宽度（别只记网格原点间距导致穿模或留大缝） |
| `kit.gn.curve_array(curve_obj, instance_obj, count)` | 沿 `CURVE` 对象均匀布置 `count` 个 `instance_obj` | 适合围栏、路灯、项链、铁轨或沿弧线排布的装饰件；注意曲线方向与源件前向匹配 |

> **实例上限防爆**：`kit.gn` 默认强制实例乘积上限（`20,000`），提交前自行估算 `估算实例数 × 单件求值面数`。需要把 GN 实例转实体的场景，只在导出或终检物理碰撞副本中 Realize，日常保留轻量化实例。

### 如需自定义 GN 节点链时的标准骨架

```python
import bpy
ng = bpy.data.node_groups.new("GN_SurfaceScatter", "GeometryNodeTree")
ng.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
ng.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
nodes, links = ng.nodes, ng.links
inp, out = nodes.new("NodeGroupInput"), nodes.new("NodeGroupOutput")
points = nodes.new("GeometryNodeDistributePointsOnFaces")
info = nodes.new("GeometryNodeObjectInfo")
instances = nodes.new("GeometryNodeInstanceOnPoints")
info.inputs["Object"].default_value = source
info.inputs["As Instance"].default_value = True
points.inputs["Density"].default_value = density
points.inputs["Seed"].default_value = seed
links.new(inp.outputs["Geometry"], points.inputs["Mesh"])
links.new(points.outputs["Points"], instances.inputs["Points"])
links.new(info.outputs["Geometry"], instances.inputs["Instance"])
links.new(instances.outputs["Instances"], out.inputs["Geometry"])
```

- 建好 GN 后用 `blender_scene_query.kind=nodes` 读回确认 `geometryNodes` 参数列表非空、没有空指针集合；用 `evaluated=true` 检查总三角面数是否在预算内。

## 输出与下一阶段门槛

输出修改器栈前后变化、节点参数摘要、实际实例数量与求值三角面数、`checks` 与 `blockers`（未读回实例数量或求值面数的计为 `unknown`）。

| 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- |
| 修改器与节点连线健康度 | 个错误 | 节点类型与 socket 合法性，错误为 0 | `modifier`/`nodes` 查询与截图 |
| 实例数量与分布自然度 | instances / 评审 | 不超预算、无意外重叠穿插 | `depsgraph` 实例读回与四视图 |
| 求值总三角面与几何边界 | triangles / m | 不超 `maxTriangles` 与目标 `bboxWorld` | `evaluated=true` 查询 |

超过三角面或实例上限先降低 `density` / 源件分段数，不得擅自扩大用户预算；确认栈和分布自然后再进入材质阶段。
