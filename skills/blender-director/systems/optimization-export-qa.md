# 优化、导出与 QA

```json
{"id":"optimization-export-qa","version":"1.0.0","requiredOps":[{"opId":"script.exec","minOpVersion":1}]}
```

## 输入

待验收的场景/资产源工程、Brief 的尺寸/结构/预算/交付格式要求、当前 `checkpoint`、以及导出后需兼容的目标平台约束。修改或精简前必须先保存可编辑 `.blend` 源工程或建立安全检查点，不把不可逆简化直接覆写到源网格上。

## 最终视觉与结构自我挑刺（Ship Gate 前置审视）

导出之前，必须切回 `modeling`/`shading` 亲自用 `blender_capture.source=inspection_sheet` 和受控 `render` 看图挑毛病——**不能只看代码断言全绿就闭眼交付**：

1. **像不像实物，有没有明显低级穿帮？** 功能件（灯泡与灯座、门与门框、桌腿与桌面、衣领与肩膀）是否真实贴合/嵌套，还是悬空或互相穿插啃出锯齿？
2. **表面像不像目标材质？** 曲面有没有明显一棱一棱的平面感？有没有拿低清棋盘格凑数？高光有没有炸成死白窟窿，或暗部黑成一团？
3. **取景和预览图是否可读？** 成品渲染主角占屏幕 55%–75%；`00-预览图`/四视图检查表确实展示了 `front / right / top / iso_3_4` 四个不同角度，而不是降级重复图。

## 确定性空间与资产自检（`kit.qa`）

在 `script.exec` 中调用以下 `dsh_blender_kit` 质检工具，结合 `blender_verify` 完成数据门禁：

| API / 断言 | 检测内容与关键注意 |
| --- | --- |
| `kit.qa.scene_stats` | 汇总全场景网格/顶点/面/求值三角面数，核对是否超出 `maxTriangles` 预算 |
| `kit.qa.world_bbox(obj)` | 读取受父子与旋转影响后的真实世界包围盒，一切高度与占地都以它为准 |
| `kit.qa.place_on(obj, target_or_z, offset)` | 基于 `world_bbox` 把资产精确贴地（`target_or_z=0`）或落在支撑对象顶面 |
| `kit.qa.recalc_normals_outside` / `kit.qa.check_manifold` | 修复封闭网格反面法线，检查 `nonManifoldEdges` 与意外孤立 `looseParts`（有意开放边界如灯罩口沿/披风下摆除外） |
| `kit.qa.check_external_images` | 核实所有材质引用的贴图均已正常载入且非断链空图（`missingImages` 为空） |
| `kit.qa.check_connectivity(parts, links)` | 按显式声明的连接清单检查功能部件之间是否真存在 `contact` / `supports` / `contains`（防“不穿模但零件悬空”） |
| `blender_verify` | 组合校验 `dimensions`、`grounded`、`contact`、`clearance`、`no_overlap`、`topology`、`material`、`assembly`；动态/绑定资产另加 `rig`、`animation`；参考图任务加 `reference_diff` |

> 若需降低超预算面数，优先减少过高的 `Subsurf`/圆周段数，或者把重复小零件转为共享实例，最后才在可恢复副本上跑有限度简化，注意保护轮廓、UV 接缝、硬边与关节环线。

## 工程保存与多格式导出回导矩阵

1. **先存源工程再导出**：已绑定工程用 `blender_project.action=save`；首次或另存新路径用 `saveAs`（覆盖非空已有文件需用户明确并带 `overwrite=true`）。
2. **导出与重开回导核验**：不要只在当前内存场景里“假定导出没问题”。用 `blender_project.action=export` 输出后，新建空白工程重新 `import` 导出文件，比对网格对象数、世界包围盒尺度、材质槽/贴图保留情况及动作是否完整，测完再 `open` 回已保存的源工程：

| 格式 | 导出要点与常见陷阱 |
| --- | --- |
| `.glb` | 单文件带二进制与贴图（`embedTextures=true`）；复杂程序化材质节点 **必须先跑 `kit.texture.bake_procedural_pbr`**，否则导入 Web/Three.js 后材质退化成空白单色；Y-up 交由导出器自动转换，别提前手转 90° 再转换导致模型趴下 |
| `.gltf` | 明确 `embedTextures=true`（内嵌）或 `false`（外置 `.bin` + 图像），外置模式打包检查同目录伴随文件完整性 |
| `.fbx` | 明确 `axisUp` / `axisForward` 与缩放；带骨架角色注意别在带缩放动画的根骨骼上盲目冻结变换；确认材质槽与纹理完整 |
| `.obj` | 静态几何连同 `.mtl` 与伴随图像一起交付（不含骨骼动画）；`embedTextures` 必须设为 `false`（设为 `true` 会被拒为 `CAPABILITY_UNAVAILABLE`） |

## 输出与交付门槛

输出优化前后面数对比、保存与导出文件路径及 `sha256`、回导核对报告、`checks` 与 `blockers`（未能重开/回导或材质图未验证项记 `unknown`）。

| 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- |
| 尺寸、贴地与装配连通 | m / 布尔 | Brief 尺寸公差；无非设计悬空或穿模 | `dimensions`/`grounded`/`assembly`/`connectivity` |
| 拓扑与纹理健康度 | triangles / 缺失数 | 不超面数预算；封闭件异常边与缺失贴图为 0 | `topology`、`check_external_images`、`uv_stats` |
| 文件持久与回导保真 | hash / 对象数 / m | 文件可读回，回导对象/尺寸/材质/动作一致 | `save`/`export`/`import` 回执与回导报告 |

有任何硬性 `verify` 失败、明显视觉缺陷或回导缺材质缺动画，立即回修并重验受影响阶段后再交付。
