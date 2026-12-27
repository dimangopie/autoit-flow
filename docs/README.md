# AutoIt Flow Documentation

AutoIt Flow lets Agents or Python programs reliably operate the Windows desktop through **structured observation + controlled atomic actions + reusable code**.
This directory is the documentation table of contents: each topic lives in its own folder; just read them in numbered order.

## Documentation index

```
docs/
  README.md                  ← you are here (table of contents)
  01-getting-started/         ← installation, first run, first reusable function
  02-commands/                ← Python Runtime API, observation primitives, and function arguments
  03-code-reuse/              ← function guidelines, code reuse, and argument passing
  04-agent/                   ← how an Agent uses the skill
  skills/autoit-flow/         ← Agent skill and recipes shipped with the project
  reference/CONTRACTS.md      ← module contracts (developer reference)
```

| Chapter | Contents |
| --- | --- |
| [01 Getting Started](01-getting-started/README.md) | Environment requirements, installation, first run, first reusable function |
| [02 API and Observation](02-commands/README.md) | Runtime namespaces, windows/input/process, color/OCR/semantic layout/YOLO detection observation primitives, optional hot Runtime |
| [03 Code and Function Reuse](03-code-reuse/README.md) | Function guidelines, module organization, argument passing and function composition |
| [04 Agent Usage](04-agent/README.md) | Agent work loop, how to use the skill, observation-first principles |
| [Agent skill](skills/autoit-flow/SKILL.md) | Complete playbook shipped with the project (including coding guidelines) |
| [Skill Notes and Packaging](skills/autoit-flow/README.md) | Skill features, automation subproject README standard, directory validation, and skill archive generation scripts |
| [Function Cookbook](skills/autoit-flow/references/function-cookbook.md) | Recipes for OCR/color/semantic layout/hot Runtime/YOLO detection/regions/function reuse |
| [Example functions](../examples/reusable_functions.py) | Copyable locate/click helpers |
| [Implementation Contracts](reference/CONTRACTS.md) | Module interfaces and protocols (developer reference) |

## Recommended reading path

- **First time using it**: read in order [01 Getting Started](01-getting-started/README.md) → [02 API and Observation](02-commands/README.md) → [03 Code and Function Reuse](03-code-reuse/README.md).
- **Having an Agent operate the desktop**: read [04 Agent Usage](04-agent/README.md), and give `skills/autoit-flow/` to the Agent.
- **Contributing to development**: read [Implementation Contracts](reference/CONTRACTS.md).
