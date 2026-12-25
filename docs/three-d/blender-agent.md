# 3D（Blender）工具与 Skill

`three-d` 环境的 Blender 运行环境提供 **13 个 `blender_*` 工具、17 个受控 op**，并随插件发布 `blender-director` Skill。Agent 与调试面板共用同一 DSH 工作区的 Blender 实例；场景、工作区、着色和视角的改动都能在面板中看见。跨环境入口见 [Tools 与 Skills 概览](../tools.md)。

## 启用与发现

`environments.three-d.enabled` 与 `environments.three-d.providers.blender.enabled` 必须同时开启，且当前会话选择 `three-d` 环境。关闭任一开关后不披露 Blender 工具或 Skill，执行期也会重新检查准入。配置开关立即生效；修改插件注册代码需要重载插件。阅读本文不需要重启或重载。

先调用 `blender_tools` 的 `status` 查看披露状态，再以 `activate` 和 `groups` 激活所需能力组；下一步请求才包含组内工具。`blender_capabilities` 的 `status` 返回声明、逐 op 支持度、运行态就绪、限额和不可用原因。声明支持不代表目标已连接，也不代表某次执行成功。

## 成本画像与选路

`blender_capabilities` 的 `data.costProfile[toolName][action]` 给出默认成本，`data.costProfileVariants[toolName][action]` 给出按顺序排列的变体。每个变体含 `when` 与完整 `costProfile`：普通 `when` 字段必须与入参相等；`filters: 'none'` 表示 `ids` 和 `fields` 都未提供非空过滤，`filters: 'ids-or-fields'` 表示至少一个非空。所有条件同时满足才匹配，首个匹配生效，否则回落默认画像。这些声明是选路提示，不是实测耗时。

| 成本字段 | 值与含义 |
| --- | --- |
| `callOverhead` | `single` / `batched` / `polling`，调用形态 |
| `latencyClass` | `instant` / `interactive` / `heavy` / `async`，延迟档位 |
| `contextTokenWeight` | `low` / `medium` / `high`，上下文负载 |
| `computeResource` | `cpu-light` / `cpu-heavy` / `gpu-viewport` / `gpu-cycles`，计算资源 |
| `mutationRisk` | `none` / `reversible-scene` / `view-only` / `workspace-disk`，变更风险 |
| `recoveryCost` | `none` / `view-restore` / `auto-undo` / `manual-file-overwrite`，恢复代价 |

优先用 `blender_scene_query` 的 `kind`、`ids` 和 `fields` 缩小读回；多视角检查优先 `inspection_sheet`，避免高频 `render`。Cycles 用于表面、灯光阶段及终检。小改后按目标查询，批量编辑按内核预算合并，随后检查实际结果。

## 工具能力与参数

下表的 action 与 [manifest](../../schemas/blender/manifest.v1.json) 一致；完整参数速查见 [工具参数参考](../tool-parameter-schemas.md#blender-参数参考)。

| 工具 | action | 关键参数与行为边界 |
| --- | --- | --- |
| `blender_tools` | `status`、`activate` | `activate` 必填 `groups`；只改变后续请求的工具披露，不启动 Blender |
| `blender_capabilities` | `status` | 可传 `opId` 查询单个受控 op；冷态诊断不启动 GUI |
| `blender_control` | `status`、`pause`、`resume`、`checkpoint`、`rollback`、`acquire`、`renew`、`release` | 暂停/恢复写入；`label` 标记检查点，`checkpointId` 选择回滚点；旧租约动作要求 `resource=scene\|view\|project`，续租可传 `ttlMs` |
| `blender_project` | `list`、`status`、`new`、`open`、`save`、`saveAs`、`reload`、`close`、`import`、`export`、`loadAsset` | `open`/`saveAs` 必填 `path`；导入导出必填 `path`、`format`；[图片/HDRI 载入](assets.md) 用 `assetKind`、`path`；路径受工作区约束，保存和丢弃脏场景有独立守卫 |
| `blender_scene_query` | `query` | 必填 `kind`：`scene`、`hierarchy`、`object`、`mesh`、`material`、`modifier`、`uv`、`rig`、`nodes`、`animation`、`physics`、`full`；`ids` 按名称或稳定 ID 选对象，`fields` 投影，`limit`/`cursor` 分页；动画可传 `sampleFrames`；可选择原始或求值后网格、包含非托管对象 |
| `blender_scene_apply` | `apply` | 必填 `targetId`、`generation`、`ops`；每项必填 `opId`、`args`，可选 `stepId`、`opVersion=1`；支持直接执行，或显式 `mode=plan` 后 `mode=apply`；包含受限 `script.exec` |
| `blender_view` | `get`、`set`、`focus`、`preset`、`restore` | `set` 用 `changes` 设置 `workspace`、`shading`、`overlays`、`location`、`rotation`、`distance`、`projection`；`focus` 用 `targets`，`preset` 用 `preset` 和可选 `target`；`restore` 用 `view` 或检查点恢复视图 |
| `blender_capture` | `capture` | 必填目标身份与 `source=live\|inspection_sheet\|render\|agentView\|humanView\|checkpoint`；`live`/`humanView` 取同屏画面，检查表用 `views`/`layout`/`shading`，渲染用 `engine`/`samples`/`resolution`；产物发布到 ArtifactStore，并按 [采集图回显](#采集图回显) 附带一份图片 |
| `blender_verify` | `verify` | 必填 `source=live\|checkpoint\|artifact`、`assertions`；产物源需 `artifactId` 与摘要，检查点源需 `checkpointId`；每条断言给出 `pass\|fail\|unknown`，证据不足不算通过 |
| `blender_reference_analyze` | `analyze` | 必填 `references`，每个参考用 `sourceId` 加不可变产物及摘要，或图库身份；支持 `profile`、`regions`、`anchors`、`budget`，按可用 provider 返回能力与质量边界 |
| `blender_spec_revision` | `create`、`get`、`commit` | `create` 接收 `scene`、`sceneJson` 或 `artifactId`；`get` 必填 `sceneId`，可选 `revision`；`commit` 接收 `patch` 或 `patchJson`，严格验证规格与补丁 |
| `blender_spec_apply` | `apply` | 必填目标身份，输入 `scene` 或 `artifactId`；验证后编译为受控 op；支持直接 apply 和显式 plan/apply，显式计划不能绕过修订校验 |
| `blender_job` | `status`、`result`、`cancel` | 必填 `jobId`；查询状态、读取终态结果或请求取消；取消请求不代表已提交的场景效果被撤销 |

### 采集图回显

`blender_capture` 与 Web 的截图工具一样，把采集到的 PNG 作为 `image` 内容块随工具结果交付：模型能直接看到画面，会话里的工具卡片显示缩略图（点击可放大：滚轮缩放、左键按住拖动、双击复位、`Esc` 或点背景关闭），完整 JSON 证据收在同级折叠里。原始证据仍以 ArtifactStore 的不可变产物为准，图片只是给模型和界面看的一份副本——附件服务不可用时静默降级为纯文本，`artifactId`、`sha256` 与尺寸照常返回。

异步渲染（`async:true`，或渲染超过等待预算转为后台任务）在收据阶段还没有图，此时结果保持纯文本；`blender_job` 用 `result` 取回终态后，成功结果会带同一张图，进度查询、失败与取消不会。其余 Blender 工具不产出图片，结果仍是纯文本。

Schema 中的 `lens`、`cameraId`、`padding` 等字段是否由当前视图内核处理，应以能力诊断与执行读回为准；不要把参数声明视为执行证据。工作区枚举为 `layout/modeling/sculpting/uv-editing/texture-paint/shading/animation/rendering/compositing`。含 `VIEW_3D` 的工作区（包括 `uv-editing`）返回完整且数值有限的 `rotation/location` 数组与 `distance/projection/shading/overlays`。`rendering/compositing` 没有 `VIEW_3D` 时，返回 `viewAvailable:false`、`viewWarning` 和 `warning`，并省略 `rotation/location/distance/projection/shading/overlays`，保留工作区和修订等元数据。调用方必须先看 `viewAvailable`，不要把缺失字段补成零值或含 null 的数组。

## 披露分组

两个发现工具常驻可见。6 个能力组的成员如下；新增 action 沿用工具所属组，不形成独立工具。详见 [按任务披露](../tool-disclosure.md#blender-能力组)。

| 组 | 工具 |
| --- | --- |
| `project` | `blender_project`、`blender_control`、`blender_job` |
| `scene` | `blender_scene_query`、`blender_scene_apply`、`blender_spec_apply`、`blender_control`、`blender_job` |
| `view` | `blender_view`、`blender_capture`、`blender_control`、`blender_job` |
| `reference` | `blender_reference_analyze`、`blender_spec_revision`、`blender_job` |
| `verify` | `blender_verify`、`blender_capture`、`blender_job` |
| `jobs` | `blender_job` |

## 免租约直调与显式参数校验

日常调用可以省略 `grantId`、`leaseId`、`planId`，直接使用目标身份与业务参数。直接调用仍受工作区、目标代际、暂停状态、输入 Schema、路径和资源预算约束。`targetId`、`generation` 在场景执行、视图写入和采集等要求目标身份的动作中仍然必填。先读取目标当前状态，不复用重连或换工程前的身份。

需要显式并发控制时仍可使用 `acquire`/`renew`/`release` 及 plan/apply。显式传入的 `grantId`、`leaseId`、`planId` 和预期修订号会严格校验：过期、错误作用域、错误 owner、失效计划或修订冲突均拒绝。省略参数与传入无效参数是不同的调用；无效参数不会被静默忽略。`idemKey` 同参重放复用结果，异参冲突返回 `IDEMPOTENCY_CONFLICT`。

`controlState` 为 `idle|interacting|paused`，`leaseState` 为 `available|acquired`，分别描述控制流与租约占用。兼容字段 `status` 在 `status/pause/resume` 时等于 `controlState`；`checkpoint` 返回 `checkpointed`，`rollback` 返回 `rolled_back`。`resume` 返回实时的 `idle` 或 `interacting`，应重新读回，不假定为固定运行态。

`pause` 让目标进入 `paused`：保留状态查询、场景读取、视图读取及不改变视图的采集/验证；拒绝场景写入、视图切换、工程变更和回滚等变更动作。`inspection_sheet` 会切换视角，`render` 会改变渲染状态，应按写入边界处理。由 `resume` 恢复执行，恢复后重新读取目标与修订。暂停 Agent 写入不等于锁住人类面板。

## 工程与保存

工程全生命周期由 `blender_project` 提供。`new` 可用 `keepDefaultObjects` 保留默认对象；`open` 读取工作区内 `.blend`；`reload` 重读当前工程；`close` 解除工程并回到空场景。它们会影响同一工作区共享实例中的会话。

`save` 写入当前绑定路径，`saveAs` 写入给定工作区路径；导入导出支持 `glb`、`gltf`、`fbx`、`obj`。格式相关选项包括 `selectedOnly`、`applyModifiers`、`embedTextures` 和 `axis`，以对应格式实际读回为准。已有目标文件需显式覆盖意图；显式 `expectedFileHash` 会与磁盘 SHA-256 比较，冲突返回 `PROJECT_CONFLICT`。脏场景的丢弃不能由普通调用隐式批准，按错误提示使用相应丢弃授权。

保存后检查 `saved`、绑定路径和写后文件摘要；写后验证失败须保留 dirty 或效果未知状态。Blender 负责实际文件保存，Node 的比对与写后验证不提供针对外部文件写入者的原子 CAS。路径解析拒绝越界路径及经符号链接逃出工作区的路径。

## 场景执行与查询

17 个受控 op 是 8 个基础操作、`script.exec` 与 8 个 Macro Op：

- 基础：`collection.ensure`、`object.ensure`、`object.parent`、`object.transform`、`mesh.primitive`、`object.remove`、`material.ensure`、`material.assign`。
- 脚本：`script.exec`，可调用 [dsh_blender_kit](blender-runtime.md#dsh_blender_kit) 14 个子模块；脚本先通过 AST 检查，再按对象范围、超时和求值后三角面预算执行。
- Macro：`modifier.ensure`、`modifier.apply`、`uv.unwrap`、`material.preset`、`light.ensure`、`camera.ensure`、`sculpt.stroke`、`paint.image_stroke`。
- 原生笔刷：`sculpt.stroke`（Sculpt 笔刷，默认 `SMOOTH`，可选 `maskVertexGroup` 保护）与 `paint.image_stroke`（Texture Paint 手绘落点）。两者以当前 `VIEW_3D` 窗口区域的归一化坐标 `stroke: [[u, v], ...]`（0–1，原点左下角）给出轨迹，调用 Blender 自带笔刷算子并回读 `changedVertices` / `changedPixels` 等指标；不模拟鼠标或键盘事件，`FINISHED` 不等于生效。`paint.image_stroke` 的 `color` 为线性 RGB，`image` 必须是已存在的 `bpy.data.images` 名。

外部资产接续先检测工作区 `asset_manifest.json`，实际打开 `qa_preview` 复核外部门禁，再按四类条目选算子；缺预览或未通过时不导入。相关导入资产仍须按实际 Blender 回读与渲染结果验证；本发行版不提供或推荐本地神经模型生成 Skill。

### dsh_blender_kit 调用与边界

14 个公开模块为 `geo`、`character`、`material`、`uv`、`qa`、`gn`、`anim`、`physics`、`texture`、`lookdev`、`mesh_asset`、`human_rig_motion`、`scene_spatial_ref`、`cloth_collision`。外部资产接续模块如下：

| 模块 | 当前接续能力 |
| --- | --- |
| `mesh_asset` | `normalize_external_mesh` 保留多部件归一；`remesh_decimate` 减面/体素重建；`smart_uv_rebuild` 重展；`bake_maps` 高低模烘焙；`project_views_bake` 已登记图片的多视图投影 |
| `human_rig_motion` | `parse_smplh_npz` 解析标准动作；`build_armature_from_motion` 构建 Armature/Action；`align_mesh_to_rig` 静止界限对齐与可选绑定，不推理 betas/gender 人体几何 |
| `scene_spatial_ref` | `apply_intrinsics_to_camera` 归一化内参还原相机；`build_ground_from_depth` 活动相机下反投影拟合地面；`build_anchor_proxy_boxes` 世界锚点代理盒，倍率由调用方显式标定 |
| `cloth_collision` | `build_occluded_vertex_group` 遮挡组；`apply_mask_modifier` 隐去覆盖皮肤；`transfer_weights_corrective_smooth` live 权重传递与修正平滑；`bvh_between_meshes` 双网格世界空间逐帧 BVH/signed distance，不提供自身碰撞检测 |


`script.exec` 中先 `import dsh_blender_kit as kit`，再调用以下函数。函数在 Blender 主线程中返回原生对象/材质；仍受脚本 AST 白名单、目标对象范围、超时与求值后三角面预算约束。

| 模块与调用 | 语义与边界 |
| --- | --- |
| `kit.lookdev.frame_camera(targets, *, azimuth_deg=35.0, elevation_deg=22.0, fill_ratio=0.65, lens=50.0, name='LookdevCamera')` | 按目标并集的世界 AABB 创建或复用摄影机，设置活动相机并把可见 `VIEW_3D` 对齐到相机；`fill_ratio` 限定在 0.3–0.9，仰角在 −90–90 度，目标包围盒必须有正跨度；同名非 CAMERA 对象会拒绝。 |
| `kit.lookdev.setup_lighting(targets, *, mood='studio', key_energy=None, environment_strength=0.6)` | 按目标最大尺寸建立/复用 `V7Lookdev-Key/Fill/Rim` 三盏 AREA 灯，位置、尺寸和默认能量随场景尺度缩放；`mood` 只能是 `studio|warm|dramatic`，显式 `key_energy` 按瓦数使用且不随尺度重算；无关灯光不改，并设置世界背景。 |
| `kit.lookdev.clean_world_bg(color=(0.14,0.14,0.16), strength=0.6)` | 创建/复用 `V7LookdevWorld`，连接 Background → World Output；颜色必须是 3 个有限 `[0,1]` 分量，`strength` 必须非负。 |
| `kit.character.build_organic_base(height=1.75, proportions=None, *, name='CharacterBody', collection=None, eye_offset_ratio=-0.15)` | 生成面向 −Y、Z 向上的闭合平滑解剖网格，脚底固定在 Z=0，比例键与 `humanoid_blockout` 相同；这是雕刻/重拓扑底模，不是动画就绪的四边面拓扑。返回对象带 `kit.anchors`（22 个关节锚点 + `eye.L`/`eye.R`）及 `kit.eye_radius`、`kit.eye_offset`、`kit.eye_offset_ratio`、`kit.eye_normals` 自定义属性；眼锚点为局部空间静止球心（+X 为左），位于体表沿外向单位法线偏移 `eye_offset_ratio × radius` 的位置；`kit.eye_offset` 为有符号米值。参数接受 `[-0.5, 0.5]` 的有限值，默认 `−0.15`（略入体内；默认体高 1.75m、7.5 头身时为 −1.75mm），默认比例下约 1/4 球面外露；需要旧的外凸放置时显式传 `eye_offset_ratio=0.5`。以 `obj.matrix_world @ Vector(obj['kit.anchors']['eye.L'])` 为球心、`obj['kit.eye_radius']` 为半径建球；锚点已含 offset，不能再加一次，也不能额外外推 `0.5 × radius`，不自行扫描头部最低 Y 算位置；自定义眼球半径时参考法线和原 offset 重新推导有符号偏移，并匹配眼睑/皮肤形状。 |
| `kit.character.create_garment_shell(body_obj, *, z_min=None, z_max=None, clearance=0.008, thickness=0.01, name='Garment')` | 从一个处于 Object 模式的网格体提取世界 Z 区间，基于当前求值（含现有姿态）偏移并加 `SOLIDIFY` 厚度，复制顶点组但不复制骨架修改器；`clearance`/`thickness` 必须为正。`SOLIDIFY` 使用 `use_even_offset=False`，限制腋下凹面的厚度位移，代价是锐角处可能略减薄，需检查求值后相交与局部厚度。输出在 SOLIDIFY 前是开放壳（边界边存在），不覆盖指缝，需另做手套；因此对原始网格运行 `verify(topology)` 可能为 `fail`。 |
| `kit.physics.create_cape(body_obj, *, shoulder_width=None, length=None, thickness=0.006, softness=0.65, mass=0.35, columns=17, rows=41, settle_frames=24, max_ms=10_000, clearance=0.004, name='Cape')` | 返回独立的 Blender MESH 对象，顶行由 `PIN_Collar` 钉住，含保留的 CLOTH 与 SOLIDIFY 修改器；身体已有 ARMATURE 时在 CLOTH 前复用同一 Rig。生成时会推进布料模拟，不是无模拟的静态壳；完整参数和几何限制见下文。 |
| `kit.material.pbr_ceramic(name='Ceramic', base_color=(0.46,0.67,0.64), roughness=0.2, *, glaze=0.85, glaze_scale=7.0, micro_detail=0.12)` | 建立带釉色噪声、粗糙度变化、Coat 权重与烧制微法线的程序化 Principled 材质；场景内保留 Coat lobe，但 `.glb` 不能携带 linked Coat lobe。 |
| `kit.material.pbr_stone(name='Stone', base_color=(0.32,0.30,0.26), roughness=0.78, *, weathering=0.55, pore_scale=95.0, bump_strength=0.35)` | 建立矿物云、碎裂颗粒、孔隙和凹陷法线的风化石材；参数按有限颜色、`[0,1]` 标量和正尺度校验。 |
| `kit.texture.bake_procedural_pbr(obj, size=1024, channels=('BASE_COLOR','ROUGHNESS','NORMAL'))` | 对网格烘焙所选三通道（可单选/组合，16–8192），仅创建内存图像并把对应 Principled 输入重接到图像节点，不写磁盘；原有未烘焙 lobe 保留。场景内保真，但 `.glb` 对 `fabric` 的 Sheen Weight 与 `ceramic` 的 linked Coat lobe 有格式表达损失。 |

`build_organic_base` 提供眼锚点、推荐半径及与闭合本体连通的眼睑环，默认负偏移让球心略入体内、眼球部分嵌入眼窝。基座仍缺充分的眉弓、鼻翼、颧骨和口周塑形；若要自然人眼观感，需继续完成面部整体雕塑或换用带面部细节的模型，单独调整球心深度不能补足完整面部结构。

`create_garment_shell` 在静止姿态下按 `clearance` 正确外扩，但**不保证姿态变形后的衣壳跟随**：抬臂、屈肘、大幅前屈时，腋下等凹面折叠区会出现衣壳穿入身体。当前无参数可消除此问题，增大 `clearance` 反而可能恶化。若需动作帧安全，需调用方自行处理，例如加碰撞约束、按目标姿态烘焙修形，或改用布料模拟。验证时对静止姿态和目标动作帧的求值后网格使用 **BVH 求交 + signed distance（有符号距离）**；不要只靠渲染图，不透明表面看不出内部相交。

#### 自由垂坠披风：`physics.create_cape`

`create_garment_shell` 用于贴身衣壳；自由垂坠披风使用 `kit.physics.create_cape`。`body_obj` 必须是 Object 模式的单个网格。`shoulder_width`、`length`、`thickness`、`clearance` 均以世界米为单位：**`shoulder_width` 当前实际是网格半宽**，拟定顶边总宽时传其一半；省略时取肩锚点间距，无有效肩锚点则取身体包围盒宽度的 0.72 倍。`length=None` 时取身体世界高度的 0.46 倍。尺寸、厚度和 `mass` 必须为正且有限，`clearance` 可为零；`mass` 单位为 kg，`softness` 限于 `[0,1]`，控制初始折纹与 Cloth 刚度。`columns`/`rows` 各至少为 3 且乘积不超过 20,000，`settle_frames` 为正整数。

函数从当前帧（至少为 1）开始顺序推进，最多 250 帧；`max_ms` 限于 `(0,10000]`，在帧间检查软超时。返回对象的 `kit.simulation_frames`、`kit.simulation_truncated`、`kit.simulation_reason` 记录实际覆盖，未截断也不等于物理已收敛。身体上的 COLLISION 修改器会尝试补建，但不保证宿主支持。Cloth 静置后仍保留；冻结导出时，调用方需在合适的 Blender 上下文应用修改器，并复验导出几何。

默认厚度为 6mm，SOLIDIFY 固定 `use_even_offset=False`。`PIN_Collar` 使用 `1 / 0.75 / 0.5 / 0.25` 的渐变释放权重（小网格会缩短此序列并保留自由下摆）；其后三行额外未 pin 的行贴合背部，再平滑过渡到自由面。默认 41 行在过渡区集中采样，固定列相位褶皱提供纵向静止引导，拟合间隙包含半个 SOLIDIFY 厚度。

**这些几何与求解器设置不保证视觉效果或零相交。** 当前真实 BVH 相交对数，以及横向卷边、中央暗缝是否消失，尚未在真机验证。顶点 signed distance 全正也不能排除面相交，不应仅通过加大 `clearance`、改锚到颈部或缩窄披风宣称已修复。若需要零相交或更自然的上缘，调用方应自行调整或重建肩部过渡拓扑，配置 pin 权重与身体碰撞后做布料模拟，再对 Rest 和目标动作帧逐一用世界空间求值后网格做 **BVH 求交 + signed distance** 并检查渲染；全部检查通过后再交付。此函数也不保证抬臂等极端姿态无碰撞。

`kit.material.pbr_glass` 的透射材质不会替调用方修改场景设置；在 EEVEE 中还需调用方开启场景级 raytracing。新增 kit 模块在常驻 Blender 实例启动时只导入一次；要使用新函数需启动新实例。

操作参数见 [17 个 op 的 args 速查](../tool-parameter-schemas.md#17-个受控-op-的-args)。工具输入允许最多 100 项，内核单批最多 32 项；调用者应遵循能力返回的批量限额，拆分操作并逐批验证。`object.ensure` 的对象类型为 `empty`，网格通过 `mesh.primitive` 或脚本创建。

查询可读取已有非托管模型；`bboxWorld` 表示世界坐标包围盒，`meshSource=original|evaluated` 区分原网格与应用修改器效果后的几何。尺寸、接地和空间关系应使用世界坐标与求值后几何，不能仅根据局部缩放或截图判断。分页与字段投影不会证明未返回对象不存在。

## 场景查询读回

`nodes` 返回 `geometryNodes` 修改器输入 socket 名称、类型与值摘要，以及材质槽、Principled 参数/输出连通、贴图 `imageDatablockName/imageExists` 与 `materialFingerprint`。摘要不能替代完整节点图；检查 `nodesTruncated` 及各记录的 `truncated`。

`animation` 返回场景 `frameCurrent/frameStart/frameEnd/fps` 和每对象的 `actionName/keyframeCount/boneConstraintsCount`。仅此 kind 可传 `sampleFrames`（1–32 个整数）；读回 `animationSamples` 包含世界位置、`rotationWxyz` 和骨骼采样，并以 `sampleFramesApplied` 记录实际帧、`sampleFramesClamped` 标记是否裁剪到时间轴。采样后恢复当前帧；帧被裁剪或样本不全不能证明请求范围内的运动。

`physics` 返回 `RIGID_BODY/COLLISION/CLOTH` 配置摘要，包括 `mass/collisionShape/frameStart/frameEnd/isBaked`（按适用类型出现）。摘要只证明配置和缓存状态，不证明物理结果正确。

查询每页 `limit` 为 1–1000，按 `nextCursor` 继续直到完成；同时检查顶层 `truncated`、节点/物理/样本局部截断标记。`fields` 只投影所需字段，`ids` 只查询目标对象，未返回对象不能自动算不存在。

## 验证与证据

`blender_verify` 提供 `exists`、`transform`、`dimensions`、`grounded`、`contact`、`clearance`、`no_overlap`、`topology`、`rig` 与下列专业断言。`source=live` 会按断言读取所需对象、节点和动画样本；冻结 JSON 场景查询证据用 `source=artifact` 与 `artifactId/sha256`。

| kind | 期望字段与判定边界 |
| --- | --- |
| `material` | `materialSlotCount`、`emptySlotCount`、`slotIndex`、`principledPresent/principledConnected`、`imageExists/imageTextures`、`roughness/metallic/baseColor` 与 `minSmoothRatio`；检查非空材质槽、Principled 连通、贴图存在与标量容差，读回 `smoothRatio`。已连接的程序化输入默认标量不等于求值表面参数，缺证据时为 `unknown` |
| `animation` | 时间轴、非空 Action、`minKeyframes`；`sampleFrames` 配合 `minDisplacement` 或 `minRotationRadians` 检查世界位移/角变化，可用 `boneName` 选择骨骼；至少两个完整样本，裁剪、截断、缺骨骼等给出 `unknown` |
| `assembly` | `subject` 与 `reference`，`expected={support:true}` 或 `{contains:true}`；`contains` 检查 reference 包络包含 subject。`relations.evidence.method` 为 `world-aabb+evaluated-mesh-bvh-raycast@0.005m`：只有 support 在世界 AABB 候选上继续对求值后网格底面做 5×5 下向射线采样（0.005 m），不检测侧向支撑；`noOverlap/contact/clearance/contains` 仍是世界 AABB 关系，contains 是包络包含。`support:null` 或 `insufficient-bounds-evidence` 为 `unknown`，证据不证明精确接触力学 |
| `reference_diff` | [参考图比对](reference-analysis.md#参考图与采集产物比对)：`minIoU` 加宽高比容差，返回剪影、色差、重心与差异图产物 |

证据不足一律 `unknown` 并给出 `limitation`，不得假通过；若已有明确反例则可返回 `fail`，其余缺口仍保留限制说明。逐条检查报告与聚合 `inconclusive`，不能以脚本成功或声明支持替代断言证据。空间关系基于包围盒的检查不等同于精确曲面相交测试。

视觉检查使用 `live` 同屏截图和 `inspection_sheet` 正面、侧面、顶面、透视四视图；几何验收使用世界包围盒、拓扑与绑定读回。成功报告应同时说明检查源、容差、目标身份和产物摘要。结果聚合为 `inconclusive` 时，补齐证据后再作结论。

所有数值必须有限，旋转使用单位四元数 `wxyz`。错误处理按 `code`、`category`、`retryable` 与 `effectState` 分支：`none` 无效果，`partial` 部分提交，`committed` 已提交，`unknown` 效果未知。效果未知时先读取场景、作业和工程状态，再决定后续操作。

## 内置 Skill 与 model-editing 工作流

[目录](../../skills/blender-director/catalog.json) 登记 **14 条目：1 Director + 9 System + 4 Workflow**。Skill 指导制作与验证，通过工具执行，不能绕过脚本沙箱或工具守卫。

| 分类 | 入口与职责 |
| --- | --- |
| Director | [blender-director](../../skills/blender-director/SKILL.md)：锁定目标、整理 brief、选流程与专业域、分阶段制作和验证 |
| Workflow | [character](../../skills/blender-director/workflows/character.md)、[environment](../../skills/blender-director/workflows/environment.md)、[prop](../../skills/blender-director/workflows/prop.md)、[model-editing](../../skills/blender-director/workflows/model-editing.md)：人物、场景、道具、已有模型修改 |
| System | [modeling-topology](../../skills/blender-director/systems/modeling-topology.md)、[modifiers-geometry-nodes](../../skills/blender-director/systems/modifiers-geometry-nodes.md)、[uv-material-texture](../../skills/blender-director/systems/uv-material-texture.md)、[rig-skin-animation](../../skills/blender-director/systems/rig-skin-animation.md)、[physics](../../skills/blender-director/systems/physics.md)、[lighting-camera-render](../../skills/blender-director/systems/lighting-camera-render.md)、[optimization-export-qa](../../skills/blender-director/systems/optimization-export-qa.md)、[lookdev-and-garment](../../skills/blender-director/references/lookdev-and-garment.md) |

已有模型修改先用深度查询建立对象、材质、修改器和绑定基线，创建检查点，明确目标范围，再执行改动并用四视图和几何断言检查。脚本默认不允许修改非托管对象；确认需要修改外部模型时显式给出 `allowUnmanaged=true` 和 `targetObjects`。

## 可选视觉 Provider

参考分析可使用 MoGe-3（深度/法线/点云）、SHARP（3D 高斯）、HY-WorldMirror（多视图深度/相机/点云）和 SpatialLM（点云布局）。它们是可选能力，未安装、缺权重或运行失败不影响 Blender 核心工具。具体支持度、可用性与质量证据读取 capability；可运行不代表质量已验证。

模型许可各异：MoGe-3 为 MIT；SHARP 限非商业研究；HY-WorldMirror 按其混元许可；SpatialLM 为 CC-BY-NC-4.0。Python 与模型位置可通过 `DSH_BLENDER_PYTHON`、`DSH_BLENDER_MODELS_ROOT`、`DSH_BLENDER_ENGINES_ROOT` 配置；模型任务按 provider 并发预算调度。

## 相关文档

- [调试视图与同屏交互](debug-panel.md)
- [Blender 运行时与脚本边界](blender-runtime.md)
- [环境定义与配置入口](../target-environments.md)
