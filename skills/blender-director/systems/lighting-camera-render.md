# 灯光、相机与渲染

```json
{"id":"lighting-camera-render","version":"1.0.0","requiredOps":[{"opId":"script.exec","minOpVersion":1}]}
```

## 输入

主体世界包围盒 `bboxWorld`、参考气氛/构图、工作区 HDRI 相对路径、渲染引擎偏好与采样/耗时预算。先用 `ids`/`kind` 定向读回现有 `CAMERA` 与 `LIGHT`（不轻易全场景拉 `full`）。

## 作品级布光规范（告别死白反光与雾灰平光）

1. **三点布光的真实比例与避坑**：
   - **主光（Key `LGT_Key_Main`）**：放在相机斜前方 **侧偏 35°–45°、俯仰 30°–45°**（不要正对物体正面直射！）。如果是近距离展示小道具，区域光（`AREA`）大小与距离应配合主体尺寸计算，**不要把超大高能量面光直接架在光滑圆锥/玻璃灯罩正前方——那样会在表面正中照出刺眼的白色圆形或方形光洞**。
   - **补光（Fill `LGT_Fill_Soft`）**：放在主光对侧，更宽更柔和，能量通常取主光的 **1/4 – 1/2**，用于保留暗部细节而不把立体明暗彻底抹平。
   - **轮廓光（Rim `LGT_Rim_Back`）**：放在主体斜后高位（能量约主光 **1/2 – 1.0**），在边缘勾出亮轮廓把主体从深背景里剥离出来。
   - 善用冷暖对比（例如 3200K 暖色主光配 6500K–8000K 冷调补光/环境，或暖白背景光搭微冷边缘光）提升质感。
2. **安全 HDRI 环境光（`loadAsset`）**：
   - 先用 `blender_project.action=loadAsset`（`assetKind: "hdri"`、真实色彩空间如 `Linear Rec.709` 或文件实际空间）注册工作区 `.hdr`/`.exr`。
   - 在 `script.exec` 中通过 `datablockName` 取图连入 `World` 的 `ShaderNodeTexEnvironment → Background → World Output`（典型背景强度 `0.4–1.2`，可通过 `Mapping` 节点 Z 轴旋转把最亮区转向主光侧）。金属和玻璃**尤其依赖真实 HDRI 或周围反光板环境才能显得高级**，纯黑世界里的纯金属会黑成一团。

## 相机与构图规则（解决主体缩成小点）

1. **构图占屏率铁律**：基于目标集总包围盒 `bboxWorld` 中心与跨度自动推算作品相机与焦距（人像/产品常选 `50mm–85mm` 防透视畸变，室内场景选 `24mm–35mm`；正交对齐参照图用 `ORTHO` 配合紧凑 `ortho_scale`）。**主体在成品画面中的高度或宽度应占约 55%–75%**，四边留白均匀——**严禁拉远到让场景变成屏幕中间 10% 的小方块**！
2. **观察视图 vs 作品相机分离**：日常用 `blender_view.action=preset` / `focus` 调整主视口（可用 `padding=1.1–1.25` 框满视角）；作品最终成图单独建 `CAMERA` 对象并设为 `scene.camera`。
3. **转台相机（`kit.anim`）**：展示 360° 道具/角色时调用 `kit.anim.create_turntable_camera(target_obj, radius, height, frames=120)`，按真实 `bboxWorld` 尺寸定 `radius`（例如跨度 × 1.8–2.5），用 `kit.anim.sample_pose_frames(frame_list)` 抽检 `0° / 90° / 180° / 270°` 四角度构图不穿帮、不裁边。

## 渲染选路与无 `VIEW_3D` 工作区降级

- **按 `costProfile` 分阶段采图**：白模与布光位置微调用 `blender_capture.source=inspection_sheet`（`SOLID`/`MATERIAL` 快速连拍）；调定灯光反光再用适中分辨率（如 800×600、`32–64` samples）跑 EEVEE 或 Cycles `render`；耗时长的序列与终检高采样渲染通过 `blender_job` 跟踪，不重复并发提交。
- **切 `rendering` / `compositing` 工作区的正确姿势**：这两个工作区在 Blender 默认布局下没有主 `VIEW_3D`，调用 `blender_view.action=get` 会合法返回 `viewAvailable: false`（`rotation`/`location` 可能为 `null` 或省略）。此时**不要对它们发 `focus`/`preset` 或当成故障**——作品渲染 `source=render` 仍正常走 `scene.camera` 出图；需要拍四视图 `inspection_sheet` 时，请先用 `blender_view.action=set` 切回 `modeling` 或 `shading` 并确认 `viewAvailable: true`。

## 输出与下一阶段门槛

输出相机、光源/World 参数摘要、引擎/采样/色彩管理配置、作品图产物、`checks` 与 `blockers`（缺相机或光影未验证项记 `unknown`）。

| 指标 | 单位 | 来源与容差 | 证据 |
| --- | --- | --- | --- |
| 构图占屏率与取景准确性 | % / px | 主体占画面 55%–75%、无无意裁切 | 作品 `render` / `inspection_sheet` |
| 光影层次、色温与曝光 | 评审 / 像素范围 | 主暗对比清晰、无反光死白光洞/纯黑死块 | `MATERIAL` 与 `RENDERED` 渲染图 |
| 渲染资源与色彩一致性 | samples / ms / bytes | 不超工作区耗时预算，色彩空间无混用 | `blender_job` 回执与渲染元数据 |

如果成图发现刺眼光斑、主体过小或整体雾灰，直接调灯位/面积/背景强度或拉近相机重拍对比，不要跳过视觉检查直接交差。
