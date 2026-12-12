# 外置 AI 资产 Skill 安装与模型选配指南

本插件面向 Blender 提供场景控制、程序化造型、材质烘焙、结构验证与导出能力，本身**不打包任何大型神经网络权重**。如果你需要让 Agent 从参考图、原画三视图或真人动作视频出发制作高精度角色、Q 版/动物/兽人或带真实景深的场景，可以在本机额外安装仓库提供的基础可选 Skill 模板，按自身硬件选配云端生图模型与本地神经网络模型，将它们生成的标准中间资产交由本插件在 Blender 中接续精修。

---

## 一、为什么要加载这个可选 Skill

1. **绕开纯代码雕刻的上限**：LLM 直接编写 Blender Python 原语代码适合建筑、家具、机械等硬表面结构，以及眼睛虹膜/金属/布料等程序化着色器材质；但靠数学坐标从零捏写实五官、分离五指、发束、Q 版与动物极易停留在“积木/块面占位”阶段。
2. **补齐单图与视频的空间尺度和动作**：单凭纯文本大模型视觉估算，很难准确还原参考图里的景深距离、相机焦距、坐卧体态角和连续舞蹈关键帧。
3. **保持插件轻量与跨机便携**：将沉重的模型路径、多版本 CUDA/PyTorch 环境、显卡显存调度经验放进用户级 Skill，插件代码仓保持轻量零权重耦合；没有本地独显的用户仍可正常使用插件内置全部建模与测试能力。

---

## 二、为什么通常要同时配置“生图模型 + 本地神经网络”

两者解决的是流水线里**完全不同阶段的问题**，不能互相替代：

| 类别 | 扮演角色 | 能干什么 | 为什么少不了它 |
| --- | --- | --- | --- |
| **云端生图 / 改图模型**（如多模态生图/编辑模型） | 原画净化师 & 贴图重绘师 | 无损擦除原画参考线与标注、将单张原画扩写成一致的 `正 / 侧 / 背` 三视图、移除前景角色补齐被遮挡背景、渲染局部高清贴图参考 | 本地 3D 模型若吃进带参考线的图会建出穿模杂物；只给单张纯平涂 2D 原画极易压扁成“立牌/饼干” |
| **本地神经网络模型**（3D 生成 / 人体 / 深度 / 动捕） | 实体捏胚工坊 & 空间测量仪 | 从图片/三视图产出 `.glb` / `.obj` 三角网格、从单图算像素深度和内参、从图片/视频算 `SMPL-X / SMPL-H` 人体姿态与连续骨骼动作 `.npz` | 云端生图模型只产出 2D 像素图像，无法直接吐出可导入 Blender 的立体网格、骨骼旋转矩阵和度量深度 |

---

## 三、需要配置哪些模型（按硬件按需选配）

你不需要一次性下载全部模型，可根据本机显存和常做的题材按三档选配（各模型的上游许可协议请在使用前自行确认与申请）：

### 1. 模型清单与适用边界

| 用途分类 | 模型（上游仓库） | 擅长做什么 | 不适用边界 / 注意事项 |
| --- | --- | --- | --- |
| **多视图角色 / 动物 / 兽人白模** | [`tencent/Hunyuan3D-2mv`](https://huggingface.co/tencent/Hunyuan3D-2mv)（配 `Tencent-Hunyuan/Hunyuan3D-2`） | 吃正/侧/背三视图直接生成 360° 立体白模，**Q 版、动物、兽人效果尤其稳**，主流 12 GB 显卡约 6 GB 级显存即可流畅运行 | 只需下载单一变体中的一份 `.safetensors`（如 `hunyuan3d-dit-v2-mv/model.fp16.safetensors`），勿整仓冗余下载；手绘三视图若有视角微差，尾部可能轻微重影需进 Blender 微调 |
| **单图写实 3A / 手办风 + PBR 上色** | [`tencent/Hunyuan3D-2.1`](https://huggingface.co/tencent/Hunyuan3D-2.1)（`PaintPBR` 另需 [`facebook/dinov2-giant`](https://huggingface.co/facebook/dinov2-giant)） | 带立体光影线索的写实/手办风单图生成高精白模，并输出基础色/金属度/粗糙度三套 PBR 贴图 | 纯平涂 2D 黑线稿单图会扁成“立牌/饼干”，改走 `Hunyuan3D-2mv`；原图背景线条须先抠干净；`PaintPBR` 显存开销较大（12 GB 卡易触发共享内存溢出而变慢）且扩散分辨率有限 |
| **单图多部件拆分白模** | [`wgsxm/PartCrafter`](https://huggingface.co/wgsxm/PartCrafter) | 把角色或道具直接拆为头、发、躯干、配饰等多个独立 `.glb` 零件 | 仅产出几何白模（无贴图）；部分裙摆或足端细节需进 Blender 补修；建议以 `FP16` 加载避免占满显存 |
| **单图人体素体与体态** | `SMPLer-X`（配 `SMPL-X` 基础模板） | 对写实或正常比例二次元人物输出 10,475 顶点的标准人体素体与骨骼姿态参数 | **不适用 Q 版二头身与动物**；输入检测框须包住双脚；不负责长出盔甲与裙摆外轮廓 |
| **2D 人体骨架 / 部位分割 / 写实人脸** | `DWPose`、`Meta Sapiens`（Pose / Seg）、`MediaPipe Face Landmarker` | 提取全身与手指关键点、现代服饰部位遮罩及 478 点人脸与 52 项表情权重 | 全身大图模式下全身模型的脸部点位易略偏上，抓写实五官需单独裁切头部交给 `MediaPipe`；`Sapiens-Seg` 对盔甲和二次元泛化有限 |
| **真人动作 / 舞蹈视频动捕** | `FlowHMR`（配 `YOLO` + `Pi4` + `SAM-3D-Body` + `SMPL-H`） | 视频直接导出多帧连续 52 关节 `SMPL-H` 动作 `.npz` | 仅限人类动作视频；在 12 GB 显卡上建议先转成 `30fps` 并开启相机抽帧间隔与分块批处理 |
| **单图/多图场景深度、3DGS 与布局** | [`Ruicheng/MoGe-3`](https://huggingface.co/Ruicheng/MoGe-3)、[`apple/ml-sharp`](https://huggingface.co/apple/ml-sharp)、[`tencent/HY-WorldMirror-2.0`](https://huggingface.co/tencent/HY-WorldMirror-2.0)、`SpatialLM1.1` | 推断像素度量深度、相机内外参、3D 高斯点云 `.ply` 与室内结构化墙门窗布局 | `MoGe-3` 绝对米制尺度存在系统缩放偏差，用于物理放置时需结合参照物标定；`SpatialLM1.1` 要求点云为 `Z-up` 且偏向室内住宅尺度 |
| **抠图去底与动漫分层** | `BiRefNet`、[`shitagaki-lab/see-through`](https://github.com/shitagaki-lab/see-through) | `BiRefNet` 清除杂乱背景与参考线；`See-through` 将二次元单图拆为带深度的透明部件层 | 制作 3D 网格前先用去底抠净；制作 2.5D 纸片动画可用分层结果直接在 Blender 绑骨 |

### 2. 推荐分档配置建议

- **轻装云端档（无独立大模型显卡）**：不下载本地 3D 权重，仅接入云端生图/改图技能（准备正交三视图、去除遮挡背景、参考图高清重绘），直接搭配本插件程序化建模与材质能力使用。
- **主流单卡档（如 8–12 GB 独显）**：只装你最常做的题材主力——做 Q 版/动物/兽人优先装 **`Hunyuan3D-2mv`** + **`BiRefNet`**；做场景搭景加 **`MoGe-3`**；做真人写实人形按需补 **`SMPLer-X`** 或 **`FlowHMR`**。务必在配置中开启单卡串行约束。
- **完整工作站档**：按各自官方依赖拆成独立 Python/conda 环境（避免 PyTorch/CUDA/mmcv 版本互相打架），再通过用户级 Skill 的配置文件统一指向。

---

## 四、如何安装与改写为自己的用户级 Skill

本仓库中的模板目录位于 `optional-skills/ai-3d-assets/`，**不随已发布的插件包自动附带、也不会由插件运行时自动加载**。需要启用时按以下步骤安装到本机：

1. **复制模板到用户级 Skill 目录**
   将仓库中的 `optional-skills/ai-3d-assets/` 整个目录复制到你的 DeepSeekHarness 用户级技能目录（与你的云端生图技能同级），例如：
   - Windows：`%USERPROFILE%\.dsh\skills\ai-3d-assets-env\`
   - Linux / macOS：`~/.dsh/skills/ai-3d-assets-env/`
2. **创建本机连接与路径配置 `config.toml`**
   在复制好的用户级目录中，将 `config.example.toml` 复制并重命名为 `config.toml`，把里面的 `<CONDA_ENVS_DIR>`、`<ENGINES_ROOT>`、`<MODELS_ROOT>`、`<CACHE_ROOT>` 改写为**你本机实际存在的路径**：
   - 只装了一部分模型时，把未安装的段落留空或删去对应行即可，Agent 会按当前已配好的能力自动选路或回退。
   - 若系统盘空间紧张，务必把 `[runtime]` 中的 `hf_home` / `torch_home` 设在剩余空间充裕的磁盘。
3. **根据你的显卡与工作流微调 `SKILL.md`**：
   - 打开用户级目录下的 `SKILL.md`，确认默认分辨率、相机抽帧间隔（`--camera_interval`）、是否开启严格串行（`serial_gpu_only = true`）符合你的显卡显存；
   - 若你有自己的常用生图渠道或额外预处理脚本，直接补写进用户级 `SKILL.md` 的「云端生图协同」章节即可，**完全不需要修改插件仓库代码**。

---

## 五、标准前后端交接约定

无论前半段用的是云端模型还是本地神经网络，推荐始终遵守两条交接准则：
1. **入 Blender 前必须过一次正/侧/背三视角缩略图检查**：先在外部快速渲染生成白模的 `0° / 90° / 180°` 预览图，确认侧面不是扁平立牌、背景参考线没有粘成实体，再导进 Blender。
2. **通过工作区中间文件 + `asset_manifest.json` 移交**：`assets` 中使用 `kind` 区分 `mesh_asset`（`.glb`/`.obj`）、`human_rig_motion`（`.npz`）、`scene_spatial_ref`（深度与相机参数）或 `image_ref_layers`（三视图与透明分层图）。路径相对 manifest 所在目录，解析后必须仍在授权工作区；由 [Blender Agent 工具与内置 Workflow](blender-agent.md) 接续。

Agent 开始制作前应检测工作区 manifest，**逐张实际打开 `qa_preview` 复核**外部门禁；字段存在或生产者声称通过都不能代替看图。缺预览、打不开、侧面像立牌或残留参考线实体时停止导入并回交外部生产者。动作、深度和图层同样需检查其骨架关键帧/轨迹、深度锚点叠图或透明遮挡预览；未测记 `unknown`。

| 条目 | 当前接续算子与边界 |
| --- | --- |
| `mesh_asset` | `path`/`format` 经受控 import；`mesh_asset.normalize_external_mesh` 统一为 Z-up/−Y-forward 并保留多部件层级，`remesh_decimate`、`smart_uv_rebuild`、`bake_maps` 完成面数、UV 和高低模贴图。目标高度/距离使用世界米制；体素重建不保留旧 UV。 |
| `human_rig_motion` | `npz_path` 交给 `human_rig_motion.parse_smplh_npz`，再由 `build_armature_from_motion` 与 `align_mesh_to_rig` 构建动作、静止对齐和可选绑定；没有人体模型推理或自动 hand-PCA 展开。 |
| `scene_spatial_ref` | `depth_path`、`intrinsics_norm`（或 `intrinsics_norm_path`）、`anchors_path` 由宿主读取后，依次调用 `scene_spatial_ref.apply_intrinsics_to_camera`、`build_ground_from_depth`、`build_anchor_proxy_boxes`。先设置活动透视相机，再在其世界姿态下反投影；锚点本来就是源世界坐标，不再套相机变换。 |
| `image_ref_layers` | 将 `views` 和 RGBA `layers` 经 `loadAsset` 登记；已存在几何用 `mesh_asset.project_views_bake` 投影正/侧/背图片到 UV，检查覆盖率和接缝。分层图只作 2.5D 参考时不代表完整侧背几何。 |

标准动作 `.npz` 键为 `poses (F,J,3)`（局部 axis-angle，弧度）、`trans (F,3)`（源米制根平移）、`betas`、`fps`、`gender`。SMPL-H 使用官方 52 关节顺序，pelvis 为根，零基索引 `left_wrist=20`、`right_wrist=21`；22–36/37–51 分别为左右手，按 index/middle/pinky/ring/thumb 各三节排列。解析器规范输出 `poses`、`translations`、`jointNames` 等；`betas/gender` 不驱动体型生成，缺静止关节点会用近似偏移并警告，缺帧率兼容回退到 30 也必须复核来源。建骨时由源 Y-up 转到 Blender Z-up，`bone_scale` 同时作用骨长与根位移，播放 fps 不做时间重采样。

空间尺度唯一口径为 **`world = source × scale_factor`**，库内不自动推断或应用 `scale_note`。MoGe 约 `0.52×` 漂移须以已知尺寸标定：确认 source/truth 为 0.52 时显式传 `1 / 0.52`，反向漂移才传 0.52。倍率作用于深度、显式源相机位置、世界锚点中心/尺寸；地面反投影不再缩放已经标定的相机世界平移。归一化内参 K 不随世界倍率改变。

服装接续由 `cloth_collision` 建遮挡组、MASK 和 live 权重传递/修正平滑后，以求值世界网格做 `bvh_between_meshes`：贴身服装对 **MASK 隐去被遮挡皮肤后的未遮挡体表**要求 `intersectingPairs = 0`；单层水密整体壳的弯折穿深须 `<= 2.0 mm`；自由披风要求身体—披风 `intersectingPairs = 0` 且另测自身深穿插（`> 2.0 mm`）为 `0`，不把折痕微米级浅表接触当失败。该接口只测两个不同网格，负穿深是衣物顶点采样，不证明连续最深穿透，也不提供自碰撞检测；`tolerance_mm` 不膨胀 BVH，接口 `passed` 仍要求相交对为 0。完整参数化调用和分类型验收见内置 model-editing Workflow。
