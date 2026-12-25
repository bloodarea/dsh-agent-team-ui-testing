# 工具参数声明与网关兼容性

不同 AI 模型网关对工具参数 JSON Schema 的根节点写法有严格限制，例如 OpenAI 兼容网关可能要求根节点为 `type: "object"`。插件把多动作工具投影为对象根节点，说明字段适用动作及必填条件；执行期仍使用原始 Schema 严格检查，不会因投影而放宽参数。

开发者新增字段或排查 HTTP 400 时，见 [工具参数 Schema 与网关兼容性](developer/tool-parameter-schemas.md)。

## Blender 参数参考

权威来源是 [manifest](../schemas/blender/manifest.v1.json)、[工具与 op 注册表](../tools/blender/schema.js) 和 [工具 Schema 目录](../schemas/blender/tools/v1/common.schema.json)。当前注册 **13 个工具、17 个受控 op**。多动作工具的 `action` 与单动作工具的动作值同样必填；采集模式由 `source` 选择，场景执行的计划模式由 `mode` 选择。

直接调用可省略 `grantId`、`leaseId`、`planId`；显式传入的兼容字段仍严格验证。场景执行、视图写入、采集和规格执行要求 `targetId`、`generation`；不要把免租约理解为免目标身份。可选 `expectSceneRevision`、`expectViewRevision`、`expectControlRevision` 提供乐观并发约束；`idemKey` 用于幂等。状态与业务动作的 `timeoutMs` 限额以各自 Schema 为准。

### 13 个工具的 action 与关键字段

| 工具 | action | 必填业务字段与可选参数 |
| --- | --- | --- |
| `blender_tools` | `status`、`activate` | `activate` 必填 `groups`，成员为 `project\|scene\|view\|reference\|verify\|jobs` |
| `blender_capabilities` | `status` | 可选 `opId`（使用下表注册名称）、`timeoutMs` |
| `blender_control` | `status`、`pause`、`resume`、`checkpoint`、`rollback`、`acquire`、`renew`、`release` | 暂停/恢复可传 `reason`；检查点可传 `label`，回滚可传 `checkpointId`；三个租约动作必填 `resource=project\|view\|scene`，`acquire`/`renew` 可传 `ttlMs`（1,000–3,600,000） |
| `blender_project` | `list`、`status`、`new`、`open`、`save`、`saveAs`、`reload`、`close`、`import`、`export`、`loadAsset` | `loadAsset` 必填 `assetKind=image\|hdri`、`path`，可选 `colorspace/name`，返回注册数据块与源摘要；[边界与错误](three-d/assets.md)；`open`/`saveAs` 必填 `path`；导入/导出必填 `path`、`format=glb\|gltf\|fbx\|obj`；`new` 可传 `keepDefaultObjects`；保存支持 `expectedFileHash`、`overwrite`、`overwriteGrantId`；丢弃动作按需提供 `discardGrantId`；资产选项 `selectedOnly`、`applyModifiers`、`embedTextures`、`axis=Y-up\|Z-up` |
| `blender_scene_query` | `query` | 必填 `kind=scene\|hierarchy\|object\|mesh\|material\|modifier\|uv\|rig\|nodes\|animation\|physics\|full`；可选 `sampleFrames`（仅 animation，1–32 个整数）、`ids`（名称或稳定 ID 数组）、`fields`、`limit`（1–1,000）、`cursor`、`meshSource=original\|evaluated`、`includeUnmanaged`、`evaluated`、`live` 或顶层目标身份；返回可含世界坐标 `bboxWorld` |
| `blender_scene_apply` | `apply` | 必填 `targetId`、`generation`、`ops`；可选 `mode=plan\|apply`、修订/幂等/授权/租约/计划字段；每项必填 `opId`、`args`，可选 `stepId`、`opVersion=1` |
| `blender_view` | `get`、`set`、`focus`、`preset`、`restore` | `get` 可传 `live` 或目标身份；其余动作必填目标身份；`set` 必填 `changes`；`focus` 必填 `targets`，可传 `padding`；`preset` 必填 `preset`，可传 `target`；`restore` 使用 `view` 或 `checkpointId` |
| `blender_capture` | `capture` | 必填目标身份、`source=live\|inspection_sheet\|render\|agentView\|humanView\|checkpoint`；可选 `editorId`、`checkpointId`、`cameraId`、`size`、`budget`、`restoreWorkspaceOnCapture`；检查表参数 `views`、`shading`、`annotate`、`layout=2x2\|1xN`；`restoreWorkspaceOnCapture=true` 且当前工作区无 `VIEW_3D` 时临时切到 `modeling`，采集后恢复原工作区；未启用该选项时返回 `CAPABILITY_UNAVAILABLE`；重复帧拒绝合成；渲染参数 `engine=CYCLES\|EEVEE`、`samples`（1–65,536）、`resolution`；`sequence` 字段为结构声明，不构成独立 source |
| `blender_verify` | `verify` | 必填 `source=live\|checkpoint\|artifact`、`assertions`（1–64）；按来源传目标身份、`checkpointId` 或 `artifactId`+`sha256`；每条含 `id`、`kind`、`subject`、`expected`，可选 `tolerance={value,unit}` |
| `blender_reference_analyze` | `analyze` | 必填 `references`（1–8）；每项 `sourceId` 加 `artifactId`/`sha256` 或 `gallery={runtimeGeneration,itemId}`；可选 `profile=basic\|spatial\|multiview\|whitebox_v2`、`regions`、`anchors`、`budget`、`pipelineVersion` |
| `blender_spec_revision` | `create`、`get`、`commit` | `create` 使用 `scene`、`sceneJson` 或 `artifactId`；`get` 必填 `sceneId`，可选 `revision`；`commit` 使用 `patch` 或 `patchJson` |
| `blender_spec_apply` | `apply` | 必填目标身份，使用 `scene` 或 `artifactId`；可选 `mode=plan\|apply`、`planId`、`approvalGrantId`、兼容授权与并发字段 |
| `blender_job` | `status`、`result`、`cancel` | 均必填 `jobId`；取消可带显式 `grantId`，取消请求后仍需读取终态 |

`changes`/`view` 可声明 `workspace`、`shading`、`overlays`、`projection`、`location`、`rotation`、`distance`、`lens`、`cameraId`；其中 `lens`/`cameraId` 的执行支持需检查当前能力与实际读回。`overlays` 包含 `showWireframes`、`showFaceOrientation`、`showOverlays`、`showAxis`、`showStats`。工作区枚举为 `layout`、`modeling`、`sculpting`、`uv-editing`、`texture-paint`、`shading`、`animation`、`rendering`、`compositing`；着色为 `WIREFRAME|SOLID|MATERIAL|RENDERED`；视角预设为 `front|back|left|right|top|bottom|iso_3_4`。

`rotation` 是 `wxyz` 单位四元数；所有数值必须有限。`size` 和 `resolution` 使用 `{width,height}`。Schema 中存在字段不代表任意组合均可执行：还须满足动作专属必填条件、目标状态与内核能力。查询、执行与采集的边界见 [Blender 工具与 Skill](three-d/blender-agent.md)。

### 能力、控制与视图输出

`blender_capabilities` 的 `data.costProfile[toolName][action]` 含 `callOverhead/latencyClass/contextTokenWeight/computeResource/mutationRisk/recoveryCost`；`data.costProfileVariants[toolName][action]` 为有序 `when` 变体，首个匹配生效，未匹配回落默认。普通条件与入参相等，`filters='none'|'ids-or-fields'` 根据 `ids/fields` 是否非空匹配。见 [成本选路](three-d/blender-agent.md#成本画像与选路)。

`blender_control` 返回 `controlState=idle|interacting|paused`、`leaseState=available|acquired`。兼容 `status` 在 `status/pause/resume` 等于 `controlState`，在 `checkpoint/rollback` 分别为 `checkpointed/rolled_back`。

`blender_view` 在无 `VIEW_3D` 的 `rendering/compositing` 工作区返回 `viewAvailable:false`、`viewWarning`、`warning`，不包含 `rotation/location/distance/projection/shading/overlays`。其余含 `VIEW_3D` 工作区返回有限数值数组；不得用 null 元素填充缺失视图。

### 17 个受控 op 的 args

下表每行描述一个注册 op，args 为闭合对象，未知字段会被拒绝。除 `script.exec` 外均使用 `sceneId`；`target` 是 `{stableId}`、`{name}`、`{stableIds:[...]}` 三选一，字符串型对象选择器使用名称或稳定 ID。具体必填字段和嵌套枚举以链接的 Schema 为准。

| opId | args 一行摘要 |
| --- | --- |
| [`collection.ensure`](../schemas/blender/operations/v1/collection.ensure.schema.json) | `sceneId`：确保该场景的托管集合存在 |
| [`object.ensure`](../schemas/blender/operations/v1/object.ensure.schema.json) | `sceneId,stableId,label,kind`：创建/确认 `kind=empty` 的托管对象 |
| [`object.parent`](../schemas/blender/operations/v1/object.parent.schema.json) | `sceneId,childId,parentId`：建立父子关系，`parentId=null` 解除父级 |
| [`object.transform`](../schemas/blender/operations/v1/object.transform.schema.json) | `sceneId,stableId,translation,rotation,scale`：更新局部变换，旋转为 `wxyz` |
| [`mesh.primitive`](../schemas/blender/operations/v1/mesh.primitive.schema.json) | `sceneId,stableId,shape`：按 `shape.kind` 构造 `cylinder\|frustum\|box\|sphere\|icosphere\|cone\|torus\|plane\|grid`，各形状使用专属尺寸与细分字段 |
| [`object.remove`](../schemas/blender/operations/v1/object.remove.schema.json) | `sceneId,stableId,expectedManagedHash,cascadeIds`：按托管内容摘要删除，级联 ID 数组需显式声明（不级联时为空数组） |
| [`material.ensure`](../schemas/blender/operations/v1/material.ensure.schema.json) | `sceneId,stableId,label`，可选 `roughness,metallic,opacity,baseColorLinear`：确保材质与线性 RGB/PBR 参数 |
| [`material.assign`](../schemas/blender/operations/v1/material.assign.schema.json) | `sceneId,targetStableId,materialId,slot`：把已注册材质绑定到对象材质槽 |
| [`script.exec`](../schemas/blender/operations/v1/script.exec.schema.json) | 必填 `code`（≤65,536 字符），可选 `params,allowUnmanaged=false,targetObjects,rollbackOnError=true,limits={maxTriangles,timeoutMs}`：受限脚本、变更集与预算检查 |
| [`modifier.ensure`](../schemas/blender/operations/v1/modifier.ensure.schema.json) | `sceneId,target,modifier={type,params,name?,showViewport?,showRender?}`，可选 `index`；类型为 `SUBSURF\|BEVEL\|MIRROR\|SOLIDIFY\|ARRAY\|BOOLEAN\|SHRINKWRAP\|WEIGHTED_NORMAL`，`params` 按类型闭合校验 |
| [`modifier.apply`](../schemas/blender/operations/v1/modifier.apply.schema.json) | `sceneId,target,modifierName`：应用目标对象上的具名修改器 |
| [`uv.unwrap`](../schemas/blender/operations/v1/uv.unwrap.schema.json) | `sceneId,target,method=SMART_PROJECT\|CUBE_PROJECT\|ANGLE_BASED`，可选 `angleLimit`（度，0–89）、`islandMargin`（0–1）、`packIslands` |
| [`material.preset`](../schemas/blender/operations/v1/material.preset.schema.json) | `sceneId,stableId,preset`，可选 `params,assignTo`；预设为 `pbr_metal\|pbr_wood\|pbr_fabric\|pbr_glass\|pbr_skin\|pbr_painted\|pbr_emissive\|from_image_texture`，贴图用已注册 `imageName` |
| [`light.ensure`](../schemas/blender/operations/v1/light.ensure.schema.json) | `sceneId,stableId,lightType=AREA\|POINT\|SUN\|SPOT\|HDRI`，可选 `location,rotation,energy,color,size,sizeY,spotSize,spotBlend,hdriName,strength`；HDRI 使用已注册图像 |
| [`camera.ensure`](../schemas/blender/operations/v1/camera.ensure.schema.json) | `sceneId,stableId`，可选 `location,rotation,lens,sensorWidth,clipStart,clipEnd,makeActive`：确保摄影机并可设为活动相机 |
| [`sculpt.stroke`](../schemas/blender/operations/v1/sculpt.stroke.schema.json) | `sceneId,target,stroke=[[u,v],...]`（当前 `VIEW_3D` 窗口区域归一化坐标，0–1，≤4096 点），可选 `brush`（默认 `SMOOTH`）、`size`（像素，≤1000）、`strength`（0–1）、`maskVertexGroup`（组内可改、组外写入 `.sculpt_mask=1` 保护） |
| [`paint.image_stroke`](../schemas/blender/operations/v1/paint.image_stroke.schema.json) | `sceneId,target,image,stroke=[[u,v],...]`（同上，每点一笔 dab），可选 `color`（线性 RGB）、`size`、`strength` |

工具输入的 `ops` 最多 100 项，内核单批最多 32 项；按能力限额拆批。脚本默认预算为 2,000,000 个求值后三角面与 30,000 ms，详见 [AST 沙箱与预算](three-d/blender-runtime.md#scriptexec-与-ast-沙箱)。

### verify 断言

每条断言的 `subject` 是对象名称或稳定 ID（`reference_diff` 使用采集产物 ID），`expected` 的结构由对应 kind 的执行器校验；容差单位包括 `m|cm|mm|rad|deg|px|ratio`。`exists`、`transform`、`dimensions`/`dimension`、`grounded`、`contact`、`clearance`、`no_overlap`、`topology`、`rig` 用于真实几何与绑定检查。

`material` 支持材质槽数量、空槽、Principled 连通、贴图 `imageExists`、标量容差和 `minSmoothRatio`；`animation` 支持时间轴、非空 Action、`minKeyframes` 及 `sampleFrames` 下的 `minDisplacement/minRotationRadians`；`assembly` 用 `reference` 和 `expected={support:true}` 或 `{contains:true}`；`reference_diff` 用冻结参考与采集产物、`expected.minIoU` 加宽高比容差，返回 `silhouetteIoU/aspectRatioDelta/centroidShift/paletteDistance/diffArtifactId`。调用示例与证据边界见 [专业断言](three-d/blender-agent.md#验证与证据) 和 [参考比对](three-d/reference-analysis.md#参考图与采集产物比对)。

证据不足一律 `unknown` 加 `limitation`；`support:null`、`insufficient-bounds-evidence`、采样裁剪/截断都不能算通过。逐条检查 `pass|fail|unknown` 与聚合结果，不能用声明枚举代替执行证据。
