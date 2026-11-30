# 人物 Workflow

```json
{"id":"character","version":"1.0.0","requiredOps":[]}
```

## 输入与输出

输入为 `assetType=character` 的 Brief：角色设定（写实/风格化/Q 版）、体高与头身比、服装与配饰、是否需要骨骼动作或布料物理、预算与导出格式；改现有角色走 [model-editing](model-editing.md)。输出按 [Director](../SKILL.md) 交付工程、可导出网格/骨架/动作、阶段 `checks` 与 `blockers`（缺侧视或未测部分记 `unknown`）。

## 人物成型铁律（严禁拿积木块或发泡橡皮泥充当成品）

1. **`humanoid_blockout` 只是尺子，不是成品皮肤**：阶段一可用 `kit.character.humanoid_blockout(height, proportions)` 快速锁定身高、肩宽、骨盆高度与标准关节位置（写实成人一般 **7.5–8 头身**，风格化 **4–6 头身**），**禁止直接拿未做有机造型的分离方盒与直筒冒充人物交付**。
2. **连续体态与关键剪影特征**：
   - 使用多道变化合理的 `kit.geo.loft_sections(sections)` 配合 `SUBSURF`/`MIRROR`/平滑处理塑造躯干（锁骨肩斜肌、胸腔、收腰、胯部）、四肢（上臂/前臂肌肉转折、腕部收细、掌指外轮廓、大腿/小腿肚子与脚背）以及头部（下颌角、颧骨、鼻梁与眼窝眉弓起伏），避免身体像上下一般粗的充气香肠或 Voxel Remesh 过厚的肿块；
   - 保持平滑着色同时在关节处保留可自然折弯的环线，对称阶段用 `kit.character.symmetrize_mesh`。
3. **分件服装与真实厚度**：
   - 衣服（上衣、裤裙、腰带、护肩）**必须独立于裸体网格**（可从体表环线外扩或按更宽松的截面放样再用 `SOLIDIFY` 给 `8–15mm` 合理厚度），**领口、袖口与腰身留出清晰分层间隙，严禁把衣服边缘陷进胸口皮肤撕成锯齿**；
   - 披风、飘带、长裙等垂坠部件用高密度均匀四边面制作并设好肩部 `PIN_Cloth` 缝合点与身体/外衣碰撞，保证垂落顺滑自然，禁止挂一块平直硬木板在背上。

## 制作流程

1. **定比例与有机本体**：从 Brief 锁定体高与头身比；`humanoid_blockout` 可选作尺寸/关节锚点参考，但不得把方块人当成主体。直接调用 `kit.character.build_organic_base(height=character_height, proportions=proportions, name='CharacterBody')` 建立连续有机身体，并用正侧视图检查剪影。
2. **本体拓扑与落地检查**：对有机网格核对头、颈肩斜肌、胸廓收腰、骨盆与四肢过渡；用 `kit.qa.recalc_normals_outside`、`kit.qa.check_manifold` 与 `kit.qa.place_on` 确认法线正确、连续本体无洞、脚底落地 `z=0`。`build_organic_base` 是雕刻/重拓扑底座，不是可直接用于动画的四边面拓扑；需要动作时先完成关节变形环线和必要重拓扑，再以最终身体生成衣壳。
3. **从身体生成独立服装壳**：用 `kit.character.create_garment_shell(body, z_min=garment_z_min, z_max=garment_z_max, clearance=garment_clearance, thickness=garment_thickness, name='Garment')` 起合身衣物，再按造型增补领口、袖口、裤裙、鞋靴等并做 UV / 材质。注意该 API **不覆盖指缝/指蹼**（夹具样例曾测得 **378 对相交**，手套须另做）；它生成的是**开放壳**，夹具样例在 `SOLIDIFY` 前测得 `nonManifoldEdges=350`，不能把该基础壳误判成封闭流形。保留并检查 `SOLIDIFY` 厚度结果，必要时再封口/修拓扑；勿用未核查的闭合断言跳过验收。切 `uv-editing` 沿躯干侧缝/内侧接缝展开，以 `kit.uv.uv_stats` 检查零面积岛；在 `shading` / `MATERIAL` 用 `kit.material.pbr_skin`（适量 SSS）、`kit.material.pbr_fabric`（Sheen + 细微织纹），或经 `loadAsset` + `kit.material.pbr_pbr_maps` 装配真实贴图，需要时用 `kit.texture.bake_procedural_pbr` 烘焙兼容通道。

   `create_garment_shell` 在静止姿态下按 `clearance` 正确外扩，但**不保证姿态变形后的衣壳跟随**：抬臂、屈肘、大幅前屈时，腋下等凹面折叠区会出现衣壳穿入身体。当前无参数可消除此问题，单纯增大 `clearance` 反而可能恶化。若需动作帧安全，自行加碰撞约束、按目标姿态烘焙修形，或改用布料模拟；对静止姿态和目标动作帧的求值后网格使用 **BVH 求交 + signed distance（有符号距离）** 验证，不要只靠渲染图，不透明表面看不出内部相交。

4. **面部与眼睛**：`build_organic_base` 返回后，直接从 `body['kit.anchors']` 读取 `eye.L` / `eye.R`（局部空间静止球心，`+X` 为左），不要自行扫描头部最低 Y 再偏移；这种宽带取极值的放置法在实测样例中产生约 **19–24mm** 的球心到脸面间隙，导致眼球悬浮。眼球半径使用 `kit.eye_radius = (height / heads) * .05`；锚点位于最终脸面沿 `kit.eye_normals` 的对应外向单位法线偏移 `kit.eye_offset = kit.eye_radius * eye_offset_ratio` 的位置（有符号米值，参数存于 `kit.eye_offset_ratio`）。`eye_offset_ratio` 接受 `[-0.5, 0.5]` 的有限值，默认 `−0.15`（球心略入体内；默认体高 1.75m、7.5 头身时为 −1.75mm），默认比例下约 1/4 球面外露。需要旧的外凸放置时，在构建身体时显式传 `eye_offset_ratio=0.5`。**锚点已含 offset，不能再加一次，也不能再沿法线额外外推 `0.5 × radius`**。直接按下列片段放球（已导入 `kit`，`body` 为返回对象）：

   ```python
   from mathutils import Vector
   anchors, eye_radius = body['kit.anchors'], body['kit.eye_radius']
   for side in ('L', 'R'):
       eye_key = 'eye.' + side
       eye_center = body.matrix_world @ Vector(anchors[eye_key])
       eye = kit.geo.make_sphere(radius=eye_radius, name='Eye.' + side, location=eye_center)
   ```

   自定义半径时，先以 `anchor - normal * body['kit.eye_offset']` 还原局部脸面落点，再沿同一法线按所需有符号深度偏移，最后转世界空间；不要用世界 Y 代替表面法线，并同步匹配眼睑/皮肤形状。锚点不是姿态约束，动画眼球须刚性附着头骨，避免混入颈部渐变权重。**结构限制**：`build_organic_base` 已有与闭合本体连通的眼睑环，默认负偏移让球心合理入体；基座仍缺充分的眉弓、鼻翼、颧骨和口周塑形。若要自然人眼观感，需继续完成面部整体雕塑或换用带面部细节的模型，单独调整球心深度不能补足完整面部结构。
5. **建骨、权重与服装绑定**：在有机本体完成后，按关节旋转中心用 `kit.character.create_rig_from_anchors` 建立骨架，运行 `kit.character.bind_automatic_weights_clean` 并检查零权重。服装单独绑到同一骨架，胸领、袖口和披风肩部重点修权重，确保 `ARMATURE` 排在 `CLOTH` 修改器之前。
6. **动作、物理预落位与极限帧挑刺**：使用 `kit.anim.set_pose_bone_rotation`（**角度制**）与 `kit.anim.keyframe_object_transform` 制作起止自然、脊柱带呼吸起伏的动作序列，再用 `kit.physics.step_simulation_bounded` 跑足服装布料落位窗口。在 Rest Pose 与动作极值帧用 `kit.anim.sample_pose_frames` 和 `inspection_sheet` 查看正、侧、背与特写，逐帧检查腋下/腹股沟/披风是否穿插撕裂。
7. **终检与交付**：`blender_verify` 校验 `grounded`、`topology`、`material`、`rig`、`animation` 与 `assembly`；然后按 [优化导出 QA](../systems/optimization-export-qa.md) 保存 `.blend` 并导出 `.glb`/`.fbx` 回导复查动画与蒙皮保留情况。

## 阶段门槛

| 阶段 | 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- | --- |
| 比例与身体拓扑 | 体高、非流形边、平滑度 | m / 个 / 0–1 | 脚底 `z=0`、本体连续无杂块、闭合清晰 | `bboxWorld`、正侧背四视图 |
| 服装、UV 与表面 | 服装厚度/间隙、缺失贴图 | m / 个 | 无胸口穿模锯齿、无廉价棋盘假质感 | `uv_stats`、`material` 断言、近景渲染 |
| 绑定、物理与动作 | 未绑定顶点、权重偏差、帧采样差 | 个 / 偏差 / frame | `unweightedVertices=0`、极限姿态不穿模、动作保留 | `rig`/`animation` 断言、多帧渲染与回导 |

比例歪、胸口啃穿或披风变硬板，必须在对应阶段立刻修形调权重，不能靠只拍正面躲避检查。
