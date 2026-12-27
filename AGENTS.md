# AGENTS.md

## 打包与离线包

- **只有用户明确要求打包 / 离线包 / 发布时才执行打包**（标准 wheel、离线 wheel、便携包、更新
  release 制品）。用户没有要求时不要自动打包，即使改了 skill、文档或版本号；修改完成后只报告
  改动，等待用户决定是否打包。
- 执行打包（`scripts/build_offline_wheel.py` 构建标准/离线 wheel、`scripts/build_portable.ps1`
  构建便携包）时，**必须放到后台运行**（例如工具的后台任务 `run_in_background`），不要在前台单次
  调用里阻塞等待；这可能超过前台超时。
- 启动后记录 job id，继续做独立工作，完成后读取后台输出确认结果；失败时先看完整日志再重试。
- 构建完成后核对 `dist/`、`release/` 中的新版本制品与包内 skill/文档是否同步。
