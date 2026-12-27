# AutoIt Flow

English | [Chinese](README.zh.md)

AutoIt Flow is a Python library that gives an Agent **structured observation and explicit actions** on the Windows desktop. It is for people who use or configure an Agent: you define the task and the boundaries; the Agent gets a reliable way to observe and operate Windows applications.

**Terminology:** **AI** is the broader field; **LLM** is a language model; **Agent** is the system that observes, decides, and uses tools. AutoIt Flow is a library for Agents, not an Agent or an LLM itself.

## Deployment and use

- **Offline packages for easy deployment.** Release artifacts include a portable package (`autoit-flow-portable-<version>-win64.zip`) and an offline wheel. The portable package contains an embedded Python runtime, all dependencies, AutoIt, the YOLO model, and the Agent skill; extract it on Windows 10/11 x64 and it works without internet access or a separate Python/AutoIt installation. If you already manage a Python 3.10 x64 environment, the offline wheel installs the same runtime there without network access. The standard wheel and source are available for normal development.
- **A bundled Agent skill.** The `autoit-flow` Agent skill is a practical playbook for your Agent: it explains how to observe first, verify actions, write reusable functions, and respect permission boundaries. Give the skill to an Agent that supports skill folders, or point it at the bundled `SKILL.md`. The skill is guidance, not a security boundary.
- **Local, explicit control.** Operations run through a local Python API. The library does not choose actions by itself and contains no LLM. The optional hot Runtime is off by default and listens only on loopback.

## Safety and boundaries

A common concern about letting an Agent operate a computer is that it may click the wrong control, type into the wrong window, or launch an unintended program when no one is watching. AutoIt Flow does not remove that risk. It provides an explicit API, traces, and permission gates so that desktop automation can be scoped and reviewed.

What helps:

- AutoIt Flow does nothing until your script or Agent calls it. It is not an autonomous controller.
- Every action is written to a trace, so you can review what the Agent did.
- `process.start` and `process.kill` are L2 operations and require a human-configured allowlist; otherwise they fail with `NEEDS_APPROVAL`.
- The Agent skill teaches the Agent to ask for approval and verify actions; it does not grant permissions itself.
- The optional hot Runtime is opt-in and loopback-only. Do not expose its port to a network.

What it does not do:

- Keyboard and mouse actions are real Windows input. They can affect whichever window has focus; the library is not a sandbox for your desktop.
- It cannot undo changes made in other applications and is not a substitute for Windows permissions, backups, or system policies.

For safer use, run risky or unattended work in a dedicated Windows account, VM, or snapshot; grant only the access the task needs; supervise early runs; review traces before letting an Agent work on important data; and install only skills from sources you trust.

## Documentation

The full documentation is in [docs/README.md](docs/README.md):

- [01 Getting started](docs/01-getting-started/README.md): installation and deployment details.
- [02 API and observation](docs/02-commands/README.md): the API and observation primitives.
- [04 Agent usage](docs/04-agent/README.md): how to give the skill to an Agent.
- [Agent skill](docs/skills/autoit-flow/SKILL.md): the complete Agent-facing playbook.
- [Implementation contracts](docs/reference/CONTRACTS.md): developer reference for modules, permissions, and protocols.
