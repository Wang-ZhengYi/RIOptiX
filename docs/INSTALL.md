# RIOptiX 安装与兼容性

## 一键安装

从私有 GitHub 仓库的 Latest Release 下载并运行 `RIOptiX-Setup-<version>-x64.exe`（当前稳定版为 `1.8.2`）。安装器采用当前用户安装，不需要修改系统级 CUDA 环境变量，并会：

1. 检查 Windows 版本和 x64 架构；
2. 检测 NVIDIA GPU、驱动和 CUDA Driver API，并运行轻量 OptiX smoke test；
3. 自动生成 `%LOCALAPPDATA%\RIOptiX\hardware.json`；
4. 优先选择 OptiX，缺少 OptiX 运行时则选择 CUDA；
5. 安装应用本地 VC++ 运行库和 FFmpeg；
6. 创建开始菜单和可选桌面快捷方式。

运行渲染不需要 CUDA Toolkit 或 OptiX SDK。OptiX 运行时随 NVIDIA 显卡驱动提供；如果检测不到 `nvoptix.dll`，更新 NVIDIA Studio/Game Ready 驱动后重新运行“配置 RIOptiX 环境”快捷方式即可。

## 支持范围

- Windows 10 1809 或更高版本、Windows 11；
- 64 位操作系统；
- NVIDIA Maxwell 或更新架构；推荐 RTX 显卡以使用 OptiX；
- 视频渲染所需 FFmpeg 已内置；
- 粒子数据由用户选择，不包含在安装包中。

安装目录中的 `environment-report.txt` 记录硬件探测结果。安装程序不会静默下载或替换显卡驱动，避免错误驱动版本破坏现有 CUDA/创作环境。
