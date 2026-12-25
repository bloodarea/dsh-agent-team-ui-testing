# V9 internal research helpers（不随公开 tools/skills 发布）

这些模块原先堆在 `tools/blender/v9/`，但 `package.json` 的 `files` 包含整个
`tools/blender/`，会被误打包成公开工具能力，因此整体移到内部验收目录。

- 这里只有 V9 试验/内部研究辅助代码（拟合、重拓扑适配、评分、评审包、
  rig 研究、纹理统计等），**不是已注册的 Blender tool/op/Skill**。
- 公开运行时、schema、内置 `blender-director` Skill 不导入这里的任何模块；
  公开面只保留经过单独实现与验收的原生笔刷操作 `sculpt.stroke` /
  `paint.image_stroke` 及其 `native-editing` 参考说明。
- 其中部分路线（例如 R8-01 的融合壳换体/重拓扑尝试）没有通过最终验收；
  保留这些代码只作内部复现与取证，不能据此宣称公开能力。
- 内部脚本引用已改到本目录；不要把它们移回 `tools/` 或写进公开 Skill。
