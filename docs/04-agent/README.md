# 04 Agent 使用

AutoIt Flow 面向 AI Agent 提供结构化桌面操作能力；本章说明如何把随项目发行的 skill 交给 Agent。

## 1. Skill 在哪里

Skill 随项目一起发行，位于：

- [docs/skills/autoit-flow/SKILL.md](../skills/autoit-flow/SKILL.md)：完整操作手册
- [docs/skills/autoit-flow/references/pipeline-cookbook.md](../skills/autoit-flow/references/pipeline-cookbook.md)：管道配方

如果 Agent 支持 skill 目录，把 `docs/skills/autoit-flow/` 复制或安装到它的 skill 目录即可
（在 DSH 项目中通常放到 `.dsh/skills/autoit-flow/`，然后重新加载 skill）。
Skill 中的命令示例以 Python API 为主；对于**能直接执行 Python 的 Agent**，通常通过一段调用
`autoit_flow.Runtime` 的 Python 脚本来操作桌面，而不是依赖外部 CLI。

## 2. Skill 的核心原则

1. **观察优先，坐标兜底**：窗口/控件、OCR 文本、颜色匹配、检测模型（规划中）与 Agent 视觉优先；
   不要硬编码屏幕坐标。
2. **数据驱动流程输入**：流程输入用 `text`、`color`、`selector`、`rect`、`tolerance` 等语义参数。
3. **每次动作后验证**：重新截图 / OCR / 查窗口状态，不要假设操作生效。
4. **安全边界**：`process.start` / `process.kill` 需要 L2 白名单；遇到 `NEEDS_APPROVAL`
   请求用户放行。

## 3. Agent 工作循环

1. **See**：`af.windows.list(visible_only=True)`、`af.screen.shot()`、`af.ocr.read(...)`、`af.windows.tree(...)`。
2. **Decide**：用 OCR/颜色/selector/检测确定目标并取得屏幕坐标。
3. **Act**：`af.input.click(...)` / `af.input.key(...)` / `af.input.type(...)` / `af.input.drag(...)`。
4. **Verify**：再次截图或 OCR，确认状态变化。
5. **Reuse**：任务重复时，把成功的步骤整理成 flow，校验、`dry_run`、保存并测试。

## 4. 最小示例

```python
from autoit_flow import Runtime

with Runtime() as af:
    af.windows.list(visible_only=True)
    shot = af.screen.shot()
    hit = af.ocr.find("开始", image=shot["path"], origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
    after = af.screen.shot()
```

更完整的管道与流程写法见 [02 API 与观察](<../02-commands/README.md>) 和 [03 流程](<../03-flows/README.md>)。
