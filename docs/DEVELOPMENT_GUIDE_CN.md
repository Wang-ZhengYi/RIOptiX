# RIOptiX 开发手册

本文面向从一台新 Windows 电脑继续开发 RIOptiX 的开发者和 Codex。

## 1. 克隆与权限

仓库为私有仓库。先在 GitHub 登录有权限的账号，再克隆：

```powershell
git clone https://github.com/Wang-ZhengYi/RIOptiX.git
Set-Location .\RIOptiX
git switch main
```

不要把 GitHub Token、代码签名证书或本机 SDK 绝对路径写进仓库。若使用 Codex，打开仓库根目录；Codex 会读取 `AGENTS.md` 获得当前约束。

## 2. 环境层次

最终用户不需要 Python、CUDA Toolkit、OptiX SDK 或 Visual Studio；安装包包含 GUI、渲染器、PTX、FFmpeg 和 VC++ 运行库。只有开发构建需要以下工具：

| 工具 | 建议版本 | 用途 |
| --- | --- | --- |
| Windows | Windows 10 1809+ / Windows 11 x64 | 目标平台 |
| NVIDIA 驱动 | 支持目标显卡、CUDA Driver API 与 `nvoptix.dll` | 运行和测试 |
| Python | 3.12 x64 | GUI、测试、PyInstaller |
| Node.js | 22 LTS | `verify_fixes.mjs` 静态回归 |
| Visual Studio | 2022，Desktop development with C++ | MSVC 与 Windows SDK |
| CUDA Toolkit | 12.x 或已验证兼容的 13.x | CUDA/C++ 编译；v1.5.4 本机验证为 13.1 |
| CMake | 3.18+ | 原生工程生成 |
| NVIDIA OptiX SDK | 8.x | 仅开发期头文件；运行时来自驱动 |
| Inno Setup | 6.x | 一键安装包 |
| FFmpeg | 支持 x264/x265，推荐含 NVENC | 视频编码 |

## 3. Python 环境

日常源码运行可使用虚拟环境：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r .\requirements-build.txt
.\.venv\Scripts\python.exe .\app\render_gui.py
```

发布脚本期望 PyInstaller 和打包依赖位于被忽略的 `.tools/python`：

```powershell
py -3.12 -m pip install --target .\.tools\python -r .\requirements-build.txt
```

准备 `.tools/ffmpeg/ffmpeg.exe`，并安装 Inno Setup 6；脚本会检查仓库 `.tools/Inno Setup 6/ISCC.exe` 和常见系统安装位置。

## 4. 原生 CUDA/OptiX 构建

设置 OptiX SDK 根目录，然后按显卡计算能力构建：

```powershell
$env:OPTIX_ROOT = 'C:\ProgramData\NVIDIA Corporation\OptiX SDK 8.x.x'
.\renderer\scripts\build_windows.bat 86
```

常用架构：RTX 30 系 `86`、RTX 40 系 `89`。构建输出：

- `renderer/build/Release/dm3dscatter_win.exe`
- `renderer/build/Release/dm_optix_smoke.exe`
- `renderer/build/Release/optix_splat.ptx`

PTX 必须与 EXE 一起移动。OptiX 模块使用 PTX 而不是 OptiX IR，以减少不同 Toolkit/驱动组合的模块创建兼容问题。

若只需要 CUDA，可不设置 `OPTIX_ROOT`；CMake 会明确提示 OptiX SDK 未找到并构建 CUDA 后端。

## 5. 测试

### 无 GPU/CI 可执行

```powershell
node .\renderer\tests\verify_fixes.mjs
python .\renderer\tests\test_particle_cache_key.py
python .\renderer\tests\test_particle_import.py
python .\renderer\tests\test_realtime_preview.py
```

### Windows NVIDIA 本机

```powershell
python .\renderer\tests\test_gpu_preview_smoke.py
python .\renderer\tests\test_gui_gpu_integration.py
.\renderer\build\Release\dm_optix_smoke.exe
```

GUI 集成测试覆盖 WGL 生命周期、菜单驻留、参数调整不重建表面、实时画面、局部坐标翻滚/升降和最低 30 FPS。若使用非标准便携 Python 并出现 `init.tcl` 错误，应改用完整 Python 3.12 安装，不要把临时 Tcl 副本提交。

### 视觉回归

视觉变更至少检查：

1. 起始 halo 约 10 Mpc/h 近景：层次、透明度、无白色剪切；
2. 绕转阶段：辉光连续、粒子间隙不闪烁、roll 与手柄控制正确；
3. 快速后退和远景：filament 连续、散粒受控、周期盒无块状缺失；
4. 同一帧的 WGL 快速预览与 OptiX/CUDA 原生预览：颜色、结构和曝光方向一致；
5. HDR10 样片：Windows 可播放，BT.2020/PQ/10-bit 元数据正确。

## 6. 源码导航

### GUI 与实时预览

- `render_gui.py` 管理 Tk 控件、会话、参数优先级、相机、手柄、时间轴、进度和原生进程。
- `gpu_preview.py` 通过 Win32/WGL 建立 OpenGL context。粒子上传后常驻；镜头和显示参数每帧只更新 uniform。
- 不要在参数滑动时重新创建 `GpuRealtimePreview` 或重新放置 WGL child HWND。
- Tk 浮层应复用已有图元/控件，并限制 FPS 文本更新频率，避免整个窗口失效重绘。

### 粒子与缓存

- 原生 BIN：`int32 N`，随后 N 组 `float32 x,y,z,rho`。
- `particle_import.py` 对表头做严格识别，并把非 BIN 源转换为内部缓存。
- `particle_cache.py` 的缓存键只包含会改变粒子选择/空间 LOD 的输入；颜色、ISO、透明度等后期参数不应触发全数据重建。
- 相机 CSV 改变时，路径和 halo 焦点签名必须改变；缓存采用固定位置覆盖，不按每次运行无限新增。

### 正式渲染

- CUDA 和 OptiX 共享 `optix_launch_params.h`/对应参数语义。
- 周期复制是虚拟索引，不复制完整粒子缓冲；OptiX 超大 launch 会分批。
- FFmpeg 由 `video_writer.cpp` 流式接收帧，禁止为整段视频在内存中保留所有帧。
- 修改辉光、体积雾、覆盖率、锐化或密度映射时，同时比较 `cuda_splat_kernel.cu` 与 `optix_splat.cu`。

## 7. CSV 与 GUI 优先级

- GUI 手动修改的参数进入 override 集合，以 GUI 为准。
- GUI 未触碰的动态参数随 CSV 和时间轴插值。
- 视频时长由 GUI 的秒数和 FPS 决定，总帧数为 `duration × fps`；CSV 相机轨迹完整映射到该时长。
- `frame` 严格递增，相机位置和目标使用时间感知单调 Hermite 插值，避免绕转末尾到快速退行时过冲。
- 新增视觉参数时必须完成：CSV 解析、GUI 变量、动态变量列表、有效 CSV 写出、CUDA 参数、OptiX 参数和回归测试。

## 8. 常见诊断

### OptiX 初始化失败

1. 运行 `nvidia-smi`，确认驱动和 NVIDIA GPU；
2. 检查 `nvoptix.dll` 能被加载；
3. 确认 `optix_splat.ptx` 与 EXE 同目录；
4. 运行 `dm_optix_smoke.exe`，保存完整错误阶段；
5. 检查 PTX 是否由当前驱动可接受的 Toolkit 生成；
6. 让 GUI 回退 CUDA，但不要吞掉原始错误信息。

### 预览闪烁

- 检查是否在每帧调用 `place_forget/place`；
- 检查是否删除并重建整组 Canvas/Tk 控件；
- 检查 WGL surface HWND 或 renderer 对象是否改变；
- 菜单只在真正打开、关闭或 HUD/位置菜单切换时改变可见性。

### 块状缺失或散粒

- 验证路径 LOD 缓存签名、哈希采样和源数据完整性；
- 检查周期虚拟索引、launch 分批 offset 和视锥剔除；
- 区分几何缺失与过强阈值/过低 alpha；
- 远景平滑应使用径向核、覆盖率和边缘保护，不能只做方形模糊。

## 9. 打包

版本号必须同步于：

- `VERSION`
- `package.json`
- `installer/RIOptiX.iss`
- `README.md`
- `CHANGELOG.md`

先构建原生 Release，再执行：

```powershell
.\scripts\Build-Release.ps1 -PythonExe .\.venv\Scripts\python.exe
```

输出位于被忽略的目录：

- `dist/RIOptiX/RIOptiX.exe`
- `dist/installer/RIOptiX-Setup-<version>-x64.exe`
- `dist/RELEASE_SHA256.txt`
- `dist/RIOptiX/release-manifest.json`

发布前运行便携目录中的 `bin/dm_optix_smoke.exe`，启动最终 `RIOptiX.exe`，确认没有立即退出，再做一次短片渲染和 Windows 播放测试。

## 10. GitHub 发布与跨电脑继续

```powershell
git add <明确的源码与文档文件>
git commit -m "Describe the change"
git push origin main
git tag -a vX.Y.Z -m "RIOptiX X.Y.Z"
git push origin vX.Y.Z
```

在私有 GitHub 仓库创建正式 Release，设为 Latest，上传安装包与 `RELEASE_SHA256.txt`。不要上传 `.tools`、SDK、数据、缓存或调试日志。

换电脑时只需：克隆仓库、阅读 `AGENTS.md` 和 `docs/CODEX_HANDOFF_CN.md`、安装本手册第 2–4 节工具、从 GitHub Release 获取已发布安装包。开发上下文以 Git 中的文档为准，而不是依赖某台电脑的 Codex 对话历史。
