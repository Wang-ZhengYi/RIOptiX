# RIOptiX Codex 跨设备开发交接

更新日期：2026-09-19

这是一份经过整理的开发上下文，用于在另一台电脑上克隆私有仓库后继续使用 Codex 开发。它保留实现意图、约束和验证证据，但不包含原始聊天全文、本机凭据、临时文件路径或个人数据。

## 30 秒接手

```powershell
git status --short
git branch --show-current
git log -5 --oneline --decorate
Get-Content .\VERSION
```

预期基线：`main` 包含 `v1.8.5` 的 Beltoforion 椭圆轨道、有效的星系参数、全视觉层位置对齐、统一键盘/手柄局部飞行、星族分层、聚簇 HII、遮光尘埃和无画质降级的自由浏览性能优化。先阅读根目录 `AGENTS.md`，再根据任务定位源码；不要先重写架构或重新生成缓存。

## 当前产品状态

| 项目 | 当前实现 |
| --- | --- |
| 桌面程序 | Python/Tk 科技风 GUI，中文/英文切换 |
| 实时预览 | WGL/OpenGL，代表粒子常驻 GPU，镜头和视觉参数以 uniform 更新 |
| 场景 | 暗物质宇宙网；无需外部数据的程序化三维星系 |
| 正式渲染 | C++/CUDA；OptiX 可选并为 GUI 默认请求，失败自动回退 CUDA |
| 数据输入 | RIOptiX BIN、HDF5/H5、FIT/FITS、CSV/TSV、DAT、TXT |
| 相机 | Blender 式鼠标、键盘、Xbox 手柄、局部坐标六自由度 |
| 路径 | CSV 关键帧、预设路径、自由操作和手柄录制 CSV |
| 输出 | SDR H.264 或 HDR10 HEVC Main10，FFmpeg 流式编码 |
| 发布 | Windows x64 便携目录与 Inno Setup 一键安装包 |

## 用户体验契约

### 启动与文件

- 每次启动先选择场景；宇宙网要求粒子数据，程序化星系可直接进入。
- CSV 和视频路径不是启动必填项；视频默认目录为用户 `Videos/RIOptiX_videos`，文件名格式为 `YYYY_MM_DD_HH_MM.mp4`。
- 表格型粒子文件必须从表头识别 X/Y/Z；无法识别时明确报错，不能猜列序。
- 路径和数据缓存覆盖更新，不无限堆叠。视频渲染使用临时图片帧；关闭软件时清理本次临时视频工作目录。

### 相机与手柄

- 所有位移和旋转都以当前画面为参考，而不是世界 XYZ：前后沿 forward，左右沿 right，RT/LT 沿 roll 后的 up。
- 左摇杆控制俯仰/偏航，右摇杆控制相对视线移动；推动幅度决定速度。
- L3/R3 加速对应摇杆；LB/RB 左右翻滚；按键、死区、响应曲线、灵敏度、加速度和震动均可配置。
- A 导出带相机整数坐标的 PNG；Y 开始/结束路径录制；X 保存最多五个位置；B 回退，长按 B 打开位置菜单；视图键切换全屏。
- HUD 十字键长按必须连续调整。菜单打开和修改参数时底层 GPU 画面持续渲染，不闪烁。

### UI 状态

- 名称为 RIOptiX；主界面采用深蓝、青色与橙色的科技风。
- 预览铺满左侧模块，允许上下黑边，不允许左右空边。
- 左下角没有鼠标操作说明；右上角默认无 UI。
- 左上角只显示 `OPTIX/CUDA · GPU/CPU REALTIME · FPS`。
- 渲染中或渲染完成的任务状态可在顶部中央显示；第一帧预览完成不显示状态。
- 全屏 HUD/位置菜单为深蓝仪表盘样式，包含橙色标题、青色状态、选中行导轨和值列。

## 视觉目标与算法意图

核心艺术目标是蓝—青—白配色下清晰可读的宇宙网：近景能分辨 halo 内部层次；中景能看到节点相连；远景呈连续 filament/web，而不是均匀散粒或模糊光团。

程序化星系的艺术目标是可进入、可环绕的立体盘系，旋臂应连续但不能成为刚性粒子管。其 pc 尺度、九组预设和椭圆密度波参数与 Galaxy-Renderer-Typescript 对齐，GPU 世界坐标以 kpc 表示；年轻/中年/老年星盘、核球、棒、气体、尘埃和 HII 的分层来自经授权的生产模型。星系模式不读取宇宙网色表：恒星按 2,400–52,000 K 温度计算黑体色，气体/HII 按可见发射线，尘埃使用乘法遮光。

星系侧栏是独立工作区：保留星系结构、相机、曝光/辉光、输出和手柄，隐藏宇宙网专用的 δ、周期盒、halo 与任意色表。核球老年星族偏红金，年轻星盘/旋臂偏蓝白；恒星核心、辉光、尘埃和 HII 共享 Beltoforion 椭圆轨道坐标，密度波来自随半径转动的椭圆轨道族。

- 密度使用对数/肩部压缩，高密度亮度不能随 δ 线性无限增长。
- `δ < -0.2` 是历史基准透明阈值，但最终值可由 GUI 或 CSV 动态控制。
- alpha 使用可拖动曲线编辑器；高密度区域保持较高不透明度，减轻穿过粒子间隙看到后层斑点的闪烁。
- 结构由清晰核心、覆盖层、径向衰减核、辉光和远景体积雾共同构成；平滑不得抹掉 filament 脊线。
- 远景可增强辉光/体积感，但要保持几何连通性和蓝白配色；周期复制基准为 `5×5×3`。
- 相机 CSV 存在时，起始 halo 及约 10 Mpc/h 区域可使用 100% 采样；没有有效 CSV 时不创建默认焦点。
- 正式渲染和实时预览共享密度分位、颜色、alpha、曝光、辉光、高光压缩与锐化语义。

## 架构速查

| 文件 | 职责 |
| --- | --- |
| `app/render_gui.py` | GUI、会话选择、相机、时间轴、手柄、进度与渲染进程管理 |
| `app/gpu_preview.py` | 原生 WGL/OpenGL 实时预览、GLSL 双通道结构/辉光 |
| `app/galaxy_scene.py` | 星系径向分布、密度波、高斯盘、四类成分和 GPU 元数据生成 |
| `app/particle_import.py` | 多格式粒子表识别、校验和内部 BIN 转换 |
| `app/particle_cache.py` | 路径感知 LOD、焦点全采样、缓存键与覆盖式缓存 |
| `renderer/src/cuda_splat_kernel.cu` | CUDA soft-splat、覆盖率、体积雾、辉光和 resolve |
| `renderer/src/optix_splat.cu` | OptiX 对应实现；必须与 CUDA 保持一致 |
| `renderer/src/optix_renderer.cpp` | OptiX 初始化、PTX 模块、pipeline/SBT 和分批 launch |
| `renderer/src/csv_keyframes.cpp` | CSV 参数解析及单调时间插值 |
| `renderer/src/main.cpp` | CLI、后端选择、帧循环、进度输出与 FFmpeg 管线 |
| `scripts/Build-Release.ps1` | PyInstaller、便携目录、硬件探测、Inno Setup 和 SHA-256 |

## 当前验证基线

`v1.8.5` 最后在以下环境验证：

- Windows 11 x64，build 26200；
- NVIDIA GeForce RTX 3070 8 GiB，驱动 591.86，Compute Capability 8.6；
- CUDA Toolkit 13.1；
- Python 3.12.10、PyInstaller 6.16.0、Inno Setup 6.7.3；
- OptiX smoke：`64×64 checksum=1133760`；
- 宇宙网 GUI GPU 集成测试：约 58–63 FPS；程序化星系默认 542,880 粒子、约 62 FPS；
- 星系 WGL 动态抓帧：542,880 粒子约 0.12 ms CPU 提交时间；温度、时间步长、尘埃尺寸、盘厚、旋臂数/倾角/强度的可观察作用均有数值回归；
- 星系数值测试覆盖九预设、pc/kpc 范围、三段偏心率、高斯厚盘和暗物质速度曲线；
- 90 万宇宙网粒子的主 GPU 流为 14.4 MB（旧 8-float 交错流为 28.8 MB），纯 WGL CPU 提交压测约 6,185 FPS；
- 90 万常驻粒子纯 GPU smoke 的吞吐结果只用于回归，不等于真实 UI 帧率。

## 已知边界

- GitHub Actions 使用普通 Windows runner，不能验证真实 NVIDIA GPU、OptiX 或 HDR 编码；这些仍需本机测试。
- 软件未包含商业代码签名证书。Windows SmartScreen/企业应用控制是否信任取决于签名信誉和组织策略。
- 粒子数据、参考截图、OptiX SDK、FFmpeg 工具源目录及构建工具不在 Git 中；新电脑需要按开发手册准备。
- 实时 GPU 预览是 WGL/OpenGL，不是逐帧 OptiX。只有“渲染预览”和正式视频走 OptiX/CUDA 原生后端。
- 程序化星系当前是 GPU 实时游览/PNG 导出模式；正式 OptiX/CUDA 视频材质管线仍只支持宇宙网。扩展时不能把四类星系成分压回单一 density 色表。
- `dist/` 被忽略；可复现发布物应从源码重新构建，或从私有 GitHub Release 下载。

## 新任务接手清单

1. 确认工作树是否干净，保留未提交内容。
2. 把用户问题归类到 GUI/WGL、缓存/导入、CSV、CUDA/OptiX、编码或安装发布。
3. 先复现并记录使用的后端、数据、CSV、帧号、分辨率和参数。
4. 改动共享视觉参数时同时检查 WGL、CUDA 和 OptiX。
5. 运行与风险相称的测试；视觉问题输出关键帧对比。
6. 更新开发记录和 Changelog，再打包、验证、提交及发布。

版本细节见 `CHANGELOG.md`，完整命令见 `docs/DEVELOPMENT_GUIDE_CN.md`。
