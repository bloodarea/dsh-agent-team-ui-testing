# Blender 运行时配置

3D（`three-d`）目标的运行环境是 Blender。本文说明如何在 Linux、Windows、macOS 上安装和配置一个可被检测的 Blender 实例，以及怎样判断它的 GPU 路径是否真的可用。

Blender 基线由 [manifest](../../schemas/blender/manifest.v1.json) 声明，目标可用性以 `blender_capabilities` 的运行态诊断为准。安装说明不等同于平台就绪证明。

## 安装

Blender 官方发布版以归档形式提供，解压即用、不写系统目录、不需要 root。这是插件环境的推荐形态：路径可预测，版本可核对，卸载即删目录。

完整 Agent 工具支持要求 Blender 5.3 或更新版本，并以启动后的受控操作握手为准。Blender 4.5 LTS 可以在调试面板中进行视口操作。需要从面板连同 Agent 一起工作时，请从 [Blender 官方下载页](https://www.blender.org/download/) 选择与平台和架构匹配、达到基线的版本。

### Linux

将官方归档解压到 `~/opt`，运行解压目录中的 `blender --version`。插件可从 `PATH`、`~/.local/bin` 或 `~/opt/blender-*` 查找 Blender，也可在启动 DSH 前用 `DSH_UI_TESTING_BLENDER` 指定完整的可执行文件路径。Linux 上的 4.5 LTS 调试视口启动时使用 Vulkan，以便在 Xvfb 上采集原生窗口画面。

### Windows

两种安装形态都可用，发现方式不同：

| 形态 | 发现方式 |
| --- | --- |
| 官方安装包（`.msi`） | 读注册表 `Uninstall` 项的 `InstallLocation` |
| 便携归档（`.zip` 解压） | 放进 `PATH`，或用 `DSH_UI_TESTING_BLENDER` 指定 |

安装包版不需要把它加进 `PATH`：适配器先查注册表，从
`HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall`（含 `WOW6432Node`）与
`HKCU` 对应项里按 `DisplayName` 匹配 `Blender`，取 `InstallLocation` 拼出 `blender.exe`，
多个安装按 `DisplayVersion` 从新到旧取第一个。

便携版解压到固定位置（例如 `%LOCALAPPDATA%\Programs\blender-5.3`）后，要么把该目录加入 `PATH`，
要么用 `DSH_UI_TESTING_BLENDER` 指向 `blender.exe`。不要和 Microsoft Store 分发版混用。

Windows 使用系统自带的 Windows PowerShell 启动 Blender GUI。Host 为每次运行创建独立的 Win32 桌面，并从进程创建时就将 Blender 绑定到该桌面。调试实例使用 OpenGL，以避开 Blender 5.3 在独立桌面上初始化 Vulkan 时可能触发的 NVIDIA 驱动崩溃。Blender 的窗口在该桌面上保持可绘制，当前用户桌面不会出现 Blender 窗口、任务栏按钮或 Alt-Tab 条目，打开视口也不会抢走前台焦点。

隔离启动失败时，3D 面板显示 `BLENDER_DESKTOP_FAILED`。关闭运行实例会一并回收 Blender 及其子进程。

### macOS

打开 `.dmg`，把 `Blender.app` 拖到 `/Applications`。首次启动若被 Gatekeeper 拦截，在「系统设置 → 隐私与安全性」放行。Apple Silicon 用 arm64 归档，Intel Mac 用 x64 归档。

### 发行版包管理器不适合作为适配器环境

Debian/Ubuntu 源里的 `blender` 版本显著落后（Ubuntu 24.04 为 `4.0.2+dfsg-1ubuntu8`），且安装需要 root；这两个条件都不利于版本核对和可重复。Snap/Flatpak 同理：沙箱会改变文件系统可见范围，影响后续对资产与工程文件的访问。**需要固定版本时优先用官方归档。**

## 配置

### 无头与 GUI

Blender 工具与调试面板使用同一个 GUI 实例，在隔离显示环境中执行。无头命令适合独立检查安装和渲染引擎：

```sh
blender -b --factory-startup --python automation.py
```

- `-b` / `--background`：无头模式，不创建窗口。
- `--factory-startup`：忽略用户偏好与启动文件，让每次运行从同一状态开始。做自动化时应始终加上，否则结果会被用户的 `preferences` 和 `startup.blend` 影响。
- `--python`：执行给定脚本。参数顺序影响语义，把 `--render-output` 放在工程文件之前、`--render-frame` 放在之后。

需要人看着调参时再用 GUI，两者共用同一份偏好设置。

### 渲染引擎

| 引擎 | 依赖 | 用途 |
| --- | --- | --- |
| Cycles | CPU 或 GPU 计算后端（CUDA / OptiX / HIP / oneAPI / Metal） | 最终出图，质量优先 |
| EEVEE Next | OpenGL 4.3 或 Vulkan 1.2，且要求 SSBO 绑定数 ≥ 12 | 快速出图与视口 |
| Workbench | 同 EEVEE 的图形路径 | 建模过程预览 |

Cycles 不经过 GPU 光栅化管线，因此**在虚拟机和远程环境里通常是最稳的选择**：只要 CPU 可用就能出图。EEVEE 与 Workbench 的可用性取决于宿主显卡路径，见下一节。

### GPU 后端选择

```sh
blender --gpu-backend opengl    # Linux Xvfb 等需要 OpenGL 时显式指定（Blender 5.3 默认已改为 vulkan）
blender --gpu-backend vulkan
```

取值只有 `opengl` 与 `vulkan` 两个。其他写法（包括 `metal`、`none`）会报 `Unrecognized GPU backend`；该错误不会终止进程，脚本仍会继续执行，因此**不能靠退出码判断后端是否被接受**，必须检查 stderr。需要判断某个后端在某台机器上能不能用，读渲染器身份即可：

```sh
blender --factory-startup --python-expr "import gpu; print(gpu.platform.renderer_get())"
```

这行**必须在有显示会话的模式下运行**：`gpu` 模块的查询需要真实 GL 上下文，加 `-b` 会报 `SystemError: GPU functions for drawing are not available in background mode`。无显示会话时改用下面的 EGL 探测。

输出里出现 `llvmpipe` 表示软件光栅化，出现真实显卡厂商名表示硬件路径。

无显示会话（或不想启动 Blender）时，直接向 Mesa 的 EGL 取同一份读数：

```sh
python3 - <<'PY'
import ctypes, os
egl = ctypes.CDLL("libEGL.so.1"); gbm = ctypes.CDLL("libgbm.so.1")
gbm.gbm_create_device.restype = ctypes.c_void_p
gbm.gbm_create_device.argtypes = [ctypes.c_int]
fd = os.open("/dev/dri/renderD128", os.O_RDWR)
dev = gbm.gbm_create_device(fd)
egl.eglGetPlatformDisplay.restype = ctypes.c_void_p
egl.eglGetPlatformDisplay.argtypes = [ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
disp = egl.eglGetPlatformDisplay(0x31D7, ctypes.c_void_p(dev), None)  # EGL_PLATFORM_GBM_KHR
egl.eglInitialize.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
maj, mnr = ctypes.c_int(), ctypes.c_int()
egl.eglInitialize(disp, ctypes.byref(maj), ctypes.byref(mnr))
egl.eglBindAPI(0x30A2)                                                 # EGL_OPENGL_API
egl.eglChooseConfig.restype = ctypes.c_int
egl.eglChooseConfig.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
cfg = ctypes.c_void_p(); n = ctypes.c_int()
egl.eglChooseConfig(disp, (ctypes.c_int * 7)(0x3040, 0x0004, 0x3033, 0x0001, 0x3038, 0, 0), ctypes.byref(cfg), 1, ctypes.byref(n))
egl.eglCreateContext.restype = ctypes.c_void_p
egl.eglCreateContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
ctx = egl.eglCreateContext(disp, cfg, None, (ctypes.c_int * 3)(0x3098, 2, 0x3038))
egl.eglMakeCurrent.argtypes = [ctypes.c_void_p] * 4
egl.eglMakeCurrent(disp, None, None, ctx)
proc = egl.eglGetProcAddress
proc.restype = ctypes.c_void_p; proc.argtypes = [ctypes.c_char_p]
get_string = ctypes.CFUNCTYPE(ctypes.c_char_p, ctypes.c_uint)(proc(b"glGetString"))
get_int = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.POINTER(ctypes.c_int))(proc(b"glGetIntegerv"))
print("RENDERER:", get_string(0x1F01).decode())
value = ctypes.c_int(); get_int(0x90DC, ctypes.byref(value))
print("MAX_SSBO_BINDINGS:", value.value)
PY
```

这条探测不启动任何图形应用，直接读出渲染器名和 `MAX_SSBO_BINDINGS`。后一个数字就是判断 EEVEE 能否在机器上运行的依据：低于 12 时硬件路径不可用。

## 虚拟机与虚拟显卡

在虚拟机里装 Blender 是本环境最常见的失败来源，值得单独说明。

开启虚拟化平台的 3D 加速后，客户机拿到的是半虚拟化图形设备（VMware 为 `SVGA3D`，VirtualBox 为 `VMSVGA`），不是物理显卡。这类设备有固定的能力上限：**SVGA3D 的 SSBO 绑定点是 8**（`SVGA3D_MAX_UAVIEWS`），而 Blender 4.x 自 [commit dc8fd30a](https://projects.blender.org/blender/blender/commit/dc8fd30a) 起要求 ≥ 12。

后果是 Blender 判定平台不受支持：

```text
Warning: Unsupported platform as it supports max 8 SSBO binding locations
Warning: Could not find a matching GPU name. Things may not behave as expected.
Detected OpenGL configuration:
Vendor: VMware, Inc.
Renderer: SVGA3D; build: RELEASE;  LLVM;
```

GUI 下会弹出 `Blender - Platform Unsupported` 对话框（按钮为 `Find Latest Drivers` 与 `Continue Anyway`），该对话框是**模态**的，会阻塞 `--python` 脚本执行。无头模式下 EEVEE 与 Workbench 直接段错误退出，Cycles CPU 不受影响。

这台设备同时**不暴露任何 GPU 计算后端**：Cycles 的 CUDA、OptiX、HIP、oneAPI 设备列表全部为空。VMware Workstation 不支持 PCIe 直通，客户机看不到物理显卡；要拿到完整 GPU 只能改用裸机、ESXi 的 VMDirectPath I/O 或 KVM/VFIO 直通。

在虚拟机上出图的处理方式是把图形后端固定为软件光栅化，让 EEVEE 与 Workbench 回到可用状态：

```sh
LIBGL_ALWAYS_SOFTWARE=1 blender
```

这个变量只影响该进程，宿主的桌面合成等其他客户端不受影响。它恢复的是可用性，不是性能：软件光栅化的绝对速度低于真实显卡。

### Linux 上的验证方法

```sh
# 硬件路径是否启用：应无 "No 3D enabled"
journalctl -k -b | grep -i "No 3D enabled"

# X 服务器是否启用直接渲染
grep -E "Direct rendering|Gallium3D XA" ~/.local/share/xorg/Xorg.0.log

# 渲染器身份（需要显示会话，不能加 -b）
blender --factory-startup --python-expr "import gpu; print(gpu.platform.renderer_get())"
```

GL 版本能否达到 4.3 由三个条件共同决定：内核模块 `vmwgfx` ≥ 2.20、虚拟机硬件版本 ≥ 20、Mesa ≥ 22.0。三者满足时渲染器会报 `SVGA3D; build: RELEASE;` 与 `4.3 (Compatibility Profile)`，但 SSBO 上限仍是 8，因此**能创建 GL 上下文不等于 EEVEE 能用**。

## 验证

判断一份安装是否可用于自动化，逐项取证而不是猜测。第一项是版本，第二项是真实出图；渲染器身份另用上文的 EGL 探测或 GUI 模式读取，`gpu` 模块在无头模式下不可用。

```sh
# 1. 版本
blender --version

# 2. 真实出图（引擎可换 CYCLES / BLENDER_EEVEE_NEXT）
blender -b --factory-startup --python-expr "
import bpy
sc = bpy.context.scene
sc.render.engine = 'CYCLES'
sc.render.resolution_x, sc.render.resolution_y = 640, 360
sc.render.filepath = '/tmp/blender-check.png'
bpy.ops.render.render(write_still=True)
print('OK')
"
```

判读规则：

| 现象 | 结论 |
| --- | --- |
| 退出码 0 且写出了图片文件 | 引擎在该机器上可用 |
| 退出码 139 且日志含 `SSBO binding locations` | 图形路径能力不足，换 Cycles 或固定软件光栅化 |
| 退出码 0 但没有图片 | 输出路径未生效，检查 `filepath` 与参数顺序 |
| 日志出现 `Platform Unsupported` | 只影响 EEVEE/Workbench，Cycles 仍可测 |

Cycles 的 GPU 设备清单用同一个入口读：

```sh
blender -b --factory-startup --python-expr "
import bpy
prefs = bpy.context.preferences.addons['cycles'].preferences
for backend in ('CUDA', 'OPTIX', 'HIP', 'ONEAPI'):
    try:
        prefs.compute_device_type = backend
        prefs.get_devices()
        print(backend, [d.name for d in prefs.devices if d.type != 'CPU'])
    except Exception as exc:
        print(backend, 'unavailable', type(exc).__name__)
"
```

## 已知限制

- 虚拟机内 EEVEE 与 Workbench 受 SSBO 上限限制，无法通过客户机配置绕过。
- 无头模式不支持 `bpy.ops.render.opengl()`：它需要真实 GL 上下文，会报 `Cannot use OpenGL render in background mode`。
- 模态对话框会阻塞脚本，自动化场景必须避免触发平台不受支持判定，或使用 `LIBGL_ALWAYS_SOFTWARE=1` 规避。
- Workbench 只读取材质的视口颜色（材质的 `diffuse_color`），不计算 Principled BSDF。用 Workbench 预览材质颜色属预期行为差异，不是渲染缺陷。

## blender_capture inspection_sheet

`blender_capture` 的 `source=inspection_sheet` 会切换正面、侧面、顶面和透视等预设，采集后恢复调用前的工作区、视图和着色。工作区没有 `VIEW_3D`（典型为 `rendering`/`compositing`）时，默认返回 `CAPABILITY_UNAVAILABLE`，不伪造四视图；若传 `restoreWorkspaceOnCapture=true`，采集器会临时切到 `modeling`，确认得到可用 `VIEW_3D` 后采集，并在结束时恢复原工作区与视图。切换失败仍返回 `CAPABILITY_UNAVAILABLE`。

每个预设的 PNG 都会做 SHA-256 去重；任意重复帧都会以 `BLENDER_FRAME_FAILED` 拒绝合成，避免把同一画面拼成伪四视图。调用方应检查错误码与恢复后的 `blender_view` 读回，而不是仅凭产物存在判断采集成功。

## dsh_blender_kit

`dsh_blender_kit` 是在 `script.exec` 内复用建模、材质与质量检查方法的 Python 库。它提供 14 个公开子模块，函数返回真实 Blender 对象、数据块或可序列化检查结果；调用 kit 仍受脚本对象范围和预算约束。导入示例：

```python
import dsh_blender_kit as kit
body = kit.geo.make_box(size=(1, 0.5, 0.8), name="Body")
kit.qa.place_on(body, 0.0)
result = {"bbox": kit.qa.world_bbox(body), "grounded": kit.qa.check_grounded(body)}
```

| 子模块 | 用途与实际函数示例 |
| --- | --- |
| `geo` | 结构化几何：`make_box(size=(1,1,1), *, name="Box", location=(0,0,0), collection=None)`；`lathe_profile(points, segments=48, *, name="Lathe", cap_ends=True, location=(0,0,0), collection=None)`；`loft_sections(sections, *, name="Loft", cap_ends=True, location=(0,0,0), collection=None)`；`sweep_tube(points, radius=0.05, bevel=4, *, name="Tube", closed=False, collection=None)`；另有球、圆柱、圆环、倒角、布尔、镜像焊接 |
| `character` | 人物比例、对称、骨架与权重：`humanoid_blockout(height=1.75, proportions=None, *, name="Humanoid", collection=None)`；`build_organic_base(height=1.75, proportions=None, *, name="CharacterBody", collection=None, eye_offset_ratio=-0.15)` 生成闭合平滑解剖底模但不是动画就绪四边面，返回对象的 `kit.anchors` 含 22 个关节锚点及 `eye.L`/`eye.R`，并带 `kit.eye_radius`、`kit.eye_offset`、`kit.eye_offset_ratio`、`kit.eye_normals`；球心位于体表沿外向单位法线偏移 `eye_offset_ratio × radius` 的位置，`kit.eye_offset` 是有符号米值；参数接受 `[-0.5, 0.5]` 的有限值，默认 `−0.15`（略入体内；默认体高 1.75m、7.5 头身时为 −1.75mm），默认比例下约 1/4 球面外露。需要旧的外凸放置时显式传 `eye_offset_ratio=0.5`；眼锚点已含 offset，直接转换到世界空间放置推荐半径的球，不能再加一次，也不能额外外推 `0.5 × radius` 或扫描头部最低 Y；自定义半径时需重新推导有符号偏移，并匹配眼睑/皮肤形状；`create_garment_shell(body_obj, *, z_min=None, z_max=None, clearance=0.008, thickness=0.01, name="Garment")` 从求值人体生成带 SOLIDIFY 的开放服装壳，使用 `use_even_offset=False` 限制凹面厚度位移、锐角处可能略减薄，不覆盖指缝；另有 `symmetrize_mesh`、`create_rig_from_anchors`、`bind_automatic_weights_clean` |
| `material` | 程序化 PBR：`pbr_metal`、`pbr_wood`、`pbr_fabric`、`pbr_ceramic(name="Ceramic", base_color=(0.46,0.67,0.64), roughness=0.2, *, glaze=0.85, glaze_scale=7.0, micro_detail=0.12)`、`pbr_stone(name="Stone", base_color=(0.32,0.30,0.26), roughness=0.78, *, weathering=0.55, pore_scale=95.0, bump_strength=0.35)`、`pbr_glass`、`pbr_skin`、`pbr_painted`、`pbr_emissive`、`from_image_texture`；`.glb` 不能完整携带 fabric Sheen Weight 与 ceramic linked Coat lobe |
| `uv` | `ensure_uv_layer(obj, name="UVMap")`、`smart_uv_project(objs, angle_limit=66.0, island_margin=0.02)`、`pack_islands(objs, island_margin=0.02, *, rotate=True)`、`uv_stats(obj)`；后者返回 UV 层数、出界、估算覆盖率和零面积岛摘要；展开角度使用度，边距为比例 |
| `qa` | `world_bbox(obj)`、`place_on(obj, target_or_z=None, offset=0)`、`check_grounded(obj, z=0.0, tolerance=0.002)`、`overlaps(a, b, tolerance=0.0)`、`recalc_normals_outside(obj)`、`check_manifold(obj)`、`scene_stats(scene=None, *, evaluated=False)`、`check_external_images(obj)`、`check_connectivity(parts, links, tolerance=0.02)`；包围盒为空时不能推断尺寸或接地，装配缺界限证据不能假通过 |
| `gn` | `scatter_on_surface(base, instance_col, density, seed, align_normal)`、`grid_array(obj, counts, spacings)`、`curve_array(curve_obj, instance_obj, count)`；受控构建 Geometry Nodes 并校验 socket identifier；最多 **20,000** 实例，超限抛出 `INSTANCE_LIMIT_EXCEEDED` |
| `anim` | `set_pose_bone_rotation(armature, bone_name, euler_deg, frame)`、`keyframe_object_transform(obj, frame, location=None, rotation_euler=None)`、`create_turntable_camera(target_obj, radius, height, frames=120)`、`sample_pose_frames(frames)`；Pose 函数使用度，对象旋转遵循 Euler 弧度；采样后恢复原帧 |
| `physics` | `setup_rigid_body(obj, body_type='PASSIVE', shape='CONVEX_HULL', mass=1.0)`、`setup_cloth_with_pin(obj, pin_group, stiffness)`、`step_simulation_bounded(start_frame, end_frame, max_ms=10000)`；最多推进 **250 帧 / 10,000 ms**，返回实际 `frames`、`truncated`、`truncationReason` 与 `elapsedMs`；不烘焙磁盘缓存 |
| `physics.create_cape` | `create_cape(body_obj, *, shoulder_width=None, length=None, thickness=0.006, softness=0.65, mass=0.35, columns=17, rows=41, settle_frames=24, max_ms=10_000, clearance=0.004, name='Cape')` 返回独立 MESH 披风，顶行 `PIN_Collar` 钉住，推进模拟后保留 CLOTH/SOLIDIFY，已有 Rig 在 CLOTH 前复用；输入为 Object 模式单个网格。距离为世界米，`shoulder_width` 实际为半宽（省略取肩锚点间距或身体宽度 × 0.72），长度省略取身体高度 × 0.46；`softness` 为 `[0,1]`，`mass` 为正 kg，网格各向至少 3、乘积 ≤20,000。默认厚度为 6mm，SOLIDIFY 固定 `use_even_offset=False`；pin 权重按 `1 / 0.75 / 0.5 / 0.25` 渐变释放（小网格保留自由下摆），随后三行额外未 pin 的行贴合背部并平滑过渡到自由面。默认 41 行在过渡区集中采样，固定列相位褶皱提供纵向静止引导，拟合间隙包含半个 SOLIDIFY 厚度。这些几何与求解器设置不保证视觉效果或零相交；真实 BVH 相交对数，以及横向卷边、中央暗缝是否消失，尚未在真机验证。需要零相交时自行调整或重建肩部过渡拓扑，配置 pin 与身体碰撞后做布料模拟，对 Rest 和目标动作帧逐帧以世界空间求值后 BVH + signed distance 复验并检查渲染；详见[披风参数与边界](blender-agent.md#自由垂坠披风physicscreate_cape)。 |
| `texture` | `bake_procedural_pbr(obj, size=1024, channels=('BASE_COLOR','ROUGHNESS','NORMAL'))`；尺寸 16–8192，按请求烘焙三通道到内存 packed Image 并重接对应 Principled 输入，不写磁盘；未请求的 lobe 保留，跨 `.glb` 仍有 Sheen/linked Coat 表达损失，资产输出仍经工程工具 |
| `lookdev` | `frame_camera(targets, *, azimuth_deg=35.0, elevation_deg=22.0, fill_ratio=0.65, lens=50.0, name='LookdevCamera')` 按世界 AABB 对准并集目标；`setup_lighting(targets, *, mood='studio', key_energy=None, environment_strength=0.6)` 复用 Key/Fill/Rim AREA 灯并按尺度布局；`clean_world_bg(color=(0.14,0.14,0.16), strength=0.6)` 设置 `V7LookdevWorld`。相机填充比例、仰角、灯光 mood 和颜色/能量均做有限值校验，目标必须有正尺寸包围盒。 |
| `mesh_asset` | 外部网格的 `normalize_external_mesh`、`remesh_decimate`、`smart_uv_rebuild`、`bake_maps`、`project_views_bake`；保留多部件父子层级，UV/烘焙仍需按返回 warnings 和实际贴图复核 |
| `human_rig_motion` | `parse_smplh_npz`、`build_armature_from_motion`、`align_mesh_to_rig`；SMPL-H 52 关节动作接续，不含模型权重或 betas/gender 人体推理 |
| `scene_spatial_ref` | `apply_intrinsics_to_camera`、`build_ground_from_depth`、`build_anchor_proxy_boxes`；归一化内参、深度与世界锚点，`world = source × scale_factor`，不自动猜测 MoGe 倍率 |
| `cloth_collision` | `build_occluded_vertex_group`、`apply_mask_modifier`、`transfer_weights_corrective_smooth`、`bvh_between_meshes`；遮罩、权重传递及求值后双网格 BVH/signed distance，自碰撞须另测 |

接续已有外部资产前先复核工作区 manifest 的 `qa_preview`、尺度与实际导入结果；参数示例在内置 model-editing Workflow。已有常驻 Blender 实例需启动新实例才会导入这些模块，手册文本更新本身无需重启。

`physics.step_simulation_bounded` 在帧间检查软超时，单次 Blender 求值不能被立即打断；实际耗时可能越过截止点，须以返回帧列表和截断原因判断覆盖范围。`character.humanoid_blockout` 仅提供比例白模，应继续完成细化、拓扑和绑定，不能直接当作人物成品。`anim.sample_pose_frames` 最多接受 1000 个帧，转台相机帧数为 2–10000；工具侧动画查询另有 32 帧入口上限。

`create_garment_shell` 在 SOLIDIFY 前保留边界边且不覆盖指缝，读取原始网格做 `verify(topology)` 可能得到 `fail`；这是开放壳的几何语义。`pbr_glass` 在 EEVEE 只设置材质透射，场景级 raytracing 必须由调用方开启。新增 kit 模块随 Blender 内核启动时导入一次，已运行的常驻实例不会自动看到新函数，需启动新实例后再验证。
`geo.sweep_tube` 返回可编辑 Curve，其余具体类型以函数返回为准。`qa.overlaps` 检查世界 AABB 的正体积重叠，不是精确曲面相交。材质的实际观感取决于视口着色与渲染引擎，应结合渲染产物验证。

### 人物基座与衣壳的几何边界

`build_organic_base` 提供 `eye.L` / `eye.R` 眼锚点、推荐半径及与闭合本体连通的眼睑环，默认负偏移让球心略入体内、眼球部分嵌入眼窝。基座仍缺充分的眉弓、鼻翼、颧骨和口周塑形；若要自然人眼观感，需继续完成面部整体雕塑或换用带面部细节的模型，单独调整球心深度不能补足完整面部结构。

`create_garment_shell` 在静止姿态下按 `clearance` 正确外扩，但**不保证姿态变形后的衣壳跟随**。静止姿态下，`.004/.008/.012/.016/.024m` 五档净空的对照样例均为 0 相交，最小有符号间隙为 +3.78～+11.44mm；这些结果不能推导为动作帧安全。抬臂、屈肘、大幅前屈时，腋下等凹面折叠区的外扩壳会跨入被压缩凹面的对侧分支，出现衣壳穿入身体。当前无参数可消除此问题；单纯增大 `clearance` 无效，12→30mm 的对照中最深穿透反而达到 −28.86mm。若需动作帧安全，需调用方自行处理，例如加碰撞约束、按目标姿态烘焙修形，或改用布料模拟。

验证衣壳时，对静止姿态与目标动作帧分别获取世界空间求值后网格，用 **BVH 求交 + signed distance（有符号距离）** 检查相交与穿透深度。不要只靠渲染图：不透明表面看不出内部相交；`qa.overlaps` 的世界 AABB 检查也不能替代精确曲面量测。

## script.exec 与 AST 沙箱

通过 `blender_scene_apply` 提交 `opId=script.exec`，`args.code` 为受限 Python，`params` 注入业务参数。脚本可访问 `bpy`、`bmesh`、`mathutils` 和 kit，执行器返回创建/修改/删除对象、包围盒变化、三角面数、检查点和耗时。脚本局部变量不是工具返回值。`allowUnmanaged` 默认 `false`；修改已有外部对象须明确开启，并用 `targetObjects` 约束预期对象。新建对象会纳入运行时的稳定身份与变更记录。

| 边界 | 规则 |
| --- | --- |
| import 白名单 | `bpy`、`bmesh`、`mathutils`、`math`、`random`、`statistics`、`itertools`、`functools`、`collections`、`dsh_blender_kit` 及其 `geo`/`character`/`material`/`uv`/`qa`/`gn`/`anim`/`physics`/`texture`/`lookdev`/`mesh_asset`/`human_rig_motion`/`scene_spatial_ref`/`cloth_collision`；拒绝相对、星号和私有 import |
| 允许语法 | 普通表达式、赋值、容器、切片、推导式、循环、条件、函数、lambda、异常处理和上下文管理；未列入 AST 白名单的语法被拒绝 |
| 执行与反射 | 禁止 `exec`、`eval`、`compile`、`__import__`、反射 helper、双下划线名称和私有属性；取别名也不能获得禁用能力 |
| 文件与进程 | 禁止任意文件、网络、进程访问与 Blender 文件读写入口；保存、打开、导入、导出和渲染输出通过受控工具完成 |
| 持久执行入口 | 禁止插件安装/启用、Python 控制台、驱动表达式、handlers、timers、注册类等入口 |
| undo 历史 | 脚本不能使用 `undo`、`redo`、`undo_push`、`undo_history`、`undo_redo`，也不能读写 `use_global_undo`、`undo_steps`、`undo_memory_limit`；检查点与回滚由 `blender_control` 管理 |

AST 检查在编译执行前进行，但它不是独立的操作系统进程隔离。成功准入不证明脚本结果正确，仍需检查变更集、求值后几何与视觉证据。原生 Blender 运算期间无法保证在任意时刻立即抢占，超时后应核对回滚结果和当前场景。

### 三角面与超时预算

`args.limits` 可指定 `maxTriangles` 与 `timeoutMs`；默认分别为 **2,000,000** 和 **30,000 ms**。内核接受三角面预算 1–100,000,000、脚本超时 1–3,600,000 ms；工具 Schema 还会施加入口限额，实际调用须同时满足两层约束与能力诊断。外层工具超时与脚本预算分别计量。

预算按全场景求值后三角面计算，包含修改器的实际几何效果；高膨胀修改器栈还会在求值前检查估算值。超时、超预算、越出 `targetObjects` 或未经允许修改非托管对象会拒绝结果并要求回滚。不要只读取原网格面数来判断预算。

## checkpoint 与 rollback

`blender_control` 的 `checkpoint` 在共享实例中创建带 `checkpointId` 的场景恢复点；`label` 可说明用途。执行脚本或操作批次前也会创建恢复点。运行时最多保留最近 **10** 个检查点；它们依赖当前实例的 undo 历史，不能替代磁盘 `.blend` 保存，也不能跨实例重启使用。

`rollback` 指定 `checkpointId`，省略时选择最近保留点。恢复会核对场景标记和内容摘要，成功返回 `restored=true`，目标点之后的检查点失效。找不到保留点返回 `CHECKPOINT_NOT_FOUND`；undo 无法恢复目标内容返回 `ROLLBACK_FAILED`。回滚后应重新查询场景、目标身份与视图。

`rollbackOnError` 默认 `true`。即使显式关闭，非托管写入、目标越界、预算和超时违规仍触发恢复；普通脚本异常是否恢复按该参数处理。恢复失败或响应效果未知时，不能声称已回到原状态，应先读回并核对工程。暂停期间允许读取状态，恢复点创建和回滚等变更受暂停守卫约束。

## 平台就绪判断

Linux 的共享 GUI 依赖 Xvfb，Windows 依赖独立 Win32 桌面与 Windows PowerShell。macOS 的安装步骤用于准备 Blender，是否能用于共享面板仍以目标环境能力诊断为准。运行 `blender --version` 只证明可执行文件可调用；真实 PNG、渲染器身份、命令握手和同屏读回分别证明相应能力。

Blender 5.3 需要 OpenGL 时显式使用 `--gpu-backend opengl`。Windows 的独立桌面不改变采集来源：Agent、面板与场景命令仍使用同一实例。
