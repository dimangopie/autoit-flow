# AutoIt Flow 使用说明

AutoIt Flow 让 AI Agent 或 Python 程序通过 **结构化观察 + 受控原子动作 + 可沉淀流程** 可靠地操作 Windows 桌面。
本目录就是使用说明的目录：每个主题放在独立文件夹中，按编号阅读即可。

## 文档目录

```
docs/
  README.md                  ← 你在这里（总目录）
  01-getting-started/        ← 安装、首次运行、第一个流程
  02-commands/               ← Python Runtime API、观察原语与管道
  03-flows/                  ← 流程包、复用与示例
  04-agent/                  ← Agent 如何使用 skill
  skills/autoit-flow/        ← 随项目发行的 Agent skill 与配方
  reference/CONTRACTS.md     ← 模块契约（开发者参考）
  testing/TEST-REPORT.md     ← 真实场景测试报告
```

| 章节 | 内容 |
| --- | --- |
| [01 快速开始](01-getting-started/README.md) | 环境要求、安装、首次运行、第一个流程 |
| [02 API 与观察](02-commands/README.md) | Runtime 命名空间、窗口/输入/进程、颜色与 OCR 观察原语 |
| [03 流程](03-flows/README.md) | 流程包结构、`flow.call` 复用、示例流程 |
| [04 Agent 使用](04-agent/README.md) | Agent 工作循环、skill 使用方式、观察优先原则 |
| [Agent skill](skills/autoit-flow/SKILL.md) | 随项目发行的完整 playbook |
| [管道配方](skills/autoit-flow/references/pipeline-cookbook.md) | OCR/颜色/选区/复用配方 |
| [实现契约](reference/CONTRACTS.md) | 模块接口与协议（开发者参考） |
| [测试报告](testing/TEST-REPORT.md) | 网页、Photoshop、Steam 游戏场景验证 |
| [项目规划](../PLAN.md) | 架构与里程碑 |

## 推荐阅读路径

- **第一次使用**：按顺序读 [01 快速开始](01-getting-started/README.md) → [02 API 与观察](02-commands/README.md) → [03 流程](03-flows/README.md)。
- **让 Agent 操作桌面**：读 [04 Agent 使用](04-agent/README.md)，并把 `skills/autoit-flow/` 交给 Agent。
- **参与开发**：读 [实现契约](reference/CONTRACTS.md) 与 [项目规划](../PLAN.md)。
