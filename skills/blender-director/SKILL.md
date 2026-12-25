---
name: blender-director
description: Blender 3D 资产制作与已有模型修改总控：在未指定低模或草图时默认按高精度可交付作品制作，按道具、场景、人物或改模 Workflow 调配建模、材质、布光、绑定、动画与物理 System，通过 script.exec、dsh_blender_kit、四视图和视觉自审迭代交付工程与导出资产。
---

# Blender Director

用于 `environmentId=three-d`、`providerId=blender` 的同屏 3D 制作与修改。加载前按 [catalog.json](catalog.json) 路由：先读对应 Workflow，再按当前阶段按需读取 `systems/`；成片 Lookdev、人物衣壳及陶瓷/石材材质可继续按需读 [Lookdev 与服装配方](references/lookdev-and-garment.md)；需要局部笔刷修形或手绘贴图补色时读 [原生笔刷编辑](references/native-editing.md)（`sculpt.stroke` / `paint.image_stroke`）。不一次展开全部手册。

## 作品质量基准（默认追求高成品质量）

除非用户在 Brief 中明确要求低多边形（Low-poly）、块面白模（Blockout）或草稿，否则**默认按高质量可交付作品制作**：

1. **造型完整、有结构逻辑**：区分主形（Primary）→ 次级结构（Secondary：倒角、接缝、厚度、转轴、边框）→ 细节（Tertiary：螺钉、卡扣、纹理层次）。功能部件必须真实支撑、咬合或嵌套连通——**严禁零件悬空、禁止把粗糙原语方块直接当最终角色或道具交付**。
2. **光滑与拓扑可读**：所有曲面默认开启平滑着色并配足够分段与倒角/支撑环线，消除肉眼可见的平直棱面、法线翻转和破面穿插。
3. **材质与灯光耐看**：同一资产按材质职责分层（金属/漆面/木纹/布料/皮肤/玻璃），优先结合真实微凹凸与粗糙度变化或精细贴图，**禁止用低分辨率双色棋盘格测试图冒充成品材质**；布光确保主暗对比清晰，**禁止正面贴脸强面积光在模型表面打出刺眼白洞**。
4. **镜头构图得当**：所有截图与作品渲染应让主体占画面约 **55%–75%**，**禁止镜头拉远成屏幕中心一个小黑点**；每次重要阶段完成后必须亲自看四视图与材质渲染图，发现“不像/穿模/僵硬/像塑料积木”立刻返修。
5. **按阶段调用专用 kit**：定稿机位用 `kit.lookdev.frame_camera(targets, fill_ratio=0.65)`（可在 `0.3–0.9` 按画面需要调整）；布光用 `kit.lookdev.setup_lighting(targets, mood=lighting_mood)`，再用 `kit.lookdev.clean_world_bg(color=world_color, strength=world_strength)` 收整世界背景。人物主体从 `kit.character.build_organic_base(height=character_height, proportions=proportions)` 起步，独立服装用 `kit.character.create_garment_shell(body, clearance=garment_clearance, thickness=garment_thickness)`；陶瓷/石材优先用 `kit.material.pbr_ceramic(base_color=ceramic_color)` / `kit.material.pbr_stone(base_color=stone_color)` 建程序化细节。

## 任务路由表

| 任务类型 | Workflow | 优先加载的系统 |
| --- | --- | --- |
| 独立道具、灯具、家具、机械、器械 | [prop](workflows/prop.md) | [建模拓扑](systems/modeling-topology.md)、[UV 材质](systems/uv-material-texture.md)、[灯光渲染](systems/lighting-camera-render.md) |
| 室内外空间、建筑、模块化场景布景 | [environment](workflows/environment.md) | 建模拓扑、[修改器与 GN](systems/modifiers-geometry-nodes.md)、灯光渲染、[物理](systems/physics.md) |
| 人物、生物、服装、角色与动画 | [character](workflows/character.md) | 建模拓扑、UV 材质、[骨骼蒙皮动画](systems/rig-skin-animation.md)、物理 |
| 打开 `.blend` 或导入外部模型改模 | [model-editing](workflows/model-editing.md) | 按需加载对应系统，收尾必经 [优化导出 QA](systems/optimization-export-qa.md) |

发现工作区 `asset_manifest.json` 时，先按 [model-editing 的外部资产接续流程](workflows/model-editing.md) 检测四类条目并实际复核 `qa_preview`；未过外部门禁不导入 Blender。该流程覆盖 `mesh_asset`、`human_rig_motion`、`scene_spatial_ref` 与 `image_ref_layers` 的接续算子、尺度校准和服装碰撞验收。

## 两条标准作业路径

调用工具前先用 `blender_tools` 按需激活 `project`、`scene`、`view`、`reference`、`verify`、`jobs` 组，并用 `blender_capabilities` 读取真实可用能力与各工具 `costProfile`。

### 新建资产路径

1. **拆解 Brief 与参考图**：明确尺寸单位、风格目标、交付格式与面数预算。有参考图时用 `blender_reference_analyze`（支持 `whitebox_v2` 与尺标 `anchors`）提取轮廓、对称轴、色调线索与物理尺度；无物理标尺时先锁定干净的相对比例再按现实人机尺度建模。
2. **搭建比例与主形**：通过 `blender_project.action=new` 新建空白场景，`blender_view.action=set` 切到 `modeling`、`SOLID`。在 `script.exec` 中 `import dsh_blender_kit as kit` 按 `kit` 比例与主模块快速定型——回转体用 `kit.geo.lathe_profile(points, segments)`、曲面过渡用 `kit.geo.loft_sections(sections)`、管线电线用 `kit.geo.sweep_tube(points, radius, bevel)`，再用 `kit.qa.place_on` 对齐真实落位。人物不要停留在方块比例模型：优先用 `kit.character.build_organic_base(height=character_height, proportions=proportions)` 生成连续有机本体。
3. **验证剪影与连通性**：用 `blender_capture.source=inspection_sheet` 看 `front / right / top / iso_3_4` 四视图；有参考图时在同一预设正交视角用 `blender_verify` 跑 `reference_diff` 校验剪影匹配度，确保主要轮廓、长宽比和部件连接关系过关后再加细节。
4. **细化拓扑、材质与布光**：补齐倒角卡线、厚壁与 UV 展开；人物先用 `kit.character.create_garment_shell(body, clearance=garment_clearance, thickness=garment_thickness)` 起独立衣壳，再按角色 Workflow 建骨、修权重与动作。陶瓷器物或石质建筑分别优先用 `kit.material.pbr_ceramic(base_color=ceramic_color)` / `kit.material.pbr_stone(base_color=stone_color)`。切 `shading` / `MATERIAL`，进入成片阶段后依次调用 `kit.lookdev.frame_camera(targets, fill_ratio=0.65)` 以主体占屏 55%–75% 为目标取景、`kit.lookdev.setup_lighting(targets, mood='studio')` 建 Key/Fill/Rim 主辅轮廓光、`kit.lookdev.clean_world_bg(color=world_color, strength=world_strength)` 设干净背景；需要 HDRI 时通过 `blender_project.action=loadAsset` 登记后接入，避免后续背景操作覆盖已有 HDRI。
5. **自检与交付**：同时看渲染效果与 `blender_verify` 校验（dimensions、grounded、contact/clearance、no_overlap、topology、assembly、material；绑定资产另加 rig/animation）。确认视觉与结构无明显瑕疵后，用 `blender_project.action=saveAs` 保存 `.blend`，再 `export` 并重开/回导抽检。

### 已有模型修改路径

1. **安全加载**：`.blend` 用 `blender_project.action=open`，`.glb/.gltf/.fbx/.obj` 用 `blender_project.action=import`（只传工作区相对路径，不执行工程内嵌脚本）。
2. **全量盘点**：用 `blender_scene_query.kind=full`（`includeUnmanaged=true`）读取全部对象身份、`bboxWorld`、网格、修改器、材质与骨架关联；若要改共享网格或共享材质中的单个对象，先复制独立数据块再改，避免误伤其他零件。
3. **打点并聚焦**：调 `blender_control.action=checkpoint` 记录修改前基线，`blender_view.action=focus` 框选目标对象，先拍一张四视图对照基线。
4. **定点改模**：在 `blender_scene_apply` 的 `script.exec` 中显式传 `allowUnmanaged=true` 与 `targetObjects`，只修改目标及必需依赖，保持原对象层级与命名稳定。人体修形可参考 `kit.character.build_organic_base` 的轮廓，但保留原骨架/UV，不擅自替换本体；获准重做衣物时用 `kit.character.create_garment_shell`，陶瓷/石材表面分别用 `kit.material.pbr_ceramic` / `kit.material.pbr_stone`。局部平滑/补缝用 `sculpt.stroke`、手绘贴图补色用 `paint.image_stroke`（见 [原生笔刷编辑](references/native-editing.md)；轨迹用归一化视口坐标，回读 `changedVertices` / `changedPixels` 确认生效）。仅在授权更新成片展示时，按 `kit.lookdev.frame_camera` → `kit.lookdev.setup_lighting` → `kit.lookdev.clean_world_bg` 更新相机、灯光和背景，并保留原机位用于前后对照。
5. **前后对比与交付**：用同视角四视图和 `blender_verify` 验证目标改到位且未改部分保持不变；已绑定工程用 `blender_project.action=save` 保存（需保留原文件或首次落盘用 `saveAs`），再按需 `export` 并回导检查。

## 执行接口、沙箱与同屏控权

- **轻治理免繁琐审批**：日常建模与改模**免手动 grantId/leaseId 直调**——只要工作区已绑定且未暂停，写入由协调器自动串行排队并先打 Undo/Checkpoint（保留最近 10 步）。仅当**显式传入旧参数**（`grantId`、`leaseId`、`expectSceneRevision`、`planId`）时仍严格校验，需要预演可用 `mode=plan`。
- **成本感知选路（`costProfile`）**：小改后用 `ids`/`kind`/`fields` 定向查询，不要每步拉 `full`；多角度形体自检首选一次 `inspection_sheet`（`live` 仅用于局部微调，Cycles `render` 只在表面/灯光阶段和终检使用）；同阶段可合并的变更放入同一 `script.exec` 或 `ops` 批（≤32 步）。
- **AST 沙箱与安全红线**：`script.exec` 仅允许导入 `bpy`、`bmesh`、`mathutils`、`math`、`random`、`statistics`、`itertools`、`functools`、`collections` 与 `dsh_blender_kit`（`geo`、`character`、`material`、`uv`、`qa`、`gn`、`anim`、`physics`、`texture`、`lookdev`、`mesh_asset`、`human_rig_motion`、`scene_spatial_ref`、`cloth_collision`）。严禁 `os`/`sys`/`subprocess`/`socket`/`open`/`exec`/`eval`/双下划线反射，严禁在脚本中直接写盘或调 `images.load`——外部贴图/HDRI 一律经 `blender_project` 的 `loadAsset` 登记。
- **三角面预算与异步**：注意求值后的真实网格（Subsurf/GN 实例实现会大幅增加面数），合理分配 `limits.maxTriangles` 与 `timeoutMs`（同步默认 30000 ms）；耗时渲染与导出交由 `blender_job` 异步跟踪，不要重复派发。
- **同屏观察与 `paused` 控制权**：Agent 切工作区、着色或视角直接同步在人类调试面板中且不抢桌面焦点。切到 `rendering`/`compositing` 等无 `VIEW_3D` 工作区时会返回 `viewAvailable:false`，此时不调用 `focus`/`preset`，待需要四视图时切回 `modeling`/`shading`。人类正在操作遇 `BUSY` 稍等重试；收到 `CONTROL_PAUSED`（`paused` 状态）时立刻停写、只可只读查询或 `blender_capture.source=live`，等待人类恢复，绝不自动 `resume`。

## 工具速查

| 字段 | 允许值 |
| --- | --- |
| `blender_control.action` | `status`、`pause`、`resume`、`checkpoint`、`rollback`（兼容 `acquire`/`renew`/`release`） |
| `blender_project.action` | `list`、`status`、`new`、`open`、`save`、`saveAs`、`reload`、`close`、`import`、`export`、`loadAsset` |
| `blender_view.action` | `get`、`set`、`focus`、`preset`、`restore` |
| `blender_capture.source` | `live`、`inspection_sheet`、`render`（兼容 `agentView`/`humanView`） |
| `blender_capture.options.restoreWorkspaceOnCapture` | `true`：临时切 `modeling` 采集后恢复工作区 |
| `blender_capture` 无主 `VIEW_3D` | 默认 `CAPABILITY_UNAVAILABLE`；禁止伪造四视图 |
| `blender_scene_query.kind` | `scene`、`object`、`mesh`、`material`、`modifier`、`uv`、`rig`、`full`、`nodes`、`animation`、`physics` |

`inspection_sheet` 需要真实 `VIEW_3D` 才能采集多视图；无该视图时默认返回 `CAPABILITY_UNAVAILABLE`，不要将同一张图伪装成四视图。若确需自动采集，可显式传 `restoreWorkspaceOnCapture=true`，由工具临时切至 `modeling` 完成采集后恢复工作区。

## 轻量 Brief 与阶段交付格式

保持 Brief 与阶段汇报简洁聚焦：**Brief** 记录 `{briefId, assetType, goal, budgets, deliverables, acceptance, assumptions, stages, projectRef?, specRef?}`（各 stage 含 `stageId`、`needs`、`systemIds`、`checks`；`specRef` 仅在需要强公差或团队审校时启用，日常不依赖 `blender_spec_apply`/`blender_spec_revision`）。**阶段汇报** 输出 `{version, briefId, stageId, boundObjectIds, changes, checks, dependencies, blockers, projectRef?, specRef?}`，明确改了什么、视觉与断言发现了什么问题、还有哪些阻断或未验证项（未测即记 `unknown`，绝不把未通过项包装成 PASS）。
