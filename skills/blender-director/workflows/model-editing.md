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
4. **精准执行修改脚本**：在 `blender_scene_apply` 提交 `script.exec`，开启 `allowUnmanaged=true`、`targetObjects` 列表与 `rollbackOnError: true`。需要加贴图或 HDRI 先经 `blender_project.action=loadAsset` 注册再用 `datablockName` 装配，不碰磁盘路径；位置调整用 `kit.qa.place_on(obj, target_or_z, offset)` 与 `kit.qa.world_bbox(obj)` 按世界坐标算。局部平滑/补缝改用 `sculpt.stroke`、手绘贴图补色用 `paint.image_stroke`（轨迹用归一化视口坐标，回读 `changedVertices` / `changedPixels`，详见 [原生笔刷编辑](../references/native-editing.md)）。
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

## 消费工作区 asset_manifest.json

外部 AI 中间资产不是可直接交付的成品。开始新建或改模前，先用宿主工作区文件工具检测工作区根及用户指定资产目录中的 `asset_manifest.json`，读取 `assets`，按条目的 `kind` 路由。不存在时走普通改模流程；存在多个时先按用户指定资产匹配，无法消歧则记 `blockers`，不任选一个。所有资产路径相对 manifest 所在目录解析，并确认解析后仍在获准工作区内；拒绝越界、缺文件、格式不符或无来源的条目。

**进 Blender 前强制复核外部门禁预览图 `qa_preview`**：逐张实际打开查看，不以“字段非空”或生产者的 PASS 代替视觉复核。外部网格必须有全量三角面、背面剔除的 `0° / 90° / 180°` 正/侧/背预览，确认侧面非立牌、无参考线棍棒、无严重破面；动作查看骨架关键帧与骨盆轨迹，空间参考查看深度/锚点叠图，图层查看透明边缘与遮挡次序。缺少所需预览、预览打不开或质量不达标时停止导入并回交外部生产者，记录 `unknown` 与 `blockers`，不得绕过门禁。

| 条目 kind | 读取与准备 | Blender 接续 |
| --- | --- | --- |
| `mesh_asset` | `path`、`format`、`parts`、`target_height_m`，从生产者确认源轴与单位 | 受控 import → 归一并保留多部件层级 → 逐件减面/重拓扑 → UV → 高低模烘焙 |
| `human_rig_motion` | `npz_path`、`format`、`fps`、`num_frames`；核对标准键和 52 关节顺序 | 解析 NPZ → 原生 Armature/Action → 对齐并绑定网格 → 关键帧蒙皮与接触验证 |
| `scene_spatial_ref` | `depth_path`、归一化内参、`anchors_path` 与 `scale_factor`；内参可内联或经 `intrinsics_norm_path` 读取 | 设置相机 → 深度反投影拟合地面 → 锚点代理盒；代理不是最终场景几何 |
| `image_ref_layers` | `views` 中的正/侧/背图、`layers` 的 RGBA 图与遮挡关系 | loadAsset 登记图像 → 多视图投影到已有几何 UV；透明分层可作 2.5D 参考，不能当完整 3D |

manifest 检测、JSON/NPY 解码和预览查看在宿主侧完成，**不在 `script.exec` 中导入 json/numpy、调用 open 或 images.load**。网格经 `blender_project.action=import`；PNG/HDRI 经 `loadAsset`，拿回真实 `datablockName` 后用 `bpy.data.images[...]`。NPZ 解析接口只接收调用方已校验的工作区资产路径，不允许据此读取任意文件。下面各段放进 `script.exec`，以 `params` 注入已校验条目、Brief 预算和查询得到的对象名；`params` 是调用方组装的业务参数，不是要求 manifest 新增同名字段。对象/材质共享时先复制独立数据；改已有资产仍传 `allowUnmanaged=true`、`targetObjects` 和合理的求值预算。

### mesh_asset：归一、减面、UV 与高低模烘焙

```python
import bpy
import dsh_blender_kit as kit

mesh_entry = params["mesh_entry"]
mesh_options = params["mesh_options"]
asset_objects = [bpy.data.objects[name] for name in params["imported_object_names"]]
normalized = kit.mesh_asset.normalize_external_mesh(
    asset_objects, target_height_m=mesh_entry.get("target_height_m"),
    up_axis=mesh_options["source_up_axis"], forward_axis=mesh_options["source_forward_axis"],
    recalc_normals=mesh_options["recalc_normals"],
    merge_doubles=mesh_options["merge_distance_m"], drop_loose=mesh_options["drop_loose"])

# 先保留已归一的独立高模副本，再处理低模；对象名来自查询，不能猜测。
high_objs = [bpy.data.objects[name] for name in params["high_object_names"]]
low_obj = bpy.data.objects[params["low_object_name"]]
reduced = kit.mesh_asset.remesh_decimate(
    low_obj, target_faces=mesh_options["target_faces"], voxel_size=mesh_options["voxel_size_m"],
    method=mesh_options["remesh_method"], preserve_uv=mesh_options["preserve_uv"])
uv_result = kit.mesh_asset.smart_uv_rebuild(
    low_obj, angle_limit=mesh_options["uv_angle_deg"],
    island_margin=mesh_options["uv_margin_ratio"], uv_name=mesh_options["uv_name"])
baked = kit.mesh_asset.bake_maps(
    high_objs, low_obj, channels=params["bake_channels"], size=params["texture_size_px"],
    samples=params["bake_samples"], margin_px=params["bake_margin_px"])
```

不要 join PartCrafter 等多部件资产；归一接受 MESH/EMPTY，保留输入父子链接并挂到共同 Empty。源 up/forward 应显式传非平行轴，输出是 Z-up、−Y-forward；默认 Y/−Y 共线时会回退源 −Z 并警告，必须复核方向。目标高度与合并距离单位为米。减面目标是多边形面数，不是求值后三角面预算；VOXEL 会丢失原 UV，即使请求保留也只会重建并报告 `uvPreserved=false`。需要保留旧 UV 的资产应走非体素减面，不盲目重展。

UV 返回 `uvLayer`、`islandCount` 与 `warnings`；高低模烘焙返回 `images`（通道到内存 Image）、`channels`、`size` 与 `warnings`。先复核高低模空间覆盖和法线方向，烘焙不是自动修复对位。按通道查看 RGB 范围、空白区及接缝；恒色贴图的零方差不自动判失败。输出由工程保存/导出工具持久化，不在脚本中写盘，也不在填充像素后再改 colorspace。

### human_rig_motion：标准 NPZ、骨架与动作

标准交接 `.npz` 使用非 pickle 数组：`poses (F,J,3)` 是局部 axis-angle（弧度），`trans (F,3)` 是根节点平移（源米制），`betas` 是体型系数，`fps` 是正的采样帧率，`gender` 是生产者体型元数据。SMPL-H 的 `J=52`，使用官方序列：0–21 为 `pelvis, left_hip, right_hip, spine1, left_knee, right_knee, spine2, left_ankle, right_ankle, spine3, left_foot, right_foot, neck, left_collar, right_collar, head, left_shoulder, right_shoulder, left_elbow, right_elbow, left_wrist, right_wrist`；22–36 为左手，37–51 为右手，两手都按 `index, middle, pinky, ring, thumb` 各 1/2/3 节排列。**left_wrist/right_wrist 的零基索引是 20/21**，不要按另一种骨名表平移索引。

解析器会规范兼容的展平 axis-angle、旋转矩阵或 wxyz 四元数输入，但不展开 hand-PCA；52/55 关节检测可能覆盖传入的 `model` 并警告。`poses/trans` 缺失、帧数错配或非有限数值会报错。`betas/gender` 当前不驱动人体模型推理，也不会自动生成人体网格；缺 `rest_joints` 时使用近似静止偏移并警告。缺 `fps` 的兼容回退是 30，并非已确认的真实帧率，须依据交接来源确认后才能交付。

```python
import bpy
import dsh_blender_kit as kit

motion_entry = params["motion_entry"]
motion = kit.human_rig_motion.parse_smplh_npz(
    params["validated_npz_path"], model=motion_entry["format"])
rig_result = kit.human_rig_motion.build_armature_from_motion(
    motion, fps=motion["fps"], name=params["rig_name"],
    bone_scale=params["motion_scale_factor"], collection=params["rig_collection_name"])
mesh_objs = [bpy.data.objects[name] for name in params["character_mesh_names"]]
alignment = kit.human_rig_motion.align_mesh_to_rig(
    mesh_objs, rig_result["armature"], bind=params["bind_mesh"],
    height_normalize=params["normalize_height"], clearance=params["rig_clearance_m"])
```

解析结果使用 `translations` 作为规范平移键，保留源轴；建骨时转到 Blender Z-up/−Y-forward。`bone_scale` 同时乘静止骨长与根位移；建骨接口的 `fps` 必须是正整数，控制播放速度而不做时间重采样；非整数源帧率须由调用方先确定播放/重采样方案，不直接强转后声称时序无损。返回 `armature`、`action`、`frameStart/frameEnd`、`boneCount` 与 `warnings`；逐帧复核骨盆、腕关节和脚接触。对齐以静止网格/Rest 骨界限为依据，不以当前变形包围盒反算；`bind=False` 不声称蒙皮成功，自动绑定有未加权顶点会报错，已有完整 Rig 的资产不能擅自重绑。

### scene_spatial_ref：相机、地面与空间锚点

`scale_factor` 的唯一口径是 **`world = source × scale_factor`**。MoGe 可能有约 `0.52×` 系统漂移；先用已知尺寸标定，再由调用方显式传入校正值：若确认 source/truth 为 0.52，应传 `1 / 0.52`；若 source/truth 为 `1 / 0.52`，才传 0.52。库内不自动推断，不解析 `scale_note` 来猜倍率，也不固定把所有 MoGe 结果乘 0.52。内参是归一化 3×3 K，焦长为正、无 skew、底行为 `[0,0,1]`；不会因世界尺度改变而再缩放 K。

```python
import dsh_blender_kit as kit

spatial_entry = params["spatial_entry"]
scale_factor = spatial_entry["scale_factor"]
intrinsics_norm = params["decoded_intrinsics_norm"]
depth = params["decoded_depth_rows"]
anchors = params["decoded_anchors"]
calibration = kit.scene_spatial_ref.apply_intrinsics_to_camera(
    intrinsics_norm, width=spatial_entry["width"], height=spatial_entry["height"],
    position=params["source_camera_position"], rotation=params["camera_rotation_xyz_rad"],
    scale_factor=scale_factor, name=params["spatial_camera_name"])
ground = kit.scene_spatial_ref.build_ground_from_depth(
    depth, intrinsics_norm=intrinsics_norm, scale_factor=scale_factor,
    patch_size=params["depth_stride_px"], name=params["ground_name"])
proxies = kit.scene_spatial_ref.build_anchor_proxy_boxes(
    anchors, scale_factor=scale_factor, collection=params["anchor_collection_name"],
    prefix=params["anchor_name_prefix"])
```

调用顺序必须先相机再地面：相机接口设置活动透视相机、分辨率/像素比、lens/sensor 与主点偏移；显式 `position` 按倍率变到世界米制，`rotation` 为 Blender XYZ Euler 弧度。深度是沿光轴距离，不是视线长度；地面使用像素中心与 `patch_size` 步长采样，在相机局部 −Z 前向/+Y 向上反投影后，应用活动相机世界旋转和平移拟合主平面。深度只乘一次倍率，不再缩放已经标定的相机世界位置；陡峭主平面会警告，不能不看图就当成地板。

锚点接受 `{center, size, name?, rotation?}` 列表或 `{anchors: [...]}`；center/size 是源世界三向量，size 为正，旋转为 XYZ 弧度，不再套相机变换。返回 `objects`、`anchors`、`scaleFactor` 与 `warnings`。核对地面法线、`reprojectionRmsM`（米制平面拟合 RMS，不是像素误差）和旋转代理盒 `bboxWorld`；代理盒只表示测量约束，仍需建可交付场景。

### image_ref_layers：三视图投影与透明图层

先逐张经 `loadAsset` 登记 `views` 里的图片，将返回名填入 `params["registered_views"]`。每项为 `{name, datablockName, direction}`；`direction` 是从物体指向相机的世界方向三向量，须按已确认的正/侧/背方位填写，不是文件名猜测的朝向。RGBA `layers` 要复核 alpha、遮挡次序与视差；只需 2.5D 时可在已授权平面上分层装配，不能据此承诺侧背面有完整体积。

```python
import bpy
import dsh_blender_kit as kit

reference_views = [{"name": view["name"], "image": bpy.data.images[view["datablockName"]],
                    "direction": view["direction"]} for view in params["registered_views"]]
projection = kit.mesh_asset.project_views_bake(
    bpy.data.objects[params["projection_mesh_name"]], reference_views,
    size=params["texture_size_px"], blend_mode=params["projection_blend_mode"],
    camera_gap_m=params["projection_camera_gap_m"])
```

这是按轮廓/纵横比拟合的正交投影，不自动估计参考相机标定。`FRONT_FIRST` 优先名为 front 的视图，再按输入次序填未覆盖像素；`AVERAGE` 按朝向与 alpha 混合。透明和被遮挡像素不会被算作覆盖；查 `coverageRatio`、`perViewCoverage`、剩余零 alpha 区与接缝，缺面仍记 `unknown` 并补图/补绘。返回的 `images["BASE_COLOR"]` 是内存图像，应接材质并通过工程工具保存/导出。

### 服装遮罩、权重传递与可解 BVH 验收

```python
import bpy
import dsh_blender_kit as kit

body_obj = bpy.data.objects[params["body_object_name"]]
garment_obj = bpy.data.objects[params["garment_object_name"]]
# 先从完整有权重的身体配置传递，再遮罩被衣物覆盖的皮肤。
weights = kit.cloth_collision.transfer_weights_corrective_smooth(
    garment_obj, body_obj, transfer_data_type=params["weight_data_type"],
    smooth_factor=params["corrective_smooth_factor"], smooth_repeat=params["corrective_smooth_repeat"])
occluded = kit.cloth_collision.build_occluded_vertex_group(
    body_obj, garment_obj, name=params["occluded_group_name"], offset_m=params["occlusion_offset_m"])
masked = kit.cloth_collision.apply_mask_modifier(body_obj, occluded["groupName"], invert=True)
collision = kit.cloth_collision.bvh_between_meshes(
    body_obj, garment_obj, frames=params["qa_frames"],
    tolerance_mm=params["penetration_tolerance_mm"], use_evaluated=True)
```

遮挡组以身体顶点外法线射线实际命中衣物为依据，不把附近未遮挡皮肤全藏掉；`invert=True` 的 MASK 隐去组内皮肤，保留可见体表。权重传递限定 `VGROUP_WEIGHTS`，返回 live DATA_TRANSFER 与 CORRECTIVE_SMOOTH 修改器，须求值后复查蒙皮；`smooth_factor` 为 0–1，`smooth_repeat` 为有界非负整数。此操作不替调用方建立合适的服装 Armature 修改器顺序，需按 Rig 与布料方案设置并逐帧验证。

BVH 的 `mesh_a` 为身体/参考表面，`mesh_b` 为衣物/查询表面，使用世界米制求值网格，距离输出为 mm；未应用 `scene.unit_settings.scale_length`，先确认几何已按世界米制归一。相交对按原多边形去重；`tolerance_mm` **不膨胀 BVH**，也不抹掉真实相交。`frames=None` 只查当前帧，显式帧表至多 250 个；逐帧结果在 `frames`，汇总取最大相交对与最小距离，结束后恢复帧/子帧。`minSignedDistanceMm` 的负值只采样 mesh_b 顶点，不能声称连续最大穿深；开放 mesh_a 的符号来自局部法线，不是闭合体内外证明。

必须按服装类型选择可解口径并记录证据：

| 类型 | 门槛与容差 | 必需证据与边界 |
| --- | --- | --- |
| 贴身服装 | 对 **MASK 隐去被遮挡皮肤后的未遮挡体表**校验 `intersectingPairs = 0` | `use_evaluated=True`，复核 MASK 可见范围、动作帧、signed distance；不可拿原始完整身体的必然遮盖相交冒充失败 |
| 单层水密整体壳 | 弯折穿深 `<= 2.0 mm` | 保持水密并量测弯折区域；接口 `passed` 仍要求相交对为 0，即使容差设为 2.0 也不会放行相交，需另按壳体规则判断，不能改写原报告 |
| 自由披风 | 身体—披风 `intersectingPairs = 0`，且自身深穿插（`> 2.0 mm`）为 `0` | 另做非邻接面自身穿插与穿深检测；**不把折痕微米级浅表接触当失败**，也不把未测自碰撞当通过 |

该双网格接口拒绝把同一网格传两次，不提供自碰撞检测；`deepPenetratingVertices` 是 mesh_b 顶点相对 mesh_a 的诊断值，不是披风自身深穿插计数。需要另行检测自交、壳体连续最深穿透或帧间碰撞时，追加对应几何/物理验证并保留 `unknown`，不可只凭单个 `passed` 或渲染图声称全部通过。

### 冻结公共签名速查

下列参数声明与公共契约一致；上文调用示例中的尺寸、采样、容差和预算均应来自已确认条目、Brief 或校准结果。

| 模块 | 函数签名 |
| --- | --- |
| `mesh_asset` | `normalize_external_mesh(objs, *, target_height_m=None, up_axis='Y', forward_axis='-Y', recalc_normals=True, merge_doubles=1e-05, drop_loose=True)` |
| `mesh_asset` | `remesh_decimate(obj, *, target_faces=None, voxel_size=None, method='DECIMATE', preserve_uv=False)` |
| `mesh_asset` | `smart_uv_rebuild(obj, *, angle_limit=66.0, island_margin=0.02, uv_name='UVMap')` |
| `mesh_asset` | `bake_maps(high_objs, low_obj, *, channels=('BASE_COLOR', 'NORMAL', 'ROUGHNESS', 'AO'), size=1024, samples=16, margin_px=8)` |
| `mesh_asset` | `project_views_bake(obj, views, *, size=1024, blend_mode='FRONT_FIRST', camera_gap_m=2.0)` |
| `human_rig_motion` | `parse_smplh_npz(path, *, model='smplh')` |
| `human_rig_motion` | `build_armature_from_motion(motion, *, fps=30, name='MotionRig', bone_scale=1.0, collection=None)` |
| `human_rig_motion` | `align_mesh_to_rig(mesh_objs, armature_obj, *, bind=True, height_normalize=True, clearance=0.002)` |
| `scene_spatial_ref` | `apply_intrinsics_to_camera(intrinsics_norm, *, width=None, height=None, camera=None, position=None, rotation=None, scale_factor=1.0, name='SpatialRefCamera')` |
| `scene_spatial_ref` | `build_ground_from_depth(depth, *, intrinsics_norm, scale_factor=1.0, patch_size=16, name='GroundPlane')` |
| `scene_spatial_ref` | `build_anchor_proxy_boxes(anchors, *, scale_factor=1.0, collection=None, prefix='Anchor')` |
| `cloth_collision` | `build_occluded_vertex_group(body_obj, garment_obj, *, name='Occluded', offset_m=0.002)` |
| `cloth_collision` | `apply_mask_modifier(body_obj, group_name='Occluded', *, invert=True)` |
| `cloth_collision` | `transfer_weights_corrective_smooth(garment_obj, body_obj, *, transfer_data_type='VGROUP_WEIGHTS', smooth_factor=0.5, smooth_repeat=3)` |
| `cloth_collision` | `bvh_between_meshes(mesh_a, mesh_b, *, frames=None, tolerance_mm=0.0, use_evaluated=True)` |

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
