# AutoIt Flow

[English](README.md) | 简体中文

AutoIt Flow 是一个 Python 库，为 Agent 提供 Windows 桌面上的**结构化观察与显式操作**能力。它面向 Agent 的使用者或配置者：你确定任务与边界，Agent 获得可靠观察并操作 Windows 应用的方式。

**术语说明：** **AI** 指更广的领域；**LLM** 指语言模型；**Agent** 指能够观察、决策并使用工具的系统。AutoIt Flow 是供 Agent 使用的库，本身不是 Agent，也不是 LLM。

## 部署与使用

- **离线包，方便部署。** 发布物提供便携包（`autoit-flow-portable-<version>-win64.zip`）和离线 wheel。便携包内含嵌入式 Python 运行时、全部依赖、AutoIt、YOLO 模型与 Agent skill；在 Windows 10/11 x64 上解压即可使用，无需联网，也无需单独安装 Python 或 AutoIt。若已有 Python 3.10 x64 环境，离线 wheel 可以在无网络环境安装相同的运行时。普通开发可使用标准 wheel 与源码。
- **随包提供 Agent skill。** `autoit-flow` Agent skill 是给 Agent 的实用操作手册：说明如何先观察、每次动作后验证、编写可复用函数，以及遵守权限边界。可将 skill 交给支持 skill 目录的 Agent，或让它阅读随包提供的 `SKILL.md`。skill 只是指导，不是安全边界或权限授权。
- **本地、显式控制。** 操作通过本地 Python API 完成；库不会替 Agent 做决定，也不包含 LLM。可选的热 Runtime 默认不启动，并且只监听回环地址。

## 安全与边界

让 Agent 直接操作电脑时，常见的担心是它在无人监督时点错控件、把内容输入到错误的窗口，或启动了不该启动的程序。AutoIt Flow 并不能消除这些风险。它通过显式 API、轨迹记录和权限闸门，让桌面自动化可以被限定范围和审查。

有帮助的机制：

- 只有你的脚本或 Agent 调用时，AutoIt Flow 才会执行操作；它不是自主控制器。
- 每个动作都会写入轨迹，便于回看 Agent 做了什么。
- `process.start` 与 `process.kill` 属于 L2 操作，必须由人预先配置 allowlist，否则以 `NEEDS_APPROVAL` 失败。
- Agent skill 会提醒 Agent 请求批准并验证动作，但它本身不授予权限。
- 可选的热 Runtime 需要显式启动，只监听回环地址；不要把端口暴露到网络。

它不能做什么：

- 键盘和鼠标操作是真实的 Windows 输入，会影响当前获得焦点的窗口；本库不是桌面沙箱。
- 它无法撤销其他应用中的更改，也不能替代 Windows 权限、备份或系统策略。

更稳妥的做法：把有风险或无人值守的任务放在独立的 Windows 账户、虚拟机或快照中；只授予任务所需的访问权限；前期有人监督地试运行；在处理重要数据前查看轨迹；只安装来自可信来源的 skill。

## 文档

完整文档见 [docs/README.md](docs/README.md)：

- [01 快速开始](docs/01-getting-started/README.md)：安装与部署细节。
- [02 API 与观察](docs/02-commands/README.md)：API 与观察原语。
- [04 Agent 使用](docs/04-agent/README.md)：如何把 skill 交给 Agent。
- [Agent skill](docs/skills/autoit-flow/SKILL.md)：面向 Agent 的完整操作手册。
- [实现契约](docs/reference/CONTRACTS.md)：模块、权限与协议的开发者参考。
