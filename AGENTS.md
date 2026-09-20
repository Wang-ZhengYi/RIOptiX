# RIOptiX Codex 接手说明

本文件供在任何电脑上打开本仓库的 Codex/开发代理自动读取。开始修改前，必须依次阅读：

1. `docs/CODEX_HANDOFF_CN.md`：当前状态、产品约束和接手检查清单；
2. `docs/DEVELOPMENT_GUIDE_CN.md`：环境、构建、测试、打包和发布流程；
3. `docs/DEVELOPMENT_LOG_CN.md` 与 `CHANGELOG.md`：历史决策及版本变化。

## 当前基线

- 当前本地稳定发行版：`v1.8.3`；推送或创建 GitHub Release 前先确认远端权限与用户授权。
- 主分支：`main`；发行标签不可移动，后续功能使用新版本号。
- 目标平台：Windows 10/11 x64 + NVIDIA GPU。
- 正式视频后端：OptiX 优先，初始化或运行失败时在同一任务中回退 CUDA。
- 交互预览：原生 WGL/OpenGL GPU 实时预览；“渲染预览”才调用正式 OptiX/CUDA 单帧。

## 不得破坏的产品约束

- GUI 设置优先于 CSV；GUI 未修改的动态视觉参数继续随 CSV 时间插值。
- 启动时只要求粒子数据。CSV 和视频路径可在主界面选择，也允许为空；不要恢复硬编码默认数据路径。
- 只有用户选择并成功解析相机 CSV 后，才允许建立路径/halo 高采样区域；自由模式不得生成默认中心高采样球。
- 相机运动、静止预览使用相同几何与画质档，不要用移动模糊或低画质换取帧率。
- 鼠标、键盘和手柄的平移、升降、旋转、翻滚都以当前相机局部坐标系为参考。
- 全屏 HUD 连续调参时必须保持驻留，只更新行状态和值；不得反复隐藏、重建 WGL 表面或重复绘制备用 Canvas 菜单。
- 预览左下角不显示操作提示；右上角默认留空；左上角只显示当前 OptiX/CUDA、GPU/CPU REALTIME 和 FPS。
- CUDA 与 OptiX 必须保持参数语义和视觉算法一致；修改一个 GPU 内核时检查另一个内核。
- 不提交粒子数据、视频、图片缓存、SDK、工具链、构建产物、访问令牌、证书或本机绝对路径。

## 工作规则

- 先运行 `git status --short`，保留用户已有改动，不清理无关文件。
- 源码权威位置是 `app/`、`renderer/`、`config/`；禁止直接修补 `dist/`。
- 视觉修改至少检查近景 halo、绕转阶段和远景 cosmic web 三个位置。
- 修改 GUI/手柄时运行窗口级 GPU 集成测试；修改 OptiX 时运行 `dm_optix_smoke.exe`。
- 发行前同步更新 `VERSION`、`package.json`、`installer/RIOptiX.iss`、README 和 Changelog。
- 仅在全部相关测试通过后创建提交、标签和 GitHub Release；Release 附件至少包含安装包与 `RELEASE_SHA256.txt`。
- 默认用中文向项目所有者汇报，并清楚区分：实时 WGL 预览、OptiX/CUDA 单帧预览、正式视频渲染。

## 最低验证集

```powershell
node .\renderer\tests\verify_fixes.mjs
python .\renderer\tests\test_particle_cache_key.py
python .\renderer\tests\test_particle_import.py
python .\renderer\tests\test_realtime_preview.py
python .\renderer\tests\test_gpu_preview_smoke.py
python .\renderer\tests\test_gui_gpu_integration.py
```

打包和发布的完整命令见 `docs/DEVELOPMENT_GUIDE_CN.md`。
