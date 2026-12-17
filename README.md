# RIOptiX

**平台入口** · Windows CUDA/OptiX 见下文；[macOS 与 WebGL 2 离线预览](web/README.md) 可直接打开 `web/index.html`，或使用 [Mac 启动器](macos/RIOptiX.command)。

RIOptiX 是面向暗物质大尺度结构与程序化三维星系的 Windows CUDA/OptiX 桌面渲染器。它提供中文/英文科技风格 GUI、Blender 式交互相机、Xbox 手柄控制、CSV 路径录制、路径感知 LOD、HDR10 视频、原生 WGL GPU 实时预览，以及 OptiX 失败时的 CUDA 回退。

本仓库是从 `Roaming_the_inifinite` 拆分出的独立私有项目；GUI、原生渲染后端、安装器、测试和默认预设均在本仓库内维护，不依赖原综合项目的目录结构。

## 快速使用

发布版用户直接运行 `RIOptiX-Setup-<version>-x64.exe`。安装器会检测 Windows 架构、NVIDIA GPU、CUDA Driver API 和真实 OptiX smoke test，并自动选择 OptiX 或 CUDA。Python、CUDA Toolkit、OptiX SDK、FFmpeg 与 VC++ 环境无需由最终用户手工配置。

粒子数据不打入仓库或安装包。启动时可以选择“暗物质宇宙网”并载入数据，也可以选择无需外部数据的“程序化星系”；进入主界面后仍可自由选择 CSV 和视频路径。视频默认保存到用户“视频/RIOptiX_videos”目录，并按 `年_月_日_时_分.mp4`（例如 `2026_09_01_10_00.mp4`）命名。自由操作和预设路径不需要相机 CSV，只有“关键帧文件”模式要求 CSV。

粒子数据支持 RIOptiX `BIN`、HDF5/H5、FIT/FITS、CSV/TSV、DAT 和 TXT。表格必须从表头识别出 X/Y/Z（兼容 `x`、`pos_x`、`position_x`、`coord_x` 等常见名称）；密度可使用 `rho`、`density`、`mass`、`weight` 或 `delta`，没有密度列时使用常数 1。无法识别 XYZ 时软件会显示错误，不会猜测列顺序。

## 双层预览与控制

实时预览通过原生 WGL/OpenGL 把完整代表粒子集一次上传并常驻显存；移动时只更新相机、路径焦点和视觉 uniform。蓝—青—白色表、alpha 曲线、δ 阈值、ISO、连续/离散结构、距离衰减、双层辉光、高光压缩与锐化均在 GPU 上实时执行，移动和静止使用相同像素分辨率与几何数据，不切换低画质。WGL 不可用时自动使用 CPU 等效预览；点击“渲染预览”才调用 OptiX/CUDA 生成像素准确单帧，正式视频管线不变。

路径感知的 10 Mpc/h 全采样区域只会在用户上传并成功解析相机 CSV 后启用：优先读取 `halox/haloy/haloz`，缺少这些列时使用相机实际观察的 `tx/ty/tz`。未选择 CSV、CSV 没有可解析路径或没有焦点列时不会创建默认中心球；切换或移除 CSV 会使旧路径 LOD 失效并覆盖同一个缓存。

鼠标使用中键旋转、Shift+中键平移、Ctrl+中键推拉和滚轮缩放。Xbox 手柄支持相对视线移动、俯仰/偏航、升降、翻滚、全屏、截图、五个位置槽、CSV 路径录制与可调 HUD；按键、死区、响应曲线、加速度、震动、全屏分辨率和预览刷新率都可在界面中设置并持久化。完整映射见 [交互控制](docs/CONTROLS.md)。

## 程序化星系游览

“程序化星系”是独立于暗物质数据的第二场景模式。它使用核球、三轴棒、指数盘、随半径转动的椭圆轨道族和多臂密度波，并把年轻/中年/老年星族分配到不同尺度高度；气体、超薄尘埃内缘和聚簇 HII 区使用独立几何。恒星按 O/B/A/F/G/K/M 温度连续着色，尘埃在 GPU 中遮挡背景星光，轨道与密度波相位不逐帧重传粒子。

启动时选择“程序化星系”即可设置精确恒星总数；默认 400,000，可输入 1,000–2,000,000。右侧“星系参数”以及全屏手柄 HUD 可以实时调整半径、核球、旋臂数/倾角/强度、盘厚、恒星/气体/尘埃/HII 数量以及密度波速度。动画采用稳定旋转的密度波骨架和有界局部流动，不会随运行时间把旋臂不断卷紧。改变几何参数会确定性重建一次 GPU 缓冲；改变密度波速度、相机、曝光或辉光只更新 uniform。鼠标、键盘、Xbox 手柄、全屏、位置槽、路径录制和当前帧 PNG 导出均与宇宙网模式共用。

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

# Windows WGL/GPU 窗口与完整 GUI 集成测试
python .\renderer\tests\test_gpu_preview_smoke.py
python .\renderer\tests\test_gui_gpu_integration.py

# 原生后端（RTX 30 系默认架构 86）
.\renderer\scripts\build_windows.bat 86

# 准备 GUI 构建依赖
python -m pip install --target .\.tools\python -r .\requirements-build.txt

# 生成便携版与一键安装包
.\scripts\Build-Release.ps1
```

OptiX 后端的开发构建需要通过 `OPTIX_ROOT` 指向 NVIDIA OptiX SDK；最终用户只需要兼容的 NVIDIA 显卡驱动。完整流程见 [开发手册](docs/DEVELOPMENT_GUIDE_CN.md)、[Codex 跨设备交接](docs/CODEX_HANDOFF_CN.md)、[开发记录](docs/DEVELOPMENT_LOG_CN.md)、[项目管理](docs/PROJECT.md) 与 [安装说明](docs/INSTALL.md)。在另一台电脑克隆仓库并用 Codex 打开根目录时，根级 `AGENTS.md` 会提供继续开发所需的入口与约束。

## 版本

当前版本：`1.8.5`。版本号以根目录 `VERSION` 为唯一来源，遵循语义化版本。
