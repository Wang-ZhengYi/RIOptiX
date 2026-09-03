# RIOptiX 项目管理

## 权威来源

| 组件 | 源码位置 | 发行位置 |
| --- | --- | --- |
| GUI | `app/render_gui.py` | `dist/RIOptiX/RIOptiX.exe` |
| 路径 LOD 缓存 | `app/particle_cache.py` | 打包进 GUI |
| CUDA/OptiX 后端 | `renderer/src/` | `dist/RIOptiX/bin/dm3dscatter_win.exe` |
| OptiX PTX | `renderer/src/optix_splat.cu` | `dist/RIOptiX/bin/optix_splat.ptx` |
| 默认预设 | `config/*.csv` | `dist/RIOptiX/config/` |
| 安装器 | `installer/RIOptiX.iss` | `dist/installer/` |

跨电脑继续开发时先阅读根目录 `AGENTS.md`、`docs/CODEX_HANDOFF_CN.md` 和 `docs/DEVELOPMENT_GUIDE_CN.md`。开发决策的长期记录位于 `docs/DEVELOPMENT_LOG_CN.md`，具体版本变化位于 `CHANGELOG.md`。

## 分支与变更

- `main` 始终保持可构建；功能开发使用短期 `codex/<topic>` 或 `feature/<topic>` 分支。
- 合并前必须通过 `npm test`、Python 缓存测试和 PowerShell 语法检查。
- 渲染核心或预设变更需附关键帧对比；安装器变更需完成隔离安装/卸载测试。
- `app/`、`renderer/`、`config/` 是渲染结果的共同权威来源，禁止在 `dist/` 中手工修补生成物。

## 版本与发布

1. 更新 `VERSION` 和 `CHANGELOG.md`。
2. 构建原生后端，并运行 `dm_optix_smoke.exe`。
3. 执行 `scripts/Build-Release.ps1`。
4. 核对 `dist/RIOptiX/release-manifest.json` 和 `dist/RELEASE_SHA256.txt`。
5. 在隔离目录验证安装、启动、语言切换、OptiX/CUDA 回退、渲染控制、视频播放和卸载。
6. 创建 `v<version>` 标签和 GitHub Release，只上传安装包、便携归档及校验文件。

## 数据与安全

- `*.bin` 粒子数据、视频、帧缓存、构建目录、SDK 与工具链均不提交。
- GitHub 仓库保持 Private；发布资产默认也仅对仓库授权成员可见。
- 不在脚本、日志或 Issue 中记录访问令牌、用户名路径或专有数据位置。
- Windows 代码签名证书不得进入仓库，发布时通过受保护的 CI Secret 或离线签名机使用。
