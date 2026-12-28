# 雾海归航 · Unity 资源实验

Unity 工程位于 `tests/unity-lab`，包名 `lab.offline.fogunity`。与 [Native 版](integrity-lab.md)并存，使用独立的离线存档。三个航区由一个启动场景管理。文字冒险在战斗、船舱和航行之间切换资源组合，支持素材检查和故障对照。开发版接入[应用测试 SDK](app-sdk.md)，只供调试设备使用。

保持应用在前台，在仓库根目录执行 `python -B tests/android-lab/check_device.py --serial emulator-5554 unity`，按需用 `--adb` 指定程序路径。全量载入后将 `unity` 换成 `all`，卸载完成后换成 `empty`。脚本使用同批构建清单核对摘要、驻留组、直接依赖和记录数量。`runtime` 提供只读航程状态，`resource` 提供驻留目录和事件。场景的 `available` 表示已核对路径，进入展厅实际加载后才为 `loaded`。包文件大小与运行时对象占用不可相加。

## 工具裁判

主界面右上角打开「工具裁判」，选择本机项并开始核验。`android_input` 需命中指定区域，`android_runtime` 和 `android_resource` 需在倒计时内分别请求状态和目录。客户端将实际回调与游戏读数、构建清单对照。仅打开页面、游戏自行加载资源不会通过。使用「导出 JSON」保存本轮到应用外部文件目录的 `jury-unity.json`，下一次导出会覆盖它。工具来源另核对调用记录，详见[双端清单校验](integrity-lab.md#工具裁判)。

「完整性」页可逐项检查或运行「七项双对照」。正常与异常样本均在隔离数据上运行，不改变航程。结果随本轮导出，复核方式见[七项完整性裁判](integrity-lab.md#七项完整性裁判)。

## 构建

使用激活的 Unity 2022.3.62f1 和 Android Build Support。完整 APK 还需 Android SDK、NDK r23b 与 OpenJDK 11。关闭已打开本工程的编辑器，在项目套件根目录运行以下命令。编辑器未装在默认目录时用 `-Editor` 指定 Unity.exe。

```powershell
./tests/unity-lab/build.ps1 -BundlesOnly
./tests/unity-lab/build.ps1
```

第一条只生成 Android 资源，第二条重新生成资源并构建 IL2CPP ARM64 和 ARMv7 的 `tests/unity-lab/Build/FogUnity.apk`。编辑器菜单 `Fog Voyage` 也可触发构建。生成的素材位于 `Assets/FogGenerated`，构建时会重新生成，请勿在该目录手工维护资产。

## 资源对照

`Build/Android/truth.json` 记录 21 个 Android 包的大小、SHA-256、直接依赖和资源元数据。纹理和同路径的 Sprite 分别计数。UI 图集中的精灵按 Sprite 计，原图不作为独立纹理加载。对比时保留同一次构建的清单。

| 分组 | 检查内容 |
|---|---|
| common、characters、equipment、maps、audio、config | 共享材质、2D 角色与装备、地图、钟声、剧情配置 |
| characters_3d、animations | 潜水员蒙皮网格、骨骼、五个动作和控制器 |
| equipment_3d、environment、effects、scenes | 武器、宝箱、港口模型、粒子预制体和独立场景 |
| textures、materials | ETC2、ASTC、RGB24、RGBA32 纹理、着色器和材质 |
| audio_bgm、audio_sfx、audio_voice | 立体声配乐、环境与战斗音效、中文合成语音，编码字段来自导入设置 |
| ui、fonts、video、data | 图集、Lora 字体与许可、无声灯塔短片、文本与 JSON |

在「资源 → 展厅」中用「下一类」切换资源组，「切换样本」依次查看动作、模型和音效。场景在展厅中附加加载，退出时卸载。预览请求记录只表示已发起，画面、声音和设备解码效果需另行确认。

编辑器构建时按依赖顺序加载 Android 实包五轮，核对名称和类型、部分元数据及预制体实例，场景核对路径。每轮逆序卸载，结果写入 `Build/editor-check.json`。`Build/Samples` 单独提供同组三张航图的 LZ4、LZMA 和无压缩包，放在套件中供离线对照。执行 `python -B tests/unity-lab/verify_build.py` 检查压缩块、APK 资源一致性和四种异常副本。该脚本针对本工程的 UnityFS 版本和布局。

1. 在资源页依次执行「全量载入」「卸载并回收」「卸载后重载」，查看当前驻留名称。
   2. 执行「缺失样本」和「损坏样本」。前者读取保留的不存在路径，后者在加载前比较截断样本与正常包的摘要。做完后**不要重启应用**，直接进入下一步。
   3. 点击一次「循环 5 轮」，结束后「导出 JSON 记录」。报告路径在页面上显示。复核要求同一份报告中同时存在缺失/损坏事件与五轮循环：如果为开启新一批记录而重启应用，必须在重启后先重新执行第 2 步的两类样本，再做五轮并导出；否则 `review.py` 会把缺少 `missing`/`corrupt` 判为 `INCONCLUSIVE`。

```powershell
adb pull /sdcard/Android/data/lab.offline.fogunity/files/voyage-report.json .
python -B tests/unity-lab/review.py tests/unity-lab/Build/Android/truth.json voyage-report.json
```

复核程序用清单摘要匹配版本，检查五轮中各包摘要、资源项、依赖、加载与卸载快照以及异常对照。退出码 0 表示本次记录通过，1 表示存在失败项，2 表示证据不全或版本不符。应用记录来自自身，不能证明外部工具已经独立解析资源。卸载后的分配量受缓存、引擎及垃圾回收影响，不能据此单独判定泄漏。
