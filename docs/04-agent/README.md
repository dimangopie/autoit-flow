# 04 Agent 使用

AutoIt Flow 面向 AI Agent 提供结构化桌面操作能力；本章说明如何把随项目发行的 skill 交给 Agent。

## 1. Skill 在哪里

Skill 随项目一起发行，位于：

- [docs/skills/autoit-flow/SKILL.md](../skills/autoit-flow/SKILL.md)：完整操作手册与编码规范
- [docs/skills/autoit-flow/references/function-cookbook.md](../skills/autoit-flow/references/function-cookbook.md)：函数配方与参数传递示例
- [examples/reusable_functions.py](../../examples/reusable_functions.py)：可直接复制的可复用函数

如果 Agent 支持 skill 目录，把 `docs/skills/autoit-flow/` 复制或安装到它的 skill 目录即可
（在 DSH 项目中通常放到 `.dsh/skills/autoit-flow/`，然后重新加载 skill）。
Skill 中的命令示例以 Python API 为主；对于**能直接执行 Python 的 Agent**，通常通过一段调用
`autoit_flow.Runtime` 的 Python 脚本来操作桌面，而不是依赖外部 CLI 或 YAML 流程。

## 2. Skill 的核心原则

1. **观察优先，坐标兜底**：窗口/控件、OCR 文本、颜色匹配、YOLO 目标检测与 Agent 视觉优先；
   不要硬编码屏幕坐标。
2. **用 Python 函数复用**：重复步骤写成 `automation/` 下的有类型、单职责函数；没有流程引擎，
   不要使用 `af.flows`、YAML flow pack、`flow.run` 或 `flow.call`。
3. **语义参数**：函数输入用 `text`、`color`、`selector`、`rect`、`tolerance`、`occurrence`、
   `timeout_ms` 等语义参数，不传硬编码坐标。
4. **每次动作后验证**：重新截图 / OCR / 查窗口状态，不要假设操作生效。
5. **安全边界**：`process.start` / `process.kill` 需要 L2 白名单；遇到 `NEEDS_APPROVAL`
   请求用户放行。

## 3. Agent 工作循环

1. **See**：`af.windows.list(visible_only=True)`、`af.screen.shot()`、`af.ocr.read(...)`、`af.windows.tree(...)`、
   `af.detect.find(...)`（COCO 物体）。
2. **Decide**：用 OCR/颜色/selector/检测确定目标并取得屏幕坐标；通用 UI 按钮/文本优先 OCR/控件，物体目标用 `detect`。
3. **Act**：`af.input.click(...)` / `af.input.key(...)` / `af.input.type(...)` / `af.input.drag(...)`。
4. **Verify**：再次截图或 OCR，确认状态变化。
5. **Reuse**：任务重复时，把成功步骤写成规范函数（定位函数、动作函数、验证函数），放到
   `automation/` 模块并组合调用；用单元测试或真机脚本验证后复用。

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

更完整的函数与参数传递写法见 [02 API 与观察](<../02-commands/README.md>) 和
[03 代码与函数复用](<../03-code-reuse/README.md>)。
