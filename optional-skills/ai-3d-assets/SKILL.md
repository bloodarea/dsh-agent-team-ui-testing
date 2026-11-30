---
name: ai-3d-assets-env
description: >-
  外置 AI 3D 与人体资产制备及 Blender 交接工作流：在进入 Blender 建模与装配前，按角色、Q版、
  动物/兽人、场景空间或视频动捕类型协调云端生图模型与本地神经网络模型生成标准中间资产
  （.glb / .ply / .npz / RGBA.png / 深度JSON），完成三视角门禁后再通过标准 Schema 移交
  Blender 插件接续精修。安装后通过同目录 config.toml 绑定本机模型与运行环境路径。
whenToUse: >-
  需要在进入 Blender 前通过云端生图或本地 3D/Human AI 模型生成角色底模、人体素体、
  视频动捕动作、场景深度/点云/3DGS/布局或分层参考图时加载。
---

# 外置 AI 3D / 人体资产制备与交接规范

本技能用于衔接**“前半段外置 AI 预资产生产”**与**“后半段 Blender 插件精修装配”**。所有本地环境、推理引擎与模型权重路径均由同目录 `config.toml`（参考 `config.example.toml`）集中管理，推理过程一律以独立 CLI 子进程按需启动、完成后立即退出释放显存，再通过工作区中的标准清单移交 Blender。

---

## 一、运行约束与资源管理

1. **消费级单卡串行原则（如 12 GB VRAM）**：同一时间仅运行 1 个重型 GPU 推理进程，避免同时拉起多个扩散/视觉模型或与 Blender 渲染并发抢占显存。
2. **内存与缓存控制**：
   - 大权重（`>4 GB`）加载建议使用内存映射（`mmap`）与 `FP16` 分模块入显存，避免整包 `FP32` 实例化引起主机内存交换卡顿。
   - 将 `HF_HOME`、`TORCH_HOME` 等模型缓存目录指向容量充足的磁盘分区。
   - 调用项目内 Python 工具或单测时使用 `-B`（`PYTHONDONTWRITEBYTECODE=1`）。

---

## 二、任务路由与模型选型

| 任务类型 | 推荐前端流水线 | 适用范围与注意事项 |
| --- | --- | --- |
| **Q 版人物 / 动物 / 兽人 / 非成人比例白模** | 云端改图补正/左/背三视图 → **`Hunyuan3D-2mv`**（可选接 `PaintPBR` 上色） | 必须提供透视一致的多视角去底图（`front`/`left`/`back`）；禁套成人人体模板；禁将纯平涂 2D 线稿单图直喂单视角 3D 模型 |
| **需分部位独立编辑的角色 / 道具** | 去底透明图 → **`PartCrafter`** | 输出多个按部件分离的 `.glb` 白模（如头、发、躯干、配饰），无原生贴图，适合进 Blender 补全细节与投射上色 |
| **带立体光影的写实 / 手办风单图角色或道具** | `BiRefNet` 或云端清除参考线 → **`Hunyuan3D-2.1`**（Shape + PaintPBR，依赖 `dinov2-giant`） | 送入前务必清除背景参考线与文字标尺；端到端扩散贴图分辨相对有限且常前置减面，近景角色建议保留高精度白模进 Blender 重拓扑并相机投射贴图 |
| **写实 / 正常比例二次元体态与可动素体** | `DWPose` / `Sapiens-Pose`（全身）+ 裁切头部 → **`MediaPipe Face Landmarker`**（写实面部）+ **`SMPLer-X`**（配合 `SMPL-X`） | 全身大图下通用姿态模型的脸部点位易偏上，写实五官应单独裁头给专门人脸模型；输入检测框须完整覆盖双脚与手指 |
| **现代日常着装真人部位分割** | **`Sapiens-Seg-1B`** | 对头发、面部、裸露手部与现代服饰稳定；对金属盔甲、夸张长裙及二次元画风泛化有限 |
| **真人舞蹈 / 运动视频 → 3D 动作** | 裁为 `30fps` 清晰竖/横屏片段 → **`FlowHMR`**（配合 `YOLO` + `Pi4` + `SAM-3D-Body` + `SMPL-H`） | 输出 `SMPL-H` 52 关节旋转 `.npz`；12 GB 显存下可通过帧间隔抽样相机（如 `--camera_interval 5`）与分块批大小（`--sam_chunk_size 8`）稳定跑通 |
| **单图场景度量深度与相机内参** | （可选云端移除遮挡角色补齐背景）→ **`MoGe-3`** | 输出深度图、点图与归一化内参；若需真实物理绝对尺度，应结合参照物对预测尺度做二次标定 |
| **单图度量 3D 高斯（3DGS）** | **`SHARP`** | 输出度量尺度 `.ply` 供新视角渲染与视觉参照 |
| **多视角图像 / 视频场景重建与相机** | **`HY-WorldMirror-2.0`**（或 **`Pi4`**） | 输出点云、深度、法线、3DGS 与 `camera-to-world (c2w)` 外参 |
| **点云 → 结构化三维房间布局** | Z-up 点云 → **`SpatialLM1.1`** | 点云输入须预先转为 **Z 轴朝上**；模型偏向住宅室内尺度 |
| **原画背景清理 / 动漫透明部件分层** | **`BiRefNet`**（纯 Alpha 去底） / **`See-through`**（透明图层 + 深度） | 分别负责生成前净化底图与 2.5D 分层纸片绑定输入 |

---

## 三、安装与本机配置读取步骤

1. 将本目录拷贝至用户级技能目录（例如 `~/.dsh/skills/ai-3d-assets-env/`）。
2. 复制同目录 `config.example.toml` 为 `config.toml`，按本机实际情况填写已经安装的 Python/conda 路径、推理引擎目录与本地已下载的模型目录（未安装的模型可留空跳过，对应路由自动回退至云端生图或基础 Blender 流程）。
3. 调用具体推理脚本前先检查 `config.toml` 中目标条目是否存在，再以对应环境的 Python（加 `-B`）执行。

---

## 四、云端生图与改图协同步骤

当原始参考图不满足“无杂质、带立体线索、多视角对齐”条件时，先由云端多模态图像模型预处理：
1. **擦除四视图参考横线与文字标尺**：防止生成实体穿模杂物。
2. **单图生成正交三视图**：将单一角度原画扩写成一致的 `front` / `left` / `back` 视图送给 `Hunyuan3D-2mv`。
3. **人物/场景解耦**：将大场景中坐卧或站立的前景角色擦除并补全背后景物，再分别重建场景与角色。
4. **高清局部重绘**：基于 Blender 白模渲染视角重绘面部与服饰纹样，在 Blender 内相机投射烘焙。

---

## 五、入 Blender 前三视角门禁（必做）

任何前端 3D 模型生成完成后，须先渲染一张**全量三角面、开启背面剔除的 `0°（正）/ 90°（侧）/ 180°（背）` 预览图**核验过关后再移交 Blender：
- **90° 侧视图呈扁平薄板或楔形立牌** → 放弃单图重建，改走多视角（`Hunyuan3D-2mv`）或分件（`PartCrafter`）。
- **存在原画背景线条黏连穿模** → 退回重做去背景后重新生成。
- **双脚/头部裁断或多视图尾部严重重影** → 修正检测框或调整三视图输入后重生成。

---

## 六、标准交接 Schema（`asset_manifest.json`）

将前端生成的中间文件与 `asset_manifest.json` 一并写入当前任务工作区目录，交由 Blender 插件读取并执行导入归零点、Z-up 统一、重拓扑/遮挡隐藏、骨架动作挂载、相机深度对齐、程序化材质替换与烘焙导出：

```json
{
  "schema_version": "1.0",
  "task_id": "<task-identifier>",
  "assets": [
    {
      "kind": "mesh_asset",
      "source_model": "<producer-name>",
      "files": ["model.glb"],
      "is_multipart": false,
      "up_axis": "Y",
      "target_height_m": 1.6,
      "qa_preview": "model_0_90_180.png"
    },
    {
      "kind": "human_rig_motion",
      "source_model": "<producer-name>",
      "format": "smplh",
      "npz_path": "motion.npz",
      "fps": 30,
      "num_frames": 150
    },
    {
      "kind": "scene_spatial_ref",
      "source_model": "<producer-name>",
      "depth_npy": "depth.npy",
      "intrinsics_norm": [[0.9, 0.0, 0.5], [0.0, 1.6, 0.5], [0.0, 0.0, 1.0]],
      "anchors_json": "spatial_anchors.json"
    },
    {
      "kind": "image_ref_layers",
      "source_model": "<producer-name>",
      "views": {"front": "front.png", "left": "left.png", "back": "back.png"}
    }
  ]
}
```
