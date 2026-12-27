# AutoIt Flow

English | [Chinese](README.zh.md)

AutoIt Flow is a Python library that gives an Agent **structured observation and explicit actions** on the Windows desktop. It is for people who use or configure an Agent: you define the task and the boundaries; the Agent gets a reliable way to observe and operate Windows applications. The library does not choose actions by itself and is not an Agent or an LLM.

**Terminology:** **AI** is the broader field; **LLM** is a language model; **Agent** is the system that observes, decides, and uses tools. AutoIt Flow is a library for Agents, not an Agent or an LLM itself.

## Deployment and use

- **🌱 Offline packages for easy deployment.** Release artifacts include a portable package (`autoit-flow-portable-<version>-win64.zip`) and an offline wheel. Use the portable package for a self-contained folder; use the offline wheel when you already have Python 3.10 x64. Both work without network access.
- **A bundled Agent skill.** The `autoit-flow` Agent skill is a practical playbook for your Agent: it explains how to observe first, verify actions, write reusable functions, and respect permission boundaries. Give it to an Agent that supports skill folders, or point it at the bundled `SKILL.md`. The skill is documentation; it does not install or run anything by itself.

## Environment and footprint 🌍

| Option | Eco label | Requirements | Footprint |
| --- | --- | --- | --- |
| Portable package | 🌱 Zero carbon emissions | Windows 10/11 x64; AutoIt v3 bundled; no Python or network needed | Program files and runtime data stay inside the extracted folder; delete the folder to remove them. |
| Offline wheel | ♻️ Carbon cycle | Windows 10/11 x64; Python 3.10 x64; AutoIt v3 bundled | Adds `autoit_flow` to the chosen Python environment; its dependencies are vendored inside the package. No network needed. |
| Standard wheel | 🏭 High-pollution heavy industry | Windows 10/11 x64; Python 3.10–3.12; AutoIt v3 bundled | Adds `autoit_flow` and its separately installed dependencies to the chosen Python environment. |

*The eco labels are a playful take on “footprint”, not a carbon measurement.*

- **AutoIt v3 dependency.** Desktop execution requires AutoIt v3 (`AutoIt3.exe` and the standard `Include\` UDFs). Release packages bundle AutoIt 3.3.18; it is not installed system-wide, and no separate AutoIt installation is required. To use an existing AutoIt installation instead, set `AF_AUTOIT` or `config.autoItPath`.
- **🌿 No system-level installation.** AutoIt Flow does not write registry entries, install Windows services, add startup entries, or change PATH. The VC++ runtime DLLs and the YOLO11n model are also bundled; no separate installation is needed.
- **Runtime data.** The wheels use `%APPDATA%\autoit-flow\` by default (`AF_HOME` overrides it) for `config.json`, `traces/`, `templates/`, `models/`, `screenshots/`, `logs/`, and `tmp/`. The portable package uses `data\` inside its folder by default. Screenshots, traces, and logs accumulate there.
- **Processes and memory.** AutoIt subprocesses end when each call finishes; no AutoIt Flow process stays resident unless you start the optional hot Runtime. OCR and YOLO models load into memory when used; the hot Runtime keeps them loaded until stopped and listens only on loopback.
- **Network.** The portable package and offline wheel need no network. The standard wheel is installed with pip; its bundled YOLO11n model is used without a download.
- **♻️ Cleanup.** For the portable package, stop the hot Runtime if you started it, then delete the extracted folder. For wheels, run `pip uninstall autoit-flow`; the offline wheel removes its vendored dependencies with it, while the standard wheel leaves its separately installed dependencies behind. Delete the data directory to remove runtime data.

## Documentation

The full documentation is in [docs/README.md](docs/README.md):

- [01 Getting started](docs/01-getting-started/README.md): installation and deployment details.
- [02 API and observation](docs/02-commands/README.md): the API and observation primitives.
- [04 Agent usage](docs/04-agent/README.md): how to give the skill to an Agent.
- [Agent skill](docs/skills/autoit-flow/SKILL.md): the complete Agent-facing playbook.
- [Implementation contracts](docs/reference/CONTRACTS.md): developer reference for modules, permissions, and protocols.
