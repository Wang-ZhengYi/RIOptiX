# RIOptiX

RIOptiX 是面向暗物质大尺度结构的 Windows CUDA/OptiX 桌面渲染器。它提供中文/英文科技风格 GUI、Blender 式交互相机、Xbox 手柄控制、CSV 路径录制、路径感知 LOD、HDR10 视频、轻量实时预览，以及 OptiX 失败时的 CUDA 回退。

本仓库是从 `Roaming_the_inifinite` 拆分出的独立私有项目；GUI、原生渲染后端、安装器、测试和默认预设均在本仓库内维护，不依赖原综合项目的目录结构。

## 快速使用

发布版用户直接运行 `RIOptiX-Setup-<version>-x64.exe`。安装器会检测 Windows 架构、NVIDIA GPU、CUDA Driver API 和真实 OptiX smoke test，并自动选择 OptiX 或 CUDA。Python、CUDA Toolkit、OptiX SDK、FFmpeg 与 VC++ 环境无需由最终用户手工配置。

粒子数据不打入仓库或安装包。每次启动只要求选择粒子数据，也可以从最近使用的数据中恢复；进入主界面后仍可自由选择 CSV 和视频路径。视频默认保存到用户“视频/RIOptiX_videos”目录，并按 `年_月_日_时_分.mp4`（例如 `2026_09_01_10_00.mp4`）命名。自由操作和预设路径不需要相机 CSV，只有“关键帧文件”模式要求 CSV。

粒子数据支持 RIOptiX `BIN`、HDF5/H5、FIT/FITS、CSV/TSV、DAT 和 TXT。表格必须从表头识别出 X/Y/Z（兼容 `x`、`pos_x`、`position_x`、`coord_x` 等常见名称）；密度可使用 `rho`、`density`、`mass`、`weight` 或 `delta`，没有密度列时使用常数 1。无法识别 XYZ 时软件会显示错误，不会猜测列顺序。

## 双层预览与控制

移动相机与静止预览使用相同的内部分辨率、粒子预算和缩放质量，不再为了帧率降低画质。运动中仅收紧结构平滑与辉光扩散以避免画面发糊，停止移动约 0.2 秒后恢复完整精修后处理。点击“渲染预览”后才调用 OptiX/CUDA 生成像素准确的单帧；下一次移动会回到同质量的实时预览。

鼠标使用中键旋转、Shift+中键平移、Ctrl+中键推拉和滚轮缩放。Xbox 手柄支持相对视线移动、俯仰/偏航、升降、翻滚、全屏、截图、五个位置槽、CSV 路径录制与可调 HUD；按键、死区、响应曲线、加速度、震动、全屏分辨率和预览刷新率都可在界面中设置并持久化。完整映射见 [交互控制](docs/CONTROLS.md)。

粒子表结构与字段识别规则见 [粒子数据格式](docs/DATA_FORMATS.md)。

## 项目结构

```text
RIOptiX/
├─ app/                 # Python/Tk GUI 与路径 LOD 缓存
├─ renderer/            # CUDA/OptiX C++ 原生后端、CMake 与测试
├─ config/              # 默认相机和视觉关键帧 CSV
├─ installer/           # Inno Setup 安装器定义
├─ scripts/             # 发行构建与硬件环境配置
├─ docs/                # 安装、架构、发布与项目管理文档
├─ .github/             # CI、Issue/PR 模板与代码所有权
└─ dist/                # 本地便携版和安装包，不提交 Git
```

## 开发与验证

```powershell
# 静态和数据缓存测试
npm test

# 原生后端（RTX 30 系默认架构 86）
.\renderer\scripts\build_windows.bat 86

# 准备 GUI 构建依赖
python -m pip install --target .\.tools\python -r .\requirements-build.txt

# 生成便携版与一键安装包
.\scripts\Build-Release.ps1
```

OptiX 后端的开发构建需要通过 `OPTIX_ROOT` 指向 NVIDIA OptiX SDK；最终用户只需要兼容的 NVIDIA 显卡驱动。完整流程见 [项目管理](docs/PROJECT.md) 与 [安装说明](docs/INSTALL.md)。

## 版本

当前版本：`1.4.0`。版本号以根目录 `VERSION` 为唯一来源，遵循语义化版本。
