# Lookdev 与人物服装配方

```json
{"id":"lookdev-and-garment","version":"1.0.0","requiredOps":[{"opId":"script.exec","minOpVersion":1}]}
```

按当前阶段按需读取本页：成片构图、人物有机底座与独立衣壳、或陶瓷/石材表面。下列代码是可直接套改的 `script.exec` 片段；先从 Brief、现有对象或配置读取变量，不照抄示例对象名或把尺寸常数硬编码进资产。

## 配方 1：机位、工作室布光、背景

**输入**：需入镜的目标对象序列、镜头填充率、风格 mood、世界背景 RGB 与亮度。**输出**：活动作品相机、Key/Fill/Rim 灯组及当前 World。`fill_ratio=0.65` 是主体占屏约 55%–75% 的执行起点，接口允许 `0.3–0.9`；实际构图仍须看相机画面。`setup_lighting` 会依主体包围盒缩放灯距、尺寸与能量，最后显式写背景，避免相机/灯光调完仍留全黑世界：

```python
import dsh_blender_kit as kit

# hero_body/hero_base 为主体对象；attached_parts 为扁平对象列表。
lookdev_targets = [hero_body, hero_base] + attached_parts
fill_ratio = brief.get('fill_ratio', 0.65)
lookdev_mood = brief.get('lighting_mood', 'studio')
world_color = brief.get('world_color', (0.14, 0.14, 0.16))
world_strength = brief.get('world_strength', 0.6)
camera = kit.lookdev.frame_camera(lookdev_targets, fill_ratio=fill_ratio)
light_rig = kit.lookdev.setup_lighting(lookdev_targets, mood=lookdev_mood)
world = kit.lookdev.clean_world_bg(color=world_color, strength=world_strength)
```

`mood` 使用 `studio`、`warm` 或 `dramatic`。若目标被裁切或占屏偏小，在允许范围内调整 `fill_ratio`，再检查取景；不要用同一画面冒充 `inspection_sheet` 的多视图。

## 配方 2：有机本体与独立服装壳

**输入**：角色体高、比例字典、服装上下边界、净空与厚度（均应来自 Brief/尺寸假设）。**输出**：连续有机身体网格与单独衣壳对象。先生成身体，再按世界 Z 的高度区间提取衣壳；这是造型起手式，身体并非动画就绪四边面拓扑，需要动作时先完成必要的重拓扑，再重建衣壳、建骨与绑定：

```python
import dsh_blender_kit as kit

character_height = brief['height_m']
proportions = brief.get('proportions')
garment_spec = brief['garment']
body = kit.character.build_organic_base(
    height=character_height, proportions=proportions, name='CharacterBody')
garment = kit.character.create_garment_shell(
    body, z_min=garment_spec['z_min'], z_max=garment_spec['z_max'],
    clearance=garment_spec['clearance_m'], thickness=garment_spec['thickness_m'],
    name=garment_spec.get('name', 'Garment'))
```

`create_garment_shell` 只处理身体表面选定高度区间，不覆盖指缝/指蹼；夹具样例曾测得 **378 对相交**，手套需另建并单独验证。其基础衣壳是开放表面；夹具样例在 `SOLIDIFY` 前测得 `nonManifoldEdges=350`。该数字是已知样例证据，不应当作所有模型恒定值，也不能误报为封闭流形；检查已评估的 SOLIDIFY 厚度结果，若需要封闭件再独立封口并验证拓扑。新增骨架时需将衣服单独绑定到同一 Rig 并检查极限姿势。

### `build_organic_base` 的面部结构边界

`build_organic_base` 提供 `eye.L` / `eye.R` 眼锚点、推荐半径和与闭合本体连通的眼睑环。球心位于体表沿外向法线偏移 `eye_offset_ratio × radius` 的位置；参数接受 `[-0.5, 0.5]` 的有限值，默认 `−0.15`（略入体内），默认比例下约 1/4 球面外露。需要旧的外凸放置时，构建身体显式传 `eye_offset_ratio=0.5`。**锚点已含有符号 offset，直接转换到世界空间放球，不能再加一次，也不能再额外外推 `0.5 × radius`**。基座仍缺充分的眉弓、鼻翼、颧骨和口周塑形；自然人眼观感需继续完成面部整体雕塑，单独调整球心深度不能补足这些结构。放置与自定义半径方法见[人物 Workflow](../workflows/character.md)。

### `create_garment_shell` 的 clearance 与姿态边界

`clearance` 是沿体表法线外移的世界米制距离，随后 `SOLIDIFY` 向外加厚。当前实现使用 **`use_even_offset=False`** 限制凹面厚度位移，锐角处可能略减薄；不要打开等厚偏移来追求绝对等厚。名义 **10mm** 壁厚的对照样例中，领口邻面沿法线测得最小厚度为 **9.9517mm**，减薄约 **0.48%**。

`create_garment_shell` 在静止姿态下按 `clearance` 正确外扩：`.004/.008/.012/.016/.024m` 五档对照样例均为 **0 相交**，最小有符号间隙为 **+3.78～+11.44mm**。但它**不保证姿态变形后的衣壳跟随**：抬臂、屈肘、大幅前屈时，腋下等凹面折叠区会出现衣壳穿入身体；动作帧对照中出现 **462–934 对相交**，最深 **−17.2mm**。根因是外扩壳跨入被压缩凹面的对侧分支，不能把静止净空为正当成动作帧安全的证据。

当前无参数可消除此问题，单纯增大 `clearance` 无效；**12→30mm** 的对照中最深穿透反而恶化到 **−28.86mm**。若需动作帧安全，需调用方自行处理，例如加碰撞约束、按目标姿态烘焙修形，或改用布料模拟。

对静止姿态和目标动作极值帧分别获取世界空间求值后网格，使用 **BVH 求交 + signed distance（有符号距离）** 检查相交对数、最小间隙与穿透深度，并单独检查领口 / 腋下局部厚度。不要只靠渲染图：不透明表面看不出内部相交。

衣壳仍**不覆盖指缝 / 指蹼**；有机身体衣袖在腕部截断，手套需独立建模与验证。

## 自由垂坠件（披风）

`create_garment_shell` 只做贴身衣壳；披风使用 `kit.physics.create_cape`。**输入**：Object 模式的单个身体网格与 Brief 中的披风尺寸、布料参数。**输出**：独立 MESH 对象，含顶行 `PIN_Collar`、CLOTH 与 SOLIDIFY；身体已有 ARMATURE 时在 CLOTH 前复用同一 Rig，肩缝随骨骼运动，布料保留自身重力与惯性。

距离参数使用世界米；`shoulder_width` 当前实际为网格半宽，因此用目标顶边总宽的一半调用。省略该参数时取肩锚点间距，无有效肩锚点则取身体包围盒宽度 × 0.72；`length=None` 时取身体高度 × 0.46。`thickness` 默认 0.006m，`clearance` 默认 0.004m；尺寸、厚度、`mass` 必须为正且有限，`clearance` 可为零。`softness` 默认 0.65、限于 `[0,1]`，控制初始折纹和布料刚度；`mass` 默认 0.35kg。`columns=17`、`rows=25`，各至少为 3 且乘积不超过 20,000。

```python
import dsh_blender_kit as kit

# body 为已有身体对象；尺寸与布料目标从 Brief 读取。
cape_spec = brief['cape']
cape = kit.physics.create_cape(
    body, shoulder_width=cape_spec['top_width_m'] * 0.5,
    length=cape_spec['length_m'],
    thickness=cape_spec.get('thickness_m', 0.006),
    softness=cape_spec.get('softness', 0.65), mass=cape_spec.get('mass_kg', 0.35),
    columns=cape_spec.get('columns', 17), rows=cape_spec.get('rows', 25),
    settle_frames=cape_spec.get('settle_frames', 24),
    max_ms=cape_spec.get('max_ms', 10_000),
    clearance=cape_spec.get('clearance_m', 0.004), name=cape_spec.get('name', 'Cape'))
```

函数始终包含布料模拟，默认推进 24 帧；`settle_frames` 为正整数，最多实际推进 250 帧。模拟从当前帧（至少为 1）开始，`max_ms` 限于 `(0,10000]`，仅在帧间检查软超时，单帧求值不能中断。读取对象属性 `kit.simulation_frames`、`kit.simulation_truncated`、`kit.simulation_reason` 确认覆盖范围；未截断不等于已收敛。身体 COLLISION 修改器会尝试补建，但不保证宿主支持。静置后 CLOTH 仍保留；冻结导出时需在合适的 Blender 上下文应用修改器，并复验导出几何。

### 上缘折痕与交付边界

默认 6mm 厚度的 Rest 形态有厚度、有垂坠且非平面，但上缘有皱褶脊，整体偏帐篷状（tent-like）。SOLIDIFY 固定 **`use_even_offset=False`**，厚度为 **5.999890–6.000092mm**；不要改成 `True`，该几何上的等厚偏移会产生约 **240.8mm** 尖峰。顶边中面距肩 **3.97–4.03mm**，求值后网格为 **1 个连通组件、0 条非流形边**，这些指标不代表无相交。

**Rest 下披风与身体仍有 12 对 BVH 相交，当前无参数可消除。** row 0 顶边被钉住，相邻自由行下垂 **78–92mm**，首排内层面与顶缘封口形成折痕，切入上背/斜方肌。顶点 signed distance 全正不能排除面相交；不能把增加 `clearance`、改锚到颈部或缩窄披风当作已验证的修复。函数也不保证抬臂等极端姿态无碰撞。

若上缘折痕不可接受或交付要求零相交，调用方应自行建模披风，设置肩部过渡行与渐变 pin 权重，配置身体碰撞并进行布料模拟；这些是需自行验证的替代路线，不是现有函数的参数修复。对 Rest 和所有目标动作帧的世界空间求值后网格分别做 **BVH 求交 + signed distance（有符号距离）**，同时检查肩缝间隙、厚度、拓扑和背视垂坠外观，调整或重建至零相交后再交付。仅看渲染、顶点距离或世界 AABB 无法证明面不相交。

## 配方 3：陶瓷与石材程序化 PBR

**输入**：由 Brief 选定的材质基色、粗糙度及细节强度。**输出**：适用于 Blender 材质槽的节点材质；建议分别分配给陶瓷器物和石质构件，再用 `blender_verify` 检查 `material` 与近景外观。取值应由材质方案提供，以下均用变量展示：

```python
import dsh_blender_kit as kit

ceramic_spec = brief['materials']['ceramic']
stone_spec = brief['materials']['stone']
ceramic_material = kit.material.pbr_ceramic(
    name=ceramic_spec['name'], base_color=ceramic_spec['base_color'],
    roughness=ceramic_spec['roughness'], glaze=ceramic_spec['glaze'],
    glaze_scale=ceramic_spec['glaze_scale'], micro_detail=ceramic_spec['micro_detail'])
stone_material = kit.material.pbr_stone(
    name=stone_spec['name'], base_color=stone_spec['base_color'],
    roughness=stone_spec['roughness'], weathering=stone_spec['weathering'],
    pore_scale=stone_spec['pore_scale'], bump_strength=stone_spec['bump_strength'])
ceramic_object.data.materials.append(ceramic_material)
stone_object.data.materials.append(stone_material)
```

陶瓷材质含釉色变化、清漆层与烧制微起伏；石材材质含矿物风化、颗粒与孔洞凹凸。若目标导出格式不保留 Coat 输入或细节节点，应按导出 QA 烘焙并回导检查，不以单一灰色预览代替成品验收。

## 阶段门槛

| 阶段 | 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- | --- |
| Lookdev | 主体占屏、裁切与光比 | % / 布尔 | Brief 构图目标；fill_ratio 限于 0.3–0.9 | 相机图、三视图与渲染 |
| 人物服装 | 净空、厚度、非流形边与指缝穿插 | m / 条 / 对 | Brief 尺寸；开放壳仅在预期阶段允许 | 网格拓扑、修改器评估与动作极值帧 |
| 程序材质 | 缺失节点、颜色/粗糙度、烘焙保真 | 个 / 0–1 / 布尔 | Brief 材质方向与导出能力 | `material` 断言、近景渲染与回导 |

无法观测或尚未验证的值标为 `unknown` 并列出 `blockers`，不得把未测的视口/表面指标说成 PASS。
