# dm3dscatter-win：Windows CUDA 暗物质粒子渲染器

该程序读取暗物质粒子密度二进制文件和预先制作的相机 CSV 脚本，在 NVIDIA GPU 上逐帧渲染，并通过 FFmpeg 流式写入 H.264 MP4。相机位置、注视目标、FOV、曝光、视野范围、周期复制和色带均由 CSV 控制。

## 本版修复与优化

- 提供“无穷游”桌面 GUI：交互预览、当前渲染帧、真实分段进度、暂停/停止、OptiX 自动回退 CUDA。
- 桌面端复现 `dm3dscatter` 网页的摄像机工作流：XYZ/注视目标、FOV/焦段联动、上帝视角、halo 近景、鼠标轨道旋转/缩放/平移及键盘飞行。
- 支持可编辑颜色锚点、halo 定位、周期复制、预设螺旋路径、CSV 关键帧和自由操作关键帧；GUI 参数始终覆盖 CSV。
- “网页一致”模式（CSV `webparity=1`）复现 ZIP 的 2–98% 对数密度、直接 `t` 色带映射、0.04→0.90 线性 alpha、3.5 Gaussian、NormalBlending 观感，并关闭仅桌面端存在的 δ 截断、辉光、锐化和色调映射；采样会吸附到网页的 100%/50%/25%/12.5%，2–8 个颜色锚点会像网页一样等距排列。同数据、相机与共享设置下两端保持一致观感。
- 透明度采用不增加帧缓冲的 weighted blended 合成来近似网页 `NormalBlending`；密集节点保留蓝白色相，不再因纯加法重叠变成白墙。
- CSV 中随镜头变化的 ISO、结构尺寸、透明度、视距和远景辉光在 GUI 未改动对应控件时完整保留；手动改动后仍由 GUI 覆盖。
- GUI 默认载入 `particles_L250_full_density.bin`，首次使用完整数据时建立确定性的相机路径感知 LOD 缓存；初始目标 halo 周围 10 Mpc/h 内保留 100% 粒子，靠近路径和 filament 的粒子保留更多，远处背景使用低采样率。
- 正式 CSV 使用 `sample=1` 读取完整路径 LOD 缓存，避免拉远时再做一次全局随机丢弃而出现散粒感；远区减载已经在缓存生成阶段完成。
- 数据准备缓存只由源数据和 CSV 相机路径/halo 焦点签名决定；曝光、颜色、透明度、δ、采样率、FPS、时长和输出设置变化时直接复用缓存，不再扫描完整粒子文件。
- 路径缓存使用 32 位 avalanche 哈希抖动顺序粒子 ID，消除线性哈希在远景暴露出的规则点阵和块状缺失；同一数据与路径仍保持完全确定、可复用。
- 路径 LOD 缓存保留有效原始密度；对于只有 12.5% 密度层的不完整 768³ 数据，会从完整低分辨率文件重建平滑密度场，并在对数平滑后把密度对比重新归一到物理均值 1，避免远景 filament 被 δ 阈值误删。δ 透明阈值在 GPU 渲染前动态应用，调整 δ 时无需重建缓存。
- 密度显示使用对数肩部压缩和 filament 优先采样，高密度 halo 不再随 δ 线性增亮；GUI 中默认 `δ < -0.2` 仅作透明处理。
- 后期拉远时会随 `farglow` 连续启用覆盖率感知的 3×3 边缘保护平滑和圆形高斯体积核；体积核从中心向外单调衰减，把低覆盖散粒聚合成连续发光云雾。远景辉光从体积密度场提取并使用等半径采样环，绕转段由 CSV 加宽外层光晕以填补体积核之外的缝隙，同时保护 halo/filament 核心；近景和网页一致模式不受影响。
- 视频可选 HDR10（默认）：HEVC Main10、BT.2020、PQ/ST 2084、1000 nit；NVENC 失败时自动回退软件 x265。SDR H.264 仍可从界面选择。
- 使用 `--script` 直接载入原有镜头 CSV；`--keyframes` 继续作为兼容别名。
- 使用 `--dry-run` 检查粒子数据、CSV 和内存计划，不启动 CUDA 或生成视频。
- 周期复制改为 CUDA 虚拟实例：显存仅保存一份基础粒子，内核按线程计算 `3 × 3 × 3` 等周期偏移。
- OptiX 会把超过驱动单次 launch 宽度的虚拟实例分批累积；100% 路径缓存配合 `5 × 5 × 3` 时不再在首帧报 `Launch failure`，也不会复制粒子显存。
- 网页会为每个周期副本实际复制 position/color/alpha 数组；桌面端的虚拟实例保持相同空间结果而不复制这些数组。
- 粒子在 soft-splat 前依次接受视野范围、近远裁剪和屏幕边界剔除；视野外粒子不进入像素循环。
- 粒子文件分块读取，采样改为确定性单遍采样，CPU 不再建立整份打乱索引或周期副本。
- 密度分位数只保留约 20 万个有界样本，颜色和 alpha 生成时即时计算对数；不再分配 N 项 `logRho`，降低完整数据准备的 CPU 内存峰值而不改变归一化结果。
- CPU 粒子数组直接上传到 GPU，并在上传前输出 VRAM 预算；预算不足时提前终止。
- GPU 缓冲全片复用，视频帧直接流入 FFmpeg，内存不会随总帧数增长。

以 700 万粒子、`3 × 3 × 3` 周期复制估算：旧实现仅粒子数组约需 4.93 GiB，新实现约需 187 MiB，减少约 96.3%。4K 的浮点累积帧缓冲与 BGRA 输出缓冲合计约 158 MiB。

## 环境依赖

- Windows 10/11 x64
- Visual Studio 2022（安装“使用 C++ 的桌面开发”）
- CUDA 12.x Toolkit
- CMake 3.18 或更高版本
- FFmpeg（加入 `PATH`，或运行时传入完整路径）
- NVIDIA GPU；RTX 4070 对应 CUDA 架构 `89`

## 构建

在本目录打开命令提示符：

```bat
scripts\build_windows.bat 89
```

生成文件：`build\Release\dm3dscatter_win.exe` 和同目录的
`build\Release\optix_splat.ptx`。部署或移动程序时必须同时保留这两个文件；
渲染器优先从自身所在目录加载 PTX，不依赖构建机器上的绝对路径。

常用架构：RTX 30 系 `86`、RTX 40 系 `89`；其他显卡请按 NVIDIA Compute Capability 修改参数。

## 输入数据

粒子文件格式为：

```text
int32 粒子数 N
N 组 float32: x, y, z, rho
```

文件必须恰好包含 `4 + N × 4 × 4` 字节。损坏或长度不符的文件会在渲染前被拒绝。

## 使用已有脚本渲染

最简便的方式是双击或在命令行运行：

```bat
scripts\render_from_script.bat
```

命令行批处理默认粒子文件位于仓库根目录 `data/`；桌面 GUI 默认优先使用 `particles_L250_full_density.bin`。默认镜头为正式 4K120 CSV。脚本也允许输入其他粒子文件、镜头 CSV、输出 MP4、FFmpeg 路径和 CRF，或一次传入：

```bat
scripts\render_from_script.bat ^
  D:\data\particles_L250_density.bin ^
  ..\config\camera_keyframes_template_4k120_full_particles.csv ^
  ..\..\output\videos\dm_halo_4k120.mp4 ^
  C:\ffmpeg\bin\ffmpeg.exe ^
  10
```

直接调用程序：

```bat
build\Release\dm3dscatter_win.exe ^
  --data D:\data\particles_L250_density.bin ^
  --script ..\config\camera_keyframes_template_4k120_full_particles.csv ^
  --output ..\..\output\videos\dm_halo_4k120.mp4 ^
  --res 3840x2160 --fps 120 ^
  --ffmpeg C:\ffmpeg\bin\ffmpeg.exe ^
  --crf 10 --preset slow --chunk-frames 200
```

## OptiX 后端（可选）

CUDA 后端始终可用。安装 NVIDIA OptiX 8.x SDK 后，将 SDK 根目录写入
`OPTIX_ROOT`，重新构建即可启用 OptiX launch 后端。构建系统会生成驱动兼容性更好的 PTX：

```bat
set OPTIX_ROOT=C:\ProgramData\NVIDIA Corporation\OptiX SDK 8.1.0
scripts\build_windows.bat 86
```

运行时用 `--backend cuda`（默认）或 `--backend optix` 选择后端：

```bat
build\Release\dm3dscatter_win.exe ^
  --backend optix ^
  --data D:\data\particles_L250_density.bin ^
  --script ..\config\camera_keyframes_template_4k120_full_particles.csv ^
  --output ..\..\output\videos\dm_halo_optix.mp4
```

OptiX SDK 只提供开发头文件；运行时由 NVIDIA 驱动中的 `nvoptix.dll` 提供。
若 CMake 找不到 SDK，会明确报告并只构建 CUDA 后端。

当前 GUI 默认请求 OptiX；若本机驱动、PTX 模块或企业签名策略阻止启动，会显示原生错误，并在同一任务中自动切换 CUDA。新编译的原生后端在启用企业应用控制的 Windows 上还需要由组织允许或签名。

`--crf 0` 是 x264 无损编码，会生成非常大的文件；`10` 是高保真默认值。

## 先检查、后渲染

已构建程序时，可以完整读取真实粒子数据和 CSV，但不使用 GPU：

```bat
scripts\validate_script.bat D:\data\particles_L250_density.bin ..\config\camera_keyframes_template_4k120_full_particles.csv
```

从仓库根目录也可调用同一验证程序：

```powershell
renderer\scripts\validate_script.bat D:\data\particles_L250_density.bin config\camera_keyframes_template_4k120_full_particles.csv
```

## 命令行参数

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `--data` | 必填 | 粒子密度二进制文件 |
| `--script` | 必填 | 相机/渲染 CSV；`--keyframes` 是兼容别名 |
| `--output` | 渲染时必填 | 输出 MP4；`--dry-run` 时可省略 |
| `--res` | `1920x1080` | 渲染分辨率 |
| `--fps` | `60` | 帧率；CSV 的 `fps,` 指令优先 |
| `--ffmpeg` | `ffmpeg` | FFmpeg 可执行文件 |
| `--crf` | `10` | H.264 CRF，范围 0–51 |
| `--preset` | `slow` | x264 编码预设 |
| `--chunk-frames` | `200` | 每段同步并报告显存的帧数 |
| `--cuda-device` | `0` | CUDA 设备编号 |
| `--backend` | `cuda` | 渲染后端：`cuda` 或 `optix`（需启用 SDK） |
| `--dry-run` | 关闭 | 只验证输入和内存计划 |

## CSV 要点

- `frame` 必填且严格递增，缺失帧用时间感知的单调三次 Hermite 插值；它兼容不等间隔关键帧，并避免绕转减速到快速退行时的过冲与震荡。
- `x/y/z` 为相机位置，`tx/ty/tz` 为注视目标；显式目标优先于 `theta/phi`。
- `roll`、`fov`/`focal`、`iso`、`viewrange` 等参数逐帧插值。
- `sample` 和 `tilex/tiley/tilez` 从初始状态读取；本项目正式模板使用 100% 路径缓存与 `5 × 5 × 3` 周期复制。
- `color` 用 `|` 分隔十六进制色值；`colorpos` 与其等长，可使用大于 1 的最高锚点，程序会归一化。
- `mode=0` 为离散粒子，`mode=1` 为连续结构。
- `colorlow/colorhigh` 控制密度映射百分位；`alphax1/alphay0/alphay1/alphax2/alphay2/alphay3` 描述四控制点 alpha 曲线，GUI 可直接拖动控制点并覆盖 CSV。
- `glowsharp`、`bloomstrength/bloomradius/bloomthreshold`、`highlightcompression` 与 `sharpen/sharpenradius` 同时作用于 CUDA 和 OptiX。
- `farglow` 会随相机到目标的距离平滑增强远景辉光；`boxwire` 与 `halomarker` 控制辅助标记。

完整模板位于仓库根目录 `config/`。

## 验证边界

仓库内已进行配置测试、脚本语法检查和内存模型检查。CUDA 可执行文件仍须在装有 Visual Studio、CUDA Toolkit、FFmpeg 和 NVIDIA GPU 的目标 Windows 机器上编译并做短片实渲测试。
