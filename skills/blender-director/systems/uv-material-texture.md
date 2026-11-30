# UV、材质与纹理

```json
{"id":"uv-material-texture","version":"1.0.0","requiredOps":[{"opId":"script.exec","minOpVersion":1}]}
```

## 输入

已完成主体结构验证的网格对象、对象材质槽清单、共享材质使用者、Brief 的表面风格与纹理预算，以及工作区授权的贴图资源相对路径。

## 材质审美与反塑料感原则

**禁止用 64×64 双色大棋盘格、高饱和纯单色塑料块作为最终表面外观。** 即便是程序化生成材质，也要有真实的物理反射层与微细节层次：

1. **同一道具/场景做材质反差**：比如台灯底座用半哑光烤漆（`Roughness 0.35–0.45`）配拉丝黄铜灯杆（`Metallic 1.0, Roughness 0.25–0.38`）和透光乳白/磨砂玻璃灯罩；不要全件刷成同一个漫反射质感。
2. **打破绝对均匀（Break Up Uniformity）**：纯色物体看上去假，核心原因是所有像素的粗糙度与法线一模一样。用 `kit.material` 内置的多层 Noise/Ramp 粗糙度扰动与微凹凸，或手动接细腻高频 `ShaderNodeTexNoise`（`Scale 30–180`）轻微调起伏，让光影打在表面能看得出金属丝感、木纹或织物纤维。
3. **贴图分辨率与平铺尺度**：外部或烘焙贴图要按物体实际米制大小调整 UV 或 `Mapping` 缩放，保证近景不糊马赛克；方向性纹理（木纹、布纹、拉丝）须顺着零件结构方向展开。

### PBR 物理起点参考表（Linear 色彩空间）

| 表面类别 | Metallic | Roughness | 质感关键 |
| --- | :---: | :---: | --- |
| 抛光金属 / 铬 / 铜 | `1.0` | `0.12–0.30` | 反照率提亮（`0.6–0.95`），靠环境光或 HDRI 提供可辨高光反射 |
| 拉丝金属 / 铸铁 | `1.0` | `0.35–0.55` | 配合各向拉伸噪声做轻微 Roughness 起伏与细微凹凸 |
| 汽车漆 / 金属烤漆 | `0.0`（或底材金属） | `0.25–0.45` | 开启清漆层 `Coat Weight 0.2–0.5`，低强微橘皮法线 |
| 木材 / 实木家具 | `0.0` | `0.35–0.65` | 一维拉伸噪声做深浅木纹渐变，配浅粒度凹凸 |
| 织物 / 棉麻布料 | `0.0` | `0.72–0.92` | `Sheen Weight 0.3–0.6` 呈现边缘绒感，高频微凹凸表现编织密度 |
| 玻璃 / 亚克力 | `0.0` | `0.02–0.18` | `Transmission Weight 0.85–1.0`、`IOR 1.45–1.52`，依赖真实壁厚与背后受光 |
| 皮肤 | `0.0` | `0.42–0.58` | `Subsurface Weight 0.1–0.25`，忌用过强导致像蜡像 |

## UV 展开与定量检查

1. 切到 `uv-editing`（`blender_view.action=set`）观察实际展开状态，先用 `kit.uv.ensure_uv_layer` 保证层存在。
2. 硬表面或常规道具用 `kit.uv.smart_uv_project(objs, angle_limit, island_margin)` 展开（`angle_limit` 为**角度制**如 `66.0`，`island_margin` 约 `0.02`），再用 `kit.uv.pack_islands` 合理紧凑排版。角色头部、四肢和带方向木纹的家具优先在隐藏边缘做语义接缝再展开。
3. 执行 `kit.uv.uv_stats(obj)` 核查 `uvLayerCount`、是否有出界 UV、覆盖率与零面积岛数（`zeroAreaIslands` 必须为 0，否则局部贴图会拉成纯色糊条）。

## `kit.material`、`loadAsset` 与贴图烘焙流水线

```python
import dsh_blender_kit as kit
kit.uv.smart_uv_project(objs, angle_limit, island_margin)
```

| 能力入口 | 用途与关键注意 |
| --- | --- |
| `kit.material.pbr_metal`、`kit.material.pbr_wood`、`kit.material.pbr_fabric`、`kit.material.pbr_glass`、`kit.material.pbr_skin`、`kit.material.pbr_painted`、`kit.material.pbr_emissive` | 开箱即用的多节点程序 PBR 配方，内部统一走 Blender 5.3 英文 socket identifier（`Base Color` / `Roughness` / `Metallic` 等）；修改单个零件材质前**先复制共享材质数据块**避免误伤全局 |
| `blender_project.action=loadAsset` | **外部图片/HDRI 的唯一合规载入入口**：传 `assetKind: "image"`、`path`（工作区相对路径）、`colorspace`（颜色贴图用 `sRGB`，粗糙度/法线/金属度等数据图用 `Non-Color`）和 `name`，保留返回的 `datablockName` |
| `kit.material.from_image_texture` / `kit.material.pbr_pbr_maps` | 根据 `datablockName` 或 `bpy.data.images[...]` 组装单图或 `Albedo + Roughness + Normal` 多通道 PBR；严禁在脚本里传磁盘路径或调用 `images.load` |
| `kit.texture.bake_procedural_pbr` | 若使用了复杂程序化噪点/渐变且需要导出 `.glb` / `.fbx`，用 `bake_procedural_pbr(obj, size=1024, channels=('BASE_COLOR', 'ROUGHNESS', 'NORMAL'))` 烘焙成内部贴图并重连兼容节点树，防止导出后纹理全部丢失变单色 |
| `kit.qa.check_external_images` | 检查材质槽是否存在断链或空贴图，保证 `missingImages` 为空 |

## 同屏视觉检验（shading + `MATERIAL`）

完成材质后切 `shading` / `MATERIAL` 查看真实反射与贴图方向，再用 `blender_capture.source=inspection_sheet` 和受控 `render` 看四面光影：
- 确认贴图**没有接缝撕裂、没有格子放大发虚、没有高光死白或全黑死角**；
- `blender_verify(kind='material')` 除了查材质槽和节点连线，还会检查 `minSmoothRatio`，发现棱角刺眼及时补回 `use_smooth`。

## 输出与下一阶段门槛

输出各对象材质配置、`uv_stats` 数值、载入或烘焙图像清单（`datablockName`、尺寸、色彩空间、`sha256`）、`checks` 与 `blockers`（未读回纹理链或缺贴图检查记 `unknown`）。

| 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- |
| UV 展开与岛利用率 | 层 / % / 岛数 | 零面积岛为 0；按 Brief 覆盖率与边距 | `uv_stats`、UV 视图截图 |
| 材质结构与光滑着色 | 槽数 / 0–1 | 非空槽、无断链外图、曲面平滑比达标 | `nodes`/`material` 查询、`material` 断言 |
| 外观质感与还原度 | 评审 | 贴图清晰、无塑料/棋盘假质感、不抢曝光 | `MATERIAL` / `RENDERED` 出图 |

若发现纹理糊、接缝明显或导出丢材质，先修 UV/材质并重新执行 `bake_procedural_pbr`，不要直接带病进入最终渲染导出。
