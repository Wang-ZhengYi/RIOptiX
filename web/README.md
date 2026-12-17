# RIOptiX · macOS / Web 0.1.0

下载并解压整个仓库。直接用支持 WebGL 2 的 Safari、Chrome 或 Edge 打开 index.html，无需安装 Node、Python 或 CUDA。也可在 macOS 双击同级 macos 目录中的 RIOptiX.command（如无执行权限请直接打开 HTML）。静态站点部署只需复制 web 目录，不需要后端，数据不上传。

拖动环绕，滚轮或触控板缩放，W/S 前后、A/D 左右、Q/E 下降上升。复位恢复初始视角。PNG 导出当前画布，不含面板。Retina 像素倍率上限 2，画布上限约 360 万像素。静止时暂停动画可停止重复绘制。

- 星系：参考本地 1.8.8 的倾斜椭圆族与盘/晕质量项，简化为 13 kpc 标尺、双臂、高斯厚度及核球。速度重新归一化至含晕时 8 kpc 处 220 km/s；切换晕时重置相位。HII 亮度循环与屏幕空间消光是视觉近似，不是辐射转移模拟。
- 宇宙网：RIOptiX BIN（小端 int32 数量，随后每条 float32 X Y Z density），或 UTF-8 无引号 CSV/TSV/空格表，必须含 X Y Z 表头，可带 density。BIN 最大 256 MiB，文本 32 MiB，最多等间隔抽取 90 万点。位置等比例归一化，仅作静态数据浏览。
- 不包含原生 OptiX、视频导出、HDF5/FITS 或相机路径。WebGL 不可用时请检查浏览器硬件加速。Mac 入口使用 Safari，不是独立原生应用。

开发测试：仓库根目录运行 `node web/test.cjs`。另需浏览器检查缩放、旋转、数据导入与 PNG。
