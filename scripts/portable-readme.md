# AutoIt Flow 便携发布包 __VERSION__ (Windows x64)

解压到任意目录即可使用，无需安装 Python、AutoIt、VC++ 运行库或 OCR 模型。

## 快速开始

1. 运行 `run.cmd example.py`（等价于 `python\python.exe example.py`）。
2. 写自己的脚本：

   ```python
   from autoit_flow import Runtime

   with Runtime() as af:
       shot = af.screen.shot()
       print(af.ocr.read(image=shot["path"])["text"])
   ```

3. 用 `run.cmd your_script.py` 执行。

## 包内内容

- `python\`：嵌入式 Python __PYVERSION__ x64 + 项目与全部依赖
- `autoit\AutoIt3.exe` 与 `autoit\Include\`：AutoIt v3 解释器及标准 UDF 库
- `data\models\yolo11n.onnx`：预置 YOLO 模型
- `skill\autoit-flow\`：Agent skill（`SKILL.md` 与参考手册）
- `docs\`、`README.md`：完整离线文档
- `examples\`：决策循环、随机测试、可复用函数示例
- `wheel\`：本项目的 Windows x64 wheel

## 环境约定

启动时 `sitecustomize.py` 会自动设置：

- `AF_HOME=%便携目录%\data`
- `AF_AUTOIT=%便携目录%\autoit\AutoIt3.exe`

如外部已设置同名环境变量，则保留外部值。数据、模板、截图、日志、trace 都保存在
`data\` 下，删除该目录即可重置。

## 能力说明

- OCR：RapidOCR（PaddleOCR PP-OCRv4 中英文模型，随 rapidocr 包内置，离线可用）。
- 检测：默认 YOLO11n，模型已预置；其他模型首次调用时按需下载到 `data\models`。
- UIA：通过 AutoIt COM 直接调用 IUIAutomation，无需额外安装。
- 屏幕/窗口/键鼠/进程/窗口查询/模板匹配：随包即用。
- 语义布局：`af.layout.analyze/find`（基于 RapidOCR + 几何启发式，无需额外模型）。
- 热 Runtime：`run.cmd -m autoit_flow.remote_daemon` 启动一次，其他脚本用
  `from autoit_flow.remote import connect` 共享同一个 Runtime。

## 权限

`process.start` 等 L2 动作需要在配置中放行（见 `docs\skills\autoit-flow\SKILL.md` 的 Safety 章节与
`docs\reference\CONTRACTS.md` 的权限章节；用 `af.config.allow_l2(...)` 配置）。

## 故障排查

- 如果从网络下载后 Windows 阻止运行，右键压缩包 -> 属性 -> 解除锁定，再解压。
- 便携包只支持 Windows 10/11 x64；不要移到 32 位系统或 ARM 设备。
- 若杀毒软件拦截 AutoIt，请将解压目录加入白名单；AutoIt 本身是 AutoIt v3 官方解释器（见 `autoit\NOTICE.txt`）。
- 自检失败可运行 `run.cmd example.py`，或查看 `data\logs`。
