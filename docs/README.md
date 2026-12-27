# AutoIt Flow 使用说明

AutoIt Flow 让 AI Agent 或 Python 程序通过 **结构化观察 + 受控原子动作 + 可复用代码** 可靠地操作 Windows 桌面。
本目录就是使用说明的目录：每个主题放在独立文件夹中，按编号阅读即可。

## 文档目录

```
docs/
  README.md                  ← 你在这里（总目录）
  01-getting-started/         ← 安装、首次运行、第一个可复用函数
  02-commands/                ← Python Runtime API、观察原语与函数传参
  03-code-reuse/              ← 函数规范、代码复用与参数传递
  04-agent/                   ← Agent 如何使用 skill
  skills/autoit-flow/         ← 随项目发行的 Agent skill 与配方
  reference/CONTRACTS.md      ← 模块契约（开发者参考）
  testing/TEST-REPORT.md      ← 真实场景测试报告
```

| 章节 | 内容 |
| --- | --- |
| [01 快速开始](01-getting-started/README.md) | 环境要求、安装、首次运行、第一个可复用函数 |
| [02 API 与观察](02-commands/README.md) | Runtime 命名空间、窗口/输入/进程、颜色/OCR/语义布局/YOLO 检测观察原语、可选热 Runtime |
| [03 代码与函数复用](03-code-reuse/README.md) | 函数规范、模块组织、参数传递与函数组合；流程引擎已移除 |
| [04 Agent 使用](04-agent/README.md) | Agent 工作循环、skill 使用方式、观察优先原则 |
| [Agent skill](skills/autoit-flow/SKILL.md) | 随项目发行的完整 playbook（含编码规范） |
| [Skill 说明与打包](skills/autoit-flow/README.md) | Skill 功能、自动化子项目 README 标准、目录校验与 skill 压缩包生成脚本 |
| [函数配方](skills/autoit-flow/references/function-cookbook.md) | OCR/颜色/语义布局/热 Runtime/YOLO 检测/选区/函数复用配方 |
| [示例函数](../examples/reusable_functions.py) | 可复制的定位/点击 helper |
| [实现契约](reference/CONTRACTS.md) | 模块接口与协议（开发者参考） |
| [测试报告](testing/TEST-REPORT.md) | 网页、Photoshop、Steam 游戏场景验证 |
| [项目规划](../PLAN.md) | 历史架构与里程碑 |

## 推荐阅读路径

- **第一次使用**：按顺序读 [01 快速开始](01-getting-started/README.md) → [02 API 与观察](02-commands/README.md) → [03 代码与函数复用](03-code-reuse/README.md)。
- **让 Agent 操作桌面**：读 [04 Agent 使用](04-agent/README.md)，并把 `skills/autoit-flow/` 交给 Agent。
- **参与开发**：读 [实现契约](reference/CONTRACTS.md) 与 [项目规划](../PLAN.md)。
