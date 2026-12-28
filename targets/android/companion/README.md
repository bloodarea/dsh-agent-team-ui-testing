# DSH Android Experiments

在 Android 7.0 或更新版本的设备上运行三个独立实验。`permission` 请求相机权限，系统对话框处理用户选择，实验组件不访问相机。`secure` 设置 Android `FLAG_SECURE`，可从外部用正常投屏或截图观察平台结果。`surface` 使用原生 `SurfaceView` 和 `SurfaceHolder.lockCanvas()` 自绘，提交的触摸手势会刷新图案中的计数。

## 构建

Windows 需要 Java 17 或更新版本的 JDK、Android SDK Platform 35 和 Build Tools 35.0.0。脚本从 `ANDROID_SDK_ROOT` 或 `ANDROID_HOME` 选择 SDK，从 `JAVA_HOME` 或当前 Java 安装中选择 JDK。也可使用 `-SdkRoot` 和 `-JdkRoot` 指定各自的安装目录。

```powershell
& ./targets/android/companion/build.ps1
```

脚本构建并验证 `companion.apk`，在忽略的 `.build` 目录保存本机调试签名密钥。不同密钥生成的 APK 不能直接覆盖已安装的 APK。任何设备上的卸载、重新安装或授权都由操作者决定。

## 设备实验

操作者选定已授权的设备后，可安装 APK 并启动一个实验。命令示例适用 Android 主用户。Host API 会查出设备当前 Android 用户并显式绑定同一用户执行。

```powershell
adb -s SERIAL install -r targets/android/companion/companion.apk
adb -s SERIAL shell am start -W --activity-new-task --activity-clear-task -n org.dsh.android.companion/.ExperimentActivity --es scenario surface
adb -s SERIAL shell content call --uri content://org.dsh.android.companion.bridge --method status
```

将 `surface` 替换为 `permission` 或 `secure` 可进入对应实验。用户可在设备上允许或拒绝权限。已授权时实验显示已有状态，Android 在连续拒绝后可能直接返回未授权。`permissionPending` 是 Activity 上的请求待决状态，判断系统对话框是否真正出现需要独立观察窗口或设备画面。

`status` 返回实验活动焦点、实际 Window flag、Surface 回调状态、权限状态、触摸计数及可用输入边界。`gestureBounds` 使用设备像素坐标，右、下边界不包含在区域内。退出实验可运行下列命令。

```powershell
adb -s SERIAL shell am force-stop org.dsh.android.companion
```

## 可选测试输入法

Android 系统设置中手动启用并选择 **DSH Experiment IME** 后，可对当前聚焦的目标应用编辑器执行中文输入、替换、清空和显式提交。桥接入口仅接受普通 ADB shell UID 2000，校验编辑器包名，不读取原文。请使用测试数据，结束时恢复原输入法。详见[手势与中文输入](../../../docs/android/gesture.md)。

## 可选无障碍助手

在设备的 Android 无障碍设置中，由用户主动启用 **DSH Experiment Gestures**。是否允许启用由 Android 和设备管理策略控制。服务仅在受控实验 Activity 持有焦点、实验区域可见、处于主显示器的单窗口模式时，接受 `secure` 或 `surface` 区域中的显式 tap / swipe。接口要求普通 ADB shell UID 2000，调用方不能指定应用、窗口或授权动作。

先通过 `status` 获取区域，再用区内的设备坐标替换 `X`、`Y`。Android 完成手势时会返回 `status=completed`，实验活动收到触摸后会更新计数。

```powershell
adb -s SERIAL shell content call --uri content://org.dsh.android.companion.bridge --method tap --extra x1:i:X --extra y1:i:Y
```

滑动使用 `--method swipe`，并追加 `--extra x2:i:X2 --extra y2:i:Y2 --extra durationMs:i:300`。时长范围为 50 至 1500 毫秒，起止坐标须不同，直线路径须在实验区域内。权限实验、其他应用和无焦点状态会拒绝手势。用户可在原 Android 设置中关闭服务。
