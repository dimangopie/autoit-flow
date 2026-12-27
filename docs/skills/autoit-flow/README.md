# AutoIt Flow Agent Skill

Version: 0.8.1

This directory is the AutoIt Flow Agent skill. The main playbook for agents is [SKILL.md](SKILL.md);
this README describes the skill's features, file layout, and the standard and tools for packaging an
automation subproject as a distributable skill.

## Features

- Provides observation priority, locator priority, waiting/steady-state watch, semantic layout, hot
  Runtime, safety and code-reuse guidelines for Windows desktop automation.
- Provides copyable function recipes ([function-cookbook.md](references/function-cookbook.md)) and a
  custom vision callback reference ([opencv-callbacks.md](references/opencv-callbacks.md)).
- Provides a README validation script and a skill archive generation script for automation
  subprojects.

## Environment and Dependencies

- Running the examples in this skill requires `autoit-flow` (Python 3.10+) and the AutoIt/OCR/vision
  components it depends on.
- Optional: an interactive REPL such as IPython can be used during exploration; it is not required
  by the library, examples, validation, or packaging.
- The validation and build scripts `scripts/validate_skill.py` and `scripts/build_skill.py` use only
  the Python standard library and need no extra dependencies.

## Files and Scripts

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

- `SKILL.md`: the playbook used by agents.
- `README.md`: this document, which also describes the automation-subproject README standard.
- `references/`: function recipes and callback documents read on demand.
- `scripts/validate_skill.py`: validates an automation subproject's directory structure and
  README.md format.
- `scripts/build_skill.py`: after validation passes, generates a DSH-loadable skill archive.

## Automation-Project README Standard

Every automation subproject that uses autoit-flow should have a `README.md` at its root. It is both
project documentation and the manifest used to generate the skill. The README must include
`version`.

### YAML front matter

The README must start with YAML front matter delimited by `---` and must contain the following four
fields:

```yaml
---
name: <kebab-case-name>
version: <version>
description: "<one-line description>"
entry: scripts/<entry>.py
---
```

- `name`: required; use kebab-case (lowercase letters/digits joined by `-`). It is used both as the
  generated `SKILL.md`'s `name` and as part of the zip filename.
- `version`: required; use only letters, digits and `.`, `_`, `+`, `-`. It is used in the zip
  filename and for version tracking.
- `description`: required; a single-line string used as the DSH skill trigger description.
- `entry`: required; a relative path under the project's `scripts/` that points to an entry script
  that actually exists.
- Front matter values support plain single-line, single-quoted or double-quoted strings; multi-line
  YAML values are not supported.

### Required Sections

The README body must contain these `##` level-2 headings in the following order, and each section
must have actual content:

1. `## Features`
2. `## Environment and Dependencies`
3. `## Script List`
4. `## Usage Example`
5. `## Input and Output`
6. `## Safety and Permissions`
7. `## Limitations`

Additional sections may be added; a `##` inside a code block is not mistaken for a section. A
copyable template:

```markdown
---
name: <kebab-case-name>
version: <version>
description: "<one-line description>"
entry: scripts/<entry>.py
---
# <Title>

## Features
Describe what this automation project does and what scenarios it fits.

## Environment and Dependencies
Describe prerequisite conditions such as the OS, software versions, autoit-flow version, and
accounts/permissions.

## Script List
List the entry script and main helpers, for example `scripts/main.py` and `automation/helper.py`.

## Usage Example
Give the actual run commands or call sequence.

## Input and Output
Describe input parameters, the files/data used, and output files or return values.

## Safety and Permissions
Describe what will be clicked/typed/started, which permissions are required, and any destructive
operations.

## Limitations
Describe known limitations, unsupported scenarios, and tested resolutions/DPI.
```

### Directory Structure

An automation subproject must contain the following directories (`release/` does not need to exist
in advance):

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

## Validation and Build

Run from the repository root (replace `<project>` with the automation subproject directory):

```powershell
python docs/skills/autoit-flow/scripts/validate_skill.py <project>
python docs/skills/autoit-flow/scripts/build_skill.py <project>
```

`validate_skill.py` exits with code 0 on success and 1 on failure, and prints missing directories,
README field/section errors, or entry-script errors; use `--json` for machine-readable results.

`build_skill.py` first runs the same validation and, on success, generates:

```text
<project>/release/skill-<name>-<version>.zip
```

The archive root contains:

```text
SKILL.md              # generated from README (name/description front matter + README body)
README.md
automation/
scripts/
templates/
docs/
```

`tests/` and `release/` are not packaged; cache files such as `__pycache__/`, `.pyc` are also
skipped. The generated `SKILL.md` meets the basic DSH skill requirements: a root `SKILL.md` with
`name`/`description` YAML front matter. `build_skill.py` accepts `--output <path>` to override the
default output path.

## Usage Example

```powershell
# 1. Validate the automation subproject
python docs/skills/autoit-flow/scripts/validate_skill.py path\to\my-automation

# 2. Build the distributable skill archive
python docs/skills/autoit-flow/scripts/build_skill.py path\to\my-automation

# Output: path\to\my-automation\release\skill-<name>-<version>.zip
```

## Limitations

- The scripts only validate the fixed directories/README standard above; they do not run the
  project's unit tests or verify the actual functionality of scripts.
- The archive uses a whitelist: it contains only README, the generated SKILL.md, `automation/`,
  `scripts/`, `templates/` and `docs/`; other files at the project root are not packaged.
- `entry` must be under `scripts/`, otherwise validation fails; the generated package includes only
  whitelisted directories such as `scripts/`, ensuring the entry script is packaged.
