# 已有模型修改 Workflow

```json
{"id":"model-editing","version":"1.0.0","requiredOps":[]}
```

## 输入与输出

输入为用户授权的工作区 `.blend` 工程或 `.glb/.gltf/.fbx/.obj` 资产路径、需要改动的具体部位和目标、必须原样保留的资产属性，以及交付路径与预算。输出按 [Director](../SKILL.md) 交付修改后工程、导出文件、改前/改后对比、阶段 `checks` 与 `blockers`（缺依据项记 `unknown`）。

## 改模核心原则：精准外科手术，不推倒、不误伤

1. **外部对象同样直接可改**：读回 `managedBy: "external"` 只代表对象来自导入/原生文件，不代表不能改；只需在 `script.exec` 传 `allowUnmanaged=true` 并列明 `targetObjects`。
2. **先查共享使用者（防牵一发而动全身）**：在改几何、修改器或材质之前，先确认目标 Mesh / Material / NodeGroup 是否被多个对象共用。只想改其中一件时，**先 `copy()` 复制出独立数据块再改**；确实要全局替换则保留共享并列出受影响列表。
3. **严格保护已有骨架、UV 与动画**：改带骨模型时不要随意删改原有骨名、`Rest Pose` 或擅自 Apply Scale 破坏蒙皮；改形体后顺带复核受影响的 UV 与贴图，不能直接沿用旧检查结论。

## 标准改模七步法

1. **安全打开或导入**：`.blend` 用 `blender_project.action=open`（关闭脚本自启），外部格式用 `blender_project.action=import`；切新工程前若当前工程未保存先落盘。
2. **读取基线资产树**：用 `blender_scene_query.kind=full`（`includeUnmanaged=true`）拿全场景清单、`bboxWorld`、网格面数、修改器与材质槽；如有带修改器表面同时查 `evaluated=true`。
3. **记录基线快照并聚焦拍照**：调用 `blender_control.action=checkpoint` 存可恢复基线；用 `blender_view.action=get` 记下当前视角，然后 `blender_view.action=focus` 对准目标对象，拍一张改前 `blender_capture.source=inspection_sheet` 留作对照。
4. **精准执行修改脚本**：在 `blender_scene_apply` 提交 `script.exec`，开启 `allowUnmanaged=true`、`targetObjects` 列表与 `rollbackOnError: true`。需要加贴图或 HDRI 先经 `blender_project.action=loadAsset` 注册再用 `datablockName` 装配，不碰磁盘路径；位置调整用 `kit.qa.place_on(obj, target_or_z, offset)` 与 `kit.qa.world_bbox(obj)` 按世界坐标算。
5. **异常恢复（如有翻车）**：脚本报错或超面数自动回滚；若改完看图不满意，调用 `blender_control.action=rollback` 退回已保存 checkpoint 再读回核实基线，不要在烂摊子上叠补丁。
6. **同视角前后对照与断言**：改完按同样视角重拍四视图对比（有参考图时跑 `reference_diff` 校验轮廓），并用 `blender_verify` 核对目标改动指标（尺寸、贴地、接触、防穿模、拓扑、材质、连通性 `assembly`）和未授权对象是否真保持零变动；动过材质/UV 且要导出时用 `kit.texture.bake_procedural_pbr` 烘培兼容贴图并查 `kit.uv.uv_stats` 与 `kit.qa.check_external_images`。
7. **保存与回导交付**：原绑定 `.blend` 用 `blender_project.action=save`；需保留原文件或首次落盘导入资产时用 `saveAs`，再按需求 `export` 并经 [优化导出 QA](../systems/optimization-export-qa.md) 回导验真。

```json
{
  "opId": "script.exec",
  "args": {
    "code": "# 仅针对 targetObjects 中已确认对象的受限 bpy/kit 修改代码",
    "allowUnmanaged": true,
    "targetObjects": ["待修改对象名称或 stableId"],
    "rollbackOnError": true,
    "limits": {"maxTriangles": 200000, "timeoutMs": 30000}
  }
}
```

## 成本与控制权提醒

- 查询后续收敛尽量带 `ids`/`kind`/`fields`（如 `nodes`/`rig`/`animation`），不每步重复拉 `full`；同阶段小修改合并入单次 `script.exec` 或批操作。
- 收到 `CONTROL_PAUSED`（人类在面板暂停接管）时立刻停写，只查询或 `live` 观察，等待人类恢复。

## 对比验收门槛

| 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- |
| 目标改动达标情况 | m / px / 0–1 | Brief 指定的几何/材质/位置公差 | 前后 `bboxWorld`、节点读回、同视角四视图 |
| 未改动对象完好性 | 变更数 / 位置差 | 非目标对象保持零变化或公差内 | 前后枚举对比与 `blender_verify` |
| 结构连通、拓扑与交付 | m / 异常边 / hash | 零悬空、非流形边为 0、文件回导一致 | `assembly`/`topology`、保存导出与回导回执 |

如果目标命名歧义、外部贴图缺授权路径或修改破坏了共享数据，立刻停止写入并列明 `blockers` 与 `unknown`，切忌强行覆盖整个场景。
