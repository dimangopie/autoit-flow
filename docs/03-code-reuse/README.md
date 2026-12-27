# 03 Code and Function Reuse

AutoIt Flow achieves reuse through ordinary Python code/functions: repeated operations are distilled into functions that an Agent writes, imports, and composes according to the skill guidelines.
For users and Agents, an **action** refers to a capability composed of one or more **commands** and mapped to a reusable function
(such as `click_text`); a `command` is a single low-level call, and a `handler` is its implementation. `af.action_names()` returns the registered command names.

## 1. Why functions

- Python has type checking, IDE completion, unit tests, and conditionals/loops/exception handling, which suits expressing complex logic and function composition.
- Functions can be reused directly by scripts, tests, and Agents.
- Debug information, intermediate results, and screenshots are ordinary Python objects and can be traced with `af.traces`.

## 2. Recommended structure

AutoIt Flow is usually not the main project but a subproject under it, placed in a separate folder with a fixed name,
`autoit-flow/` (using a hyphen to avoid a name clash with the installed `autoit_flow` package). Templates, scripts,
related documentation (software manuals, script usage guides), automation functions, and tests all go in this subproject, each in its own folder:

```
main_project/
└── autoit-flow/               # fixed subproject folder, not the main project itself
    ├── README.md
    ├── release/
    │   └── skill-<name>-<version>.zip   # generated skill zip
    ├── automation/
    │   ├── __init__.py
    │   ├── common.py          # find_text / click_text / find_color / click_color / verify_*
    │   └── yourapp.py         # app functions built on common
    ├── scripts/
    │   └── do_task.py         # compose functions to complete a task
    ├── templates/             # many template files (can be grouped by app/state)
    ├── docs/
    │   ├── apps/              # software manuals: UI/state diagrams, element patterns, resolution/DPI, notes
    │   └── scripts/           # script usage guides: purpose, inputs, steps, limitations
    └── tests/
        └── test_common.py     # unit tests with synthetic images or a fake Runtime
```

Templates, scripts, and documentation each have their own folder, and all belong inside the `autoit-flow/` subproject rather than being
scattered in the main project root. Templates are recommended to point at the subproject via `Runtime(data_dir=Path(__file__).resolve().parents[1])`
so that `af.template.*` uses `autoit-flow/templates/` (the default `Runtime()` uses
`%APPDATA%\autoit-flow\templates`). Task scripts run from `scripts/`, or add the subproject directory to
`PYTHONPATH` before importing `automation/`.

`README.md` is written according to the README standard of the autoit-flow skill (the front matter requires `name`, `version`,
`description`, `entry`, plus the fixed sections); validate it with the skill's `scripts/validate_skill.py`, and
use `scripts/build_skill.py` to generate `release/skill-<name>-<version>.zip`. See the
[skill README](../skills/autoit-flow/README.md) for the full standard.

`examples/reusable_functions.py` is a minimal implementation you can copy directly; `examples/action_template.py`
is a shorter action function template (using `watch.wait` to wait for state instead of a fixed `sleep`).

## 3. Function guidelines (summary)

For the full playbook, see the [Agent skill](../skills/autoit-flow/SKILL.md).

1. One function does one thing: locate functions only observe and return a hit; click functions call the locate function and then click; verify functions observe again.
2. The first parameter is `af: Runtime` (or put the Runtime in a small class), and the remaining semantic parameters are keyword-only.
3. Use semantic parameters for inputs: `text`, `color`, `selector`, `rect`, `tolerance`, `lang`, `occurrence`,
   `timeout_ms`; do not hard-code `x`/`y` in general functions.
4. Locate functions prefer `watch.wait` / `watch.iter` to observe and wait, and raise `AfError` on timeout (such as `TARGET_NOT_FOUND`),
   with `hint`/`details` attached.
5. Return structured evidence (`screenX/screenY`, `bbox`, `shot`, etc.); callers use the coordinates produced by observation directly.
6. Reuse through composition: `click_text` calls `find_text` and passes the returned hit as an argument to `click_hit`; app scripts then call `click_text`/`find_color`/`verify_text`.
7. Functions with side effects must perform post-condition verification; prefer observing state over time-based triggering; a fixed `sleep` is still acceptable
   in scenarios such as backoff and animation timing, and is not strictly forbidden.
8. In the docstring, document preconditions, return values, exceptions, side effects, and the tested resolutions and DPI.

## 4. Function composition example (argument passing)

```python
from autoit_flow import Runtime
from automation.common import click_text, find_color, find_text

with Runtime() as af:
    af.windows.activate(process="YourApp.exe")
    click_text(af, "Settings")
    hit = find_color(af, "#3498db", rect={"x": 800, "y": 450, "width": 500, "height": 300})
    click_hit(af, hit)
    assert find_text(af, "Saved", timeout_ms=5000)["found"]
```

For complete reusable implementations of region screenshot + color / region screenshot + text / object detection, see the
[function cookbook](../skills/autoit-flow/references/function-cookbook.md). Functions do not introduce any implicit data chain:
the caller stores the data it needs in a variable and explicitly passes it as an argument to the next function.

Next: [04 Agent Usage](<../04-agent/README.md>).
