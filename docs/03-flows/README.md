# 03 流程

流程（flow）把一串观察和动作沉淀为可校验、可复用、可分享的 YAML 包。

## 1. 流程包结构

```
examples/flows/<id>/
  manifest.json    # schemaVersion 1, id, name, version, status: draft|active, inputs[], outputs[], tags[]
  flow.yaml        # steps: [...], outputs: {...}
  README.md        # 可选：前置条件、分辨率、输入说明
```

`manifest.json` 的输入类型为 `string | number | boolean | json | path`。`flow.yaml` 的步骤字段：

- `id`、`action`（任意已注册动作，如 `screen.shot`、`ocr.find`、`input.click`、`flow.call`）
- `with`：动作参数，支持 `{{ inputs.x }}` 与 `{{ steps.<id>.<field> }}` 模板
- `save`：把某一步返回数据中的字段保存为别名，后续用 `steps.<id>.<alias>` 引用
- `when`：条件（例如 `when: "{{ steps.find.found }}"`）
- `retry` / `expect` / `onError`

## 2. 生命周期（Python API）

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.flows.validate("examples/flows/region-text"))
    print(af.flows.save("examples/flows/region-text", force=True))
    print(af.flows.dry_run("region-text", {"rect": [0, 0, 2560, 1600], "text": "开始"}))
    result = af.flows.run("region-text", {"rect": [0, 0, 2560, 1600], "text": "开始"})
    print(result["outputs"])
    print(af.flows.list())
    print(af.flows.show("region-text"))
    packed = af.flows.export("region-text", "region-text.flowpack")
    af.flows.import_pack(packed["path"], force=True)
```

`dry_run` 只解析输入和模板，不会操作桌面。流程保存到数据目录 `<数据目录>/flows/<id>/`；
`import_pack`/`export` 使用 `.flowpack`（zip）格式，并拒绝带路径穿越的包。

## 3. 复用：`flow.call`

把定位类步骤做成原子流程，再用 `flow.call` 组合。以随附的 `click-text` 为例：

```yaml
steps:
  - id: locate
    action: flow.call
    with:
      flowId: locate-text
      inputs:
        text: "{{ inputs.text }}"
        lang: "{{ inputs.lang }}"
        occurrence: "{{ inputs.occurrence }}"
    save:
      hit: outputs

  - id: click
    action: input.click
    with:
      x: "{{ steps.locate.hit.x }}"
      y: "{{ steps.locate.hit.y }}"
    when: "{{ steps.locate.hit.found }}"
```

`flow.call` 的步骤数据是 `{ flowId, ok, steps, outputs?, durationMs }`，因此 `save: { hit: outputs }`
后要读取 `steps.locate.hit.x` 等字段。不要把流程调用自身，避免循环。

## 4. 随附流程示例

| 流程 | 用途 |
| --- | --- |
| `desktop-check` | 只读检查：窗口列表 + 截图 + observe |
| `locate-text` / `locate-color` | 全屏截图 → OCR/颜色查找，输出屏幕坐标 |
| `click-text` / `click-color` | `flow.call` 复用定位流程并点击 |
| `region-text` / `region-color` | 选区截图 → OCR/颜色查找（`rect` 输入） |
| `draw-guess-pig` | Draw & Guess 草稿流程，需要重新校准坐标 |

## 5. 让流程更通用

- 输入尽量是语义参数：`text`、`color`、`selector`、`rect`、`tolerance`、`occurrence`，而不是固定 `x`/`y`。
- 先观察再动作：用 OCR/颜色/控件等观察步骤生成坐标，再传给 `input.*`。
- 用 `retry`/`wait.for` 处理加载窗口和动画，用 `expect` 校验后置条件。
- 实验中的流程标为 `draft`，测试通过后再改 `active`；详情见 [Agent skill](../skills/autoit-flow/SKILL.md)。

下一步：[04 Agent 使用](<../04-agent/README.md>)。
