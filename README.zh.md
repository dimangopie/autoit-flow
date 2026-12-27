# AutoIt Flow

[English](README.md) | 简体中文

AutoIt Flow 是一个 Python 库，为 Agent 提供 Windows 桌面上的**结构化观察与显式操作**能力。它面向 Agent 的使用者或配置者：你确定任务与边界，Agent 获得可靠观察并操作 Windows 应用的方式。库不会自行决定动作，它本身也不是 Agent 或 LLM。

**术语说明：** **AI** 指更广的领域；**LLM** 指语言模型；**Agent** 指能够观察、决策并使用工具的系统。AutoIt Flow 是供 Agent 使用的库，本身不是 Agent，也不是 LLM。

## 部署与使用

- **🌱 离线包，方便部署。** 发布物提供便携包（`autoit-flow-portable-<version>-win64.zip`）和离线 wheel。需要完全自包含的文件夹时使用便携包；已有 Python 3.10 x64 时使用离线 wheel。两者都不需要联网。
- **随包提供 Agent skill。** `autoit-flow` Agent skill 是给 Agent 的实用操作手册：说明如何先观察、每次动作后验证、编写可复用函数，以及遵守权限边界。可将 skill 交给支持 skill 目录的 Agent，或让它阅读随包提供的 `SKILL.md`。skill 是文档，本身不会安装或运行任何东西。

## 环境与足迹 🌍

| 方式 | 代价 | 环境要求 | 对系统的影响 |
| --- | --- | --- | --- |
| 便携包 | 🌱 零碳排放 | Windows 10/11 x64；AutoIt v3 已内置；不需要 Python，也不需要联网 | 程序文件与运行时数据都留在解压后的文件夹中；删除该文件夹即可移除它们。 |
| 离线 wheel | ♻️ 碳循环 | Windows 10/11 x64；Python 3.10 x64；AutoIt v3 已内置 | 把 `autoit_flow` 安装到所选的 Python 环境；依赖已经内置在该包内。不需要联网。 |
| 标准 wheel | 🏭 高污染重工业 | Windows 10/11 x64；Python 3.10–3.12；AutoIt v3 已内置 | 把 `autoit_flow` 及其单独安装的依赖加入所选的 Python 环境。 |

*这些“代价”只是对“足迹”一词的玩笑，不是碳排放测算。*

- **AutoIt v3 依赖。** 桌面操作依赖 AutoIt v3（`AutoIt3.exe` 与标准 `Include\` UDF）。当前发布包内置 AutoIt 3.3.18；它不会安装到系统全局，也不需要单独安装 AutoIt。若要改用已有的 AutoIt 安装，可设置 `AF_AUTOIT` 或 `config.autoItPath`。
- **🌿 没有系统级安装项。** 不写入注册表，不安装 Windows 服务，不添加启动项，也不修改 PATH。VC++ 运行库 DLL 和 YOLO11n 模型也已经随包提供，无需另行安装。
- **运行时数据。** wheel 默认使用 `%APPDATA%\autoit-flow\`（可用 `AF_HOME` 覆盖），其中包含 `config.json`、`traces/`、`templates/`、`models/`、`screenshots/`、`logs/` 和 `tmp/`。便携包默认使用其文件夹内的 `data\`。截图、轨迹和日志会在这里累积。
- **进程与内存。** AutoIt 子进程在每次调用结束后退出；除非你主动启动可选的热 Runtime，否则不会有 AutoIt Flow 进程常驻。OCR 与 YOLO 模型在使用时加载到内存；热 Runtime 会一直保留模型直到停止，并且只监听回环地址。
- **网络。** 便携包和离线 wheel 不需要联网。标准 wheel 通过 pip 安装；随包的 YOLO11n 模型无需下载。
- **♻️ 清理。** 使用便携包时，如启动过热 Runtime 请先停止它，然后删除解压后的文件夹。使用 wheel 时，运行 `pip uninstall autoit-flow`；离线 wheel 会连同内置依赖一起移除，标准 wheel 则会在环境中留下单独安装的依赖。删除运行时数据目录即可移除数据。

## 文档

完整文档见 [docs/README.md](docs/README.md)：

- [01 快速开始](docs/01-getting-started/README.md)：安装与部署细节。
- [02 API 与观察](docs/02-commands/README.md)：API 与观察原语。
- [04 Agent 使用](docs/04-agent/README.md)：如何把 skill 交给 Agent。
- [Agent skill](docs/skills/autoit-flow/SKILL.md)：面向 Agent 的完整操作手册。
- [实现契约](docs/reference/CONTRACTS.md)：模块、权限与协议的开发者参考。
