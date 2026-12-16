# Web UI 原型（结果窗口）

独立实验，**不影响现有的 Tk 版 `ask_screen.py`**。目标是用 pywebview + 本地 HTML/CSS/JS 复刻结果窗口，验证：

- 现有视觉 token（浅色/深色）在 Web 上是不是更像"正经软件"
- markdown / 代码块 / 表格排版、复制代码、追问、选中引用在 Web 里是否顺手
- 动效上限：主题切换过渡、流式光标、按钮反馈、抽屉玻璃效果、Toast
- pywebview（WebView2）在这台机器上的表现和限制

截图 / 演示数据是假的，不调用 DeepSeek，不读写 `data/` 目录。

## 截图

深色 / 浅色 / 设置抽屉（玻璃效果）：

![深色](screenshots/dark.png)
![浅色](screenshots/light.png)
![设置抽屉](screenshots/glass-drawer.png)

## 运行

依赖只有 `pywebview`（Windows 上使用系统自带的 WebView2）：

```powershell
python -m pip install pywebview
python webui\prototype.py
```

自动化检查（开真实窗口跑一遍并截图）：

```powershell
python webui\prototype.py --selftest --shots D:\temp\webui_shots
```

会检查：初始伪流式渲染、markdown 标题/表格/代码块、复制代码到剪贴板、主题切换、设置抽屉、选中文字引用、追问、中途停止，并输出 JSON。

加 `--debug` 可以打开 WebView2 开发者工具（右键检查元素）。

## 已实现

- 自定义无边框标题栏（拖动区使用 pywebview 的 `.pywebview-drag-region`，最小化/最大化/关闭走 Python API）
- 工具条：状态点/文字（流式计时、完成后的 token 统计）、成就占位、模型名、历史/复制/朗读/设置
- 正文：`marked` 渲染 markdown，`highlight.js` 代码高亮，代码块复制按钮（成功变 ✓）
- 流式输出：Python 每次推一小段文本，前端按帧重排并自动跟随到底部
- 选中文字 → 浮动「引用」→ 输入区引用条；发送时把引用并进问题
- 设置抽屉（液态玻璃示例）：主题、字号、动效开关
- Toast、按钮按压、抽屉滑入、主题切换过渡（View Transition API）
- 追问 / 停止生成（发送键变停止方块）

## 与正式版的关系

这个目录只是一个独立原型。若要继续推进，建议按这个顺序：

1. 等设计方向确定后，把结果窗口的真实数据接进来（流式 token 从 Python 推送、`evaluate_js` 改成批量推送）
2. 再迁移设置 / 历史 / 成就等窗口
3. 截图遮罩（CaptureOverlay）、托盘、全局快捷键继续留 Win32/Python，不迁 Web

需要注意的点：

- 多进程/线程架构：真实版里如果保留 Tk 做截图遮罩，Tk 主循环和 pywebview 主循环不能塞在同一线程；更稳妥是"Python 后端进程 + WebView 窗口进程"。
- WebView2 在 Win11 自带；Win10 需要 Bootstrapper 或带 Runtime。
- 打包时要用 PyInstaller 收集 `webui` 目录（`--add-data "webui;webui"`）和 webview 的隐藏导入。
- CSS 的 `backdrop-filter` 只能模糊窗口内的内容；想透出桌面并模糊，仍需窗口透明 + DWM Mica/Acrylic，和之前 Tk 实验是同一类问题。

## 第三方

- [marked](https://github.com/markedjs/marked)（MIT）→ `vendor/marked.min.js`
- [highlight.js](https://github.com/highlightjs/highlight.js)（BSD-3-Clause）→ `vendor/highlight.min.js`
