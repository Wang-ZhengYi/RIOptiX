# RIOptiX

RIOptiX 是面向暗物质大尺度结构的 Windows CUDA/OptiX 桌面渲染器。它提供中文/英文科技风格 GUI、交互相机、CSV 关键帧、路径感知 LOD、HDR10 视频、实时当前帧预览，以及 OptiX 失败时的 CUDA 回退。

本仓库是从 `Roaming_the_inifinite` 拆分出的独立私有项目；GUI、原生渲染后端、安装器、测试和默认预设均在本仓库内维护，不依赖原综合项目的目录结构。

## 快速使用

发布版用户直接运行 `RIOptiX-Setup-<version>-x64.exe`。安装器会检测 Windows 架构、NVIDIA GPU、CUDA Driver API 和真实 OptiX smoke test，并自动选择 OptiX 或 CUDA。Python、CUDA Toolkit、OptiX SDK、FFmpeg 与 VC++ 环境无需由最终用户手工配置。

粒子数据体积约 7.25 GiB，不打入仓库或安装包。首次运行时在“输出与交互”中选择 `particles_L250_full_density.bin` 即可。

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

当前版本：`1.0.0`。版本号以根目录 `VERSION` 为唯一来源，遵循语义化版本。
