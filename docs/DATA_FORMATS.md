# RIOptiX 粒子数据格式

## 启动会话

RIOptiX 每次启动只要求选择粒子数据，也可以从最近数据记录中恢复。CSV 和视频路径都可以进入主界面后再选择，不是启动必填项。默认视频保存到 `%USERPROFILE%/Videos/RIOptiX_videos/年_月_日_时_分.mp4`。选择“自由操作”或“预设路径”时不需要相机 CSV；选择“关键帧文件”时必须提供至少两个关键帧的 CSV。最近 12 次有效选择保存在 `%LOCALAPPDATA%/RIOptiX/session_history.json`。

## 支持的粒子文件

- RIOptiX BIN：`int32(N)` 文件头，随后是 `N × float32[x,y,z,rho]`。
- HDF5：`.h5`、`.hdf5`。支持带字段名的复合数据集、带 `columns`/`column_names`/`fields`/`header` 属性的二维数据集，以及同一组中的一维列数据集。
- FITS：`.fit`、`.fits`。支持带列名的 FITS 二进制表和 ASCII 表。
- 文本表格：`.csv`、`.tsv`、`.dat`、`.txt`。支持逗号、Tab、分号或空白分隔，也支持以 `#` 开头的表头。

## 表头识别

坐标列必须能明确识别：

- X：`x`、`px`、`pos_x`、`position_x`、`coord_x`、`coordinate_x` 等。
- Y/Z 使用对应名称。

可选密度列：`rho`、`density`、`dens`、`mass`、`weight`、`intensity`、`scalar`、`value`。`delta`、`density_contrast`、`overdensity` 会按 `rho = 1 + delta` 转换。没有密度列时使用常数 `rho = 1`。

RIOptiX 不按列序猜测坐标。任一 XYZ 列无法识别、列长度不一致、坐标不是有限数或密度不是正数时，导入会终止并显示错误。

## 缓存

非 BIN 表格第一次用于原生预览或视频渲染时，会流式转换到 `%LOCALAPPDATA%/RIOptiX/import_cache`。缓存键包含源路径、大小、修改时间和识别出的表结构；源文件变化后旧版本会被同源新缓存替换。自由操作的原生预览只用当前相机位置建立后续路径 LOD 签名。
