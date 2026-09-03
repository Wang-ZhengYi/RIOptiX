# 贡献指南

1. 从 `main` 创建短期功能分支。
2. 保持 GUI 与 CUDA/OptiX 两个后端参数语义一致。
3. 运行 `npm test`、`npm run test:cache`、粒子导入测试；涉及 GUI/GPU 时补跑 WGL 集成测试和 OptiX smoke。
4. 视觉变更附至少近景、绕转、远景三个关键帧对比。
5. 不提交粒子数据、视频、缓存、SDK、工具链、构建产物或凭据。
6. Pull Request 说明用户可见变化、性能/显存影响、测试结果和回退方式。
7. 修改前阅读根目录 `AGENTS.md` 和 `docs/CODEX_HANDOFF_CN.md`；重要技术取舍追加到 `docs/DEVELOPMENT_LOG_CN.md`。
