# 骨骼、蒙皮与动画

```json
{"id":"rig-skin-animation","version":"1.0.0","requiredOps":[{"opId":"script.exec","minOpVersion":1}]}
```

## 输入

角色或机械体网格、Brief 的身高/风格比例、是否需要绑定与动作、帧率/帧范围、目标引擎轴向；改模/改动作时先用 `blender_scene_query.kind=rig` 或 `animation` 读回现有骨架、顶点组、Rest Pose 与既有动作（严禁随意改已有骨名或删他人动作）。

## 造型前置门禁（禁止拿方块人直接绑骨交差）

- `kit.character.humanoid_blockout(height, proportions)` **只允许作为阶段一的比例白模与关节定位参考**，**严禁把分离立方体/圆柱体的方块人直接绑骨当成最终角色交付**。
- 进入绑定前，身体必须已是连续、平滑且有清晰人体剪影与关节转折的网格（头部有上下颌/鼻梁/眉弓体积，手脚有明确形体区分，肩/肘/髋/膝顺滑过渡不突兀）；服装与配饰需分出独立网格并留出合理厚度与穿着间隙。

```python
import dsh_blender_kit as kit
kit.character.humanoid_blockout(height, proportions)
```

## 骨架建立、Rest Pose 与干净蒙皮

1. **标准项目朝向（新角色）**：采用 `Z-up`、面向 `-Y`、角色左为 `+X`、脚底贴 `z=0`；采用微弯肘膝的自然 **T-Pose / A-Pose** 作为 Rest Pose（微曲角度能帮 IK/动画清晰判断膝肘弯曲方向）。
2. **对称与锚点建骨**：网格对称阶段用 `kit.character.symmetrize_mesh`；将核心关节锚点（`pelvis` / `spine` / `chest` / `neck` / `head` / `head_tip` 及左右 `.L`/`.R` 的 `shoulder/elbow/wrist/hand/hip/knee/ankle/toe`）精准落在实际关节旋转中心而非物体表面，然后调 `kit.character.create_rig_from_anchors` 生成闭合骨骼层级。
3. **自动权重清理**：用 `kit.character.bind_automatic_weights_clean` 绑定角色网格与贴身服装，清理零权重与过量影响骨（一般单顶点 ≤4 根骨并归一化）；读回确认 `unweightedVertices === 0` 且权重归一化偏差接近 0。
   - **服装防撕裂关键技巧**：刚性护甲、腰带或大面积固定衣片（如背心领口、披风肩带缝合边）如果直接走自动权重，容易被上臂骨骼误拉导致腋下/领口穿模撕裂！对只随胸腔运动的衣片区域，**手动清掉无关手臂骨骼权重、集中赋给 `chest` 等核心脊柱骨**；Armature 修改器放在布料物理（Cloth）或 Subsurf 之前保证运动先变形再做次级垂落。

## 动画关键帧与 `kit.anim` 实战

> **重要单位校验**：`dsh_blender_kit.anim` 的 `set_pose_bone_rotation` 与 `keyframe_object_transform` 均接收 **角度制（degrees）** 欧拉角！不要错传弧度导致动作几乎不动或转飞。

| API | 功能与易错点 |
| --- | --- |
| `kit.anim.set_pose_bone_rotation(armature, bone_name, euler_deg, frame)` | 按局部 XYZ 欧拉角（°）在指定整数帧设置 Pose 骨旋转并打关键帧；抬臂/屈肘先在 `Rest Pose` 验证正负旋转轴向，**别把手腕反向掰折或穿进躯干** |
| `kit.anim.keyframe_object_transform(obj, frame, location, rotation_euler)` | 为对象根位置（m）与根旋转（**degrees**）插入关键帧；移动重心时保持脚底不严重穿过地面 |
| `kit.anim.sample_pose_frames(frames)` | 对关键帧列表 `[1, 16, 30, 45, 60]` 真实求值采样，返回每帧骨架世界变换变化与 `worldTransformDelta` |

- **动作可读性与多帧检验**：不要只打 2 帧生硬机械旋转。加入核心起伏/呼吸（脊柱/头部配合小幅跟随）、重心微移与夸张度适宜的弧线运动；在极限帧（如举臂、迈步、转身）切 `inspection_sheet` 和 `render` 亲自检查肩窝塌陷、手肘穿插、衣服撕裂，通过后再进交付，最后恢复约定的静止/起始帧。

## 输出与下一阶段门槛

输出骨架结构（骨数、Rest Pose 约定）、权重检查统计、关键帧范围与采样帧序列、多姿态截图与 `blender_verify`（`rig` + `animation`）结果、`checks` 与 `blockers`（未采样动作区间或缺导出验证记 `unknown`）。

| 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- |
| 骨架层级与权重 | 异常数 / 权重偏差 | 无孤立骨、`unweightedVertices=0`、归一化误差达标 | `rig` 查询与 `rig` 断言 |
| 姿态变形与服装间隙 | m / 评审 | 极限姿态不穿模、不撕裂、无面条扁平坍塌 | 极限姿态四视图与 `evaluated` 检查 |
| 关键帧动作与导出保留 | frame / deg / 动画数 | 采样帧有真实位移/角变化；导出后 Action 保留 | `animation` 断言、`.glb`/`.fbx` 回导 |

发现关节瘪陷或衣服破面优先调锚点位置、关节环线与权重分配，不要在权重一团糟时强行靠布料模拟掩盖。
