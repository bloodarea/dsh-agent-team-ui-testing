# 安全载入图片与 HDRI

通过 `blender_project` 的 `loadAsset` 把工作区图片注册为 Blender Image 数据块，再由受限脚本或材质、灯光 op 引用。它沿用工程工具的目标与暂停守卫。入口见 [工具与参数](../tool-parameter-schemas.md#blender-参数参考)。

```json
{"action":"loadAsset","assetKind":"image","path":"assets/textures/albedo.png","colorspace":"sRGB","name":"tex_albedo"}
```

`assetKind` 必填，为 `image|hdri`；`path` 必填；`colorspace` 和 `name` 可选。色彩空间名称必须在当前 Blender OCIO 配置中可用。成功结果在 `data` 返回：

```text
{loaded, datablockName, width, height, channels, colorspace,
 sha256, bytes, sourceExt, assetKind}
```

检查 `loaded=true`、非空尺寸与通道、实际 `colorspace` 和源文件摘要，随后使用返回的 `datablockName`，不要猜测名称。`sourceExt` 含点号，例如 `.png`。

## 文件边界

路径必须处于当前工作区根内。Host 先解析工作区路径，内核还依据 Host 绑定的 `DSH_BLENDER_WORKSPACE_ROOT` 独立判定；不得以请求参数替换根目录。父级穿越、越界路径、符号链接或 junction 逃逸、缺失或非普通文件会被拒绝。

扩展名与文件魔数必须同时符合白名单：`.png/.jpg/.jpeg/.webp/.exr/.hdr`；单文件最多 **64 MiB**；`assetKind=hdri` 仅接受 `.exr/.hdr`。通过校验仍需 Blender 成功解码，注册不等于贴图已连接到材质。

| 内核错误 | 工具公开错误 |
| --- | --- |
| `ASSET_PATH_ESCAPE` | `FORBIDDEN` |
| `ASSET_TOO_LARGE` | `RESOURCE_LIMIT` |
| `ASSET_WORKSPACE_UNBOUND` | `CAPABILITY_UNAVAILABLE` |
| 其余资产校验错误（类型、魔数、色彩空间等） | `SCHEMA_INVALID` |

脚本侧继续禁止 `bpy.data.images.load`、任意文件路径与磁盘访问。以 `kit.material.from_image_texture(datablockName)`、`kit.material.pbr_pbr_maps(...)` 引用已注册图像；`light.ensure` 的 `lightType=HDRI` 使用 `hdriName=datablockName`。见 [kit 与 AST 沙箱](blender-runtime.md#dsh_blender_kit)。

## 验证

载入后用 `blender_scene_query(kind='nodes', ids=[...])` 检查 `imageDatablockName`、`imageExists` 与 Principled 连通；用 `blender_verify(kind='material')` 检查槽位和期望标量，再采集材质或渲染画面。工程保存和资产导出仍通过 `blender_project` 完成。参考图库的上传格式与配额独立于资源载入；[白盒分析](reference-analysis.md) 也有自己的解码边界。
