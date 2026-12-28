# 游戏与应用资源目录

先用 `android_runtime_capabilities` 验证前台自建应用的 `packageName`、适配器和声明字段。`android_resource` 用同一包名 `catalog` 查类型，`list` 或 `query` 缩小到场景、资源包或资源类型，`detail` 和 `dependencies` 核实对象标识、依赖和所有者。重名时按实例 ID 区分。

根据实际字段区分纹理、模型、材质、着色器、音频、预制体、场景与包。记录异步句柄、进度、引用数、缓存策略和 CPU、GPU 占用。共享纹理或缓冲区按底层标识去重，不以文件大小推算显存。仅对有权查看的资源使用 `preview` 和元数据 `export`。接着按 [生命周期](resource-lifecycle.md) 核查。
