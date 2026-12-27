# 03 代码与函数复用

AutoIt Flow **不提供流程引擎**：没有 YAML/JSON flow pack，也没有 `af.flows`、`flow.run` 或 `flow.call`。
重复的操作应沉淀为普通的 **Python 代码/函数**，由 Agent 按 skill 规范编写、导入和组合。
面向用户和 Agent 时，**动作（action）** 指一组**指令（command）** 组合成、对应可复用函数的能力
（如 `click_text`）；`command` 是单条底层调用，`handler` 是其实现。保留 `af.action_names()` 名称。

## 1. 为什么要用函数而不是流程 DSL

- Python 有类型检查、IDE 补全、单元测试、条件/循环/异常处理，表达复杂逻辑和函数组合比 YAML 更自然。
- 函数可以直接被脚本、测试和 Agent 复用，无需额外的 manifest/模板/执行引擎。
- 调试信息、中间结果和截图都是普通 Python 对象，配合 `af.traces` 可追溯。

## 2. 推荐结构

AutoIt Flow 通常不是主项目，而是主项目下的一个子项目，放在固定名称的独立文件夹
`autoit-flow/` 中（使用连字符，避免和已安装的 `autoit_flow` 包重名）。模板、脚本、
相关文档（软件说明书、脚本使用说明）、自动化函数和测试都放在这个子项目里，并各自
使用独立文件夹：

```
main_project/
└── autoit-flow/               # 固定子项目文件夹，不是主项目本身
    ├── README.md
    ├── release/
    │   └── skill-<name>-<version>.zip   # generated skill zip
    ├── automation/
    │   ├── __init__.py
    │   ├── common.py          # find_text / click_text / find_color / click_color / verify_*
    │   └── yourapp.py         # 基于 common 的应用函数
    ├── scripts/
    │   └── do_task.py         # 组合函数完成一次任务
    ├── templates/             # 大量模板文件（可按应用/状态分组）
    ├── docs/
    │   ├── apps/              # 软件说明书：界面/状态图、元素规律、分辨率/DPI、注意事项
    │   └── scripts/           # 脚本使用说明：用途、输入、步骤、限制
    └── tests/
        └── test_common.py     # 合成图片或 fake Runtime 单测
```

模板、脚本和文档各自独立成文件夹，且都归属在 `autoit-flow/` 子项目内，不散落在
主项目根目录。模板建议通过 `Runtime(data_dir=Path(__file__).resolve().parents[1])`
指向子项目，让 `af.template.*` 使用 `autoit-flow/templates/`（默认 `Runtime()` 使用
`%APPDATA%\autoit-flow\templates`）。任务脚本从 `scripts/` 运行或把子项目目录加入
`PYTHONPATH` 后导入 `automation/`。

`README.md` 按 autoit-flow skill 的 README 标准编写（front matter 必填 `name`、`version`、
`description`、`entry`，加固定章节）；可用 skill 的 `scripts/validate_skill.py` 校验，
`scripts/build_skill.py` 生成 `release/skill-<name>-<version>.zip`。完整标准见
[skill README](../skills/autoit-flow/README.md)。

`examples/reusable_functions.py` 是一份可直接复制的最小实现；`examples/action_template.py`
是更短的动作函数模板（用 `watch.wait` 等待状态，而不是固定 `sleep`）。

## 3. 函数规范（摘要）

完整 playbook 见 [Agent skill](../skills/autoit-flow/SKILL.md)。

1. 一个函数只做一件事：定位函数只观察并返回命中；点击函数调用定位函数再点击；验证函数重新观察。
2. 第一个参数为 `af: Runtime`（或把 Runtime 放在小类里），其余语义参数使用 keyword-only。
3. 输入用语义参数：`text`、`color`、`selector`、`rect`、`tolerance`、`lang`、`occurrence`、
   `timeout_ms`；不要在通用函数里写死 `x`/`y`。
4. 定位函数优先用 `watch.wait` / `watch.iter` 观察并等待，超时抛出 `AfError`（如 `TARGET_NOT_FOUND`），
   并附带 `hint`/`details`。
5. 返回结构化证据（`screenX/screenY`、`bbox`、`shot` 等）；调用方直接使用观察产生的坐标。
6. 通过调用组合复用：`click_text` 调 `find_text` 并把返回的命中结果作为参数传给 `click_hit`；应用脚本再调 `click_text`/`find_color`/`verify_text`。
7. 有副作用的函数要做后置验证；建议减少使用时间间隔做触发，优先观察状态；固定 `sleep` 在退避、
   动画时序等场景仍可使用，不强制禁止。
8. 在 docstring 中写清前提、返回值、异常、副作用以及测试过的分辨率和 DPI。

## 4. 函数组合示例（参数传递）

```python
from autoit_flow import Runtime
from automation.common import click_text, find_color, find_text

with Runtime() as af:
    af.windows.activate(process="YourApp.exe")
    click_text(af, "设置")
    hit = find_color(af, "#3498db", rect={"x": 800, "y": 450, "width": 500, "height": 300})
    click_hit(af, hit)
    assert find_text(af, "已保存", timeout_ms=5000)["found"]
```

选区截图 + 颜色 / 选区截图 + 文本 / 目标检测的完整可复用实现见
[函数配方](../skills/autoit-flow/references/function-cookbook.md)。函数之间不引入任何隐式数据链：
需要的数据由调用方保存在变量中，再作为参数显式传给下一个函数。

下一步：[04 Agent 使用](<../04-agent/README.md>)。
