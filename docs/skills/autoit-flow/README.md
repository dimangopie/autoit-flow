# AutoIt Flow Agent Skill

Version: 0.8.1

本目录是 AutoIt Flow 的 Agent skill。给 Agent 的主体 playbook 是 [SKILL.md](SKILL.md)；本 README
说明 skill 的功能、文件组成，以及把自动化子项目打包成可分发 skill 的标准和工具。

## 功能

- 提供 Windows 桌面自动化的观察优先级、定位优先级、等待/稳态监听、语义布局、热 Runtime、
  安全与代码复用规范。
- 提供可复制的函数配方（[function-cookbook.md](references/function-cookbook.md)）和自定义
  视觉回调参考（[opencv-callbacks.md](references/opencv-callbacks.md)）。
- 提供自动化子项目的 README 校验脚本和 skill 压缩包生成脚本。

## 环境与依赖

- 运行 skill 中的示例需要安装 `autoit-flow`（Python 3.10+）及它依赖的 AutoIt/OCR/视觉组件。
- 校验和生成脚本 `scripts/validate_skill.py`、`scripts/build_skill.py` 只使用 Python 标准库，
  不需要额外安装依赖。

## 文件与脚本

```text
docs/skills/autoit-flow/
├── SKILL.md
├── README.md
├── references/
│   ├── function-cookbook.md
│   └── opencv-callbacks.md
└── scripts/
    ├── validate_skill.py
    └── build_skill.py
```

- `SKILL.md`：Agent 使用的 playbook。
- `README.md`：本说明文档，也是自动化子项目 README 标准的说明。
- `references/`：按需读取的函数配方和回调文档。
- `scripts/validate_skill.py`：校验自动化子项目的目录结构和 README.md 格式。
- `scripts/build_skill.py`：校验通过后生成 DSH 可加载的 skill 压缩包。

## 自动化子项目 README 标准

每个使用 autoit-flow 的自动化子项目，根目录应包含 `README.md`。它既是项目说明，也是生成
skill 的清单。README 必须包含 `version`。

### YAML front matter

README 必须以 `---` 包裹的 YAML front matter 开始，且包含以下四个字段：

```yaml
---
name: <kebab-case-name>
version: <version>
description: "<one-line description>"
entry: scripts/<entry>.py
---
```

- `name`：必填；用 kebab-case（小写字母/数字，用 `-` 连接）。它同时作为生成的
  `SKILL.md` 的 `name` 和 zip 文件名的一部分。
- `version`：必填；只使用字母、数字和 `.`、`_`、`+`、`-`。它用于 zip 文件名和版本追踪。
- `description`：必填；单行字符串，用于 DSH skill 的触发说明。
- `entry`：必填；项目内 `scripts/` 下的相对路径，指向实际存在的入口脚本。
- front matter 的值支持普通单行、单引号或双引号字符串；不支持多行 YAML 值。

### 固定章节

README 正文必须按以下顺序包含这些 `##` 二级标题，且每个章节有实际内容：

1. `## 功能`
2. `## 环境与依赖`
3. `## 脚本清单`
4. `## 使用示例`
5. `## 输入输出`
6. `## 安全与权限`
7. `## 限制`

可额外增加其他章节；代码块中的 `##` 不会被误认为章节。一个可复制的模板：

```markdown
---
name: <kebab-case-name>
version: <version>
description: "<one-line description>"
entry: scripts/<entry>.py
---
# <Title>

## 功能
说明这个自动化项目做什么、适合什么场景。

## 环境与依赖
说明操作系统、软件版本、autoit-flow 版本、账号/权限等前置条件。

## 脚本清单
列出入口脚本和主要 helper，例如 `scripts/main.py`、`automation/helper.py`。

## 使用示例
给出实际运行命令或调用顺序。

## 输入输出
说明输入参数、使用的文件/数据以及输出文件或返回值。

## 安全与权限
说明会点击/输入/启动什么、需要哪些权限、有哪些破坏性操作。

## 限制
说明已知限制、不支持的场景和测试过的分辨率/DPI。
```

### 目录结构

自动化子项目必须包含以下目录（`release/` 不要求预先存在）：

```text
<main_project>/<sub_project>/
├── README.md
├── release/
│   └── skill-<name>-<version>.zip
├── automation/           # importable helpers
├── scripts/              # task entry scripts
├── templates/            # templates grouped by app/page/state
├── docs/
│   ├── apps/
│   └── scripts/
└── tests/                # unit tests; not packaged
```

## 校验与生成

在仓库根目录执行（把 `<project>` 换成自动化子项目目录）：

```powershell
python docs/skills/autoit-flow/scripts/validate_skill.py <project>
python docs/skills/autoit-flow/scripts/build_skill.py <project>
```

`validate_skill.py` 成功时退出码为 0，失败时退出码为 1，并打印缺失目录、README 字段/章节错误
或入口脚本错误；用 `--json` 可得到机器可读结果。

`build_skill.py` 会先运行同一套校验，成功后生成：

```text
<project>/release/skill-<name>-<version>.zip
```

压缩包根目录包含：

```text
SKILL.md              # generated from README (name/description front matter + README body)
README.md
automation/
scripts/
templates/
docs/
```

`tests/` 和 `release/` 不会被打包；`__pycache__/`、`.pyc` 等缓存文件也会被跳过。生成的
`SKILL.md` 符合 DSH skill 的基本要求：根目录 `SKILL.md`，带 `name`/`description` YAML
front matter。`build_skill.py` 可用 `--output <path>` 覆盖默认输出路径。

## 使用示例

```powershell
# 1. 校验自动化子项目
python docs/skills/autoit-flow/scripts/validate_skill.py path\to\my-automation

# 2. 生成可分发的 skill 压缩包
python docs/skills/autoit-flow/scripts/build_skill.py path\to\my-automation

# 输出：path\to\my-automation\release\skill-<name>-<version>.zip
```

## 限制

- 脚本只校验上述固定目录/README 标准，不会执行项目的单元测试或验证脚本的实际功能。
- 压缩包采用白名单：只包含 README、自动生成的 SKILL.md、`automation/`、`scripts/`、
  `templates/`、`docs/`；项目根目录下的其他文件不会被打包。
- `entry` 必须位于 `scripts/` 下，否则校验会失败；生成包只收录 `scripts/` 等白名单目录，确保入口
  脚本会被打包。
