# Web UI 版说明

从 2026-12 起，截问 SnapAsk 的界面默认迁移到 **pywebview + 本地 WebView2（HTML/CSS/JS）**。旧的 Tk 界面保留在 `ask_screen.py` 中：一方面作为旧入口的回退，另一方面它仍然承载新 UI 复用的后端逻辑（配置、API 客户端、历史、统计、长截图采集、全局热键、托盘等）。

## 运行

```powershell
pip install -r requirements.txt
copy config.example.json config.json    # 或直接用 %APPDATA%\SnapAsk\config.json
python snapask_web.py
```

- 无控制台运行：`pythonw snapask_web.py`
- 也可以双击 `启动 SnapAsk.bat`（已改为打开 `snapask_web.py`）
- 需要 WebView2 Runtime：Windows 11 自带；Windows 10 一般随 Edge 安装，缺失时从微软官网安装 Evergreen Runtime
- 新应用与旧入口共享单实例互斥量与事件信号，因此 `python ask_screen.py --capture`、`python ask_screen.py --quit` 仍然可以唤起截图 / 退出正在运行的 Web 版；推荐改用 `python snapask_web.py --capture` / `--quit`

## 代码结构

| 文件 | 作用 |
| --- | --- |
| `snapask_web.py` | 新入口和主进程：托盘、热键、剪贴板、窗口生命周期、截图/长截图/标注/贴图流程 |
| `snapask_web_core.py` | 前端桥接 API 与 `ResultSession`（真实流式对话、历史、导出、预设、标注/长截图 API 等） |
| `webui/app/` | 生产页面：`result.*`、`askbar.*`、`overlay.*`、`settings.*`、`history.*`、`achievements.*`、`annotate.*`、`longshot.*`、`pin.*`、`common.*` |
| `webui/vendor/` | 第三方前端库：marked、highlight.js、Fabric.js（含许可证） |
| `webui/assets/` | 图标资源 |
| `webui/` | 旧的原型（`prototype.py` 等）已移除 |
| `ask_screen.py` | 旧 Tk 入口，同时是新应用的后端模块 |

新应用启动时创建一个隐藏的 pywebview controller 窗口维持消息循环，其余窗口按需创建。`askbar` / `overlay` 采用 1×1 预热窗口再隐藏，避免 WebView2 隐藏窗口不加载页面的问题。

## 已迁移的功能

- 结果窗口：真实流式输出、Markdown/代码高亮、停止/重试、追问、引用、隐私确认、历史保存、导出 Markdown / 卡片 / CSV、朗读、贴图
- 提问条：预设问题、自定义问题、人格/目标语言、翻译、OCR、标注、贴图、重新框选、长截图、贴图、空闲收起
- 框选浮层：全屏压暗、拖拽选区、悬停智能窗口、放大镜、双击整屏、右键/Esc 取消、`Ctrl+Shift+L` 长截图
- 设置：账户、外观、行为、其他（快捷键、开机启动、本地 Ollama、模板导入导出、预设、诊断打包、打开数据目录）
- 历史：搜索、按日期/收藏分组、查看详情、收藏、删除、导出
- 成就：7 项成就及进度、历史入口
- 标注：矩形、箭头、马赛克、模糊、画笔、橡皮、裁切、文字、拖动、撤销（Fabric.js 实现）
- 贴图：置顶贴图窗口、拖动、右键/双击/Esc 关闭
- 长截图：滚动采集、HUD 进度、停止/完成、预览、按屏裁顶/裁底、重截、完成
- 系统集成：托盘、全局热键、剪贴板图片/文字监听、保存截图、开机自启（写入的启动命令指向 Web 入口）
- 兼容性：`config.json`、`stats.json`、`history.jsonl` 等数据格式保持不变

## 开发

```powershell
python snapask_web.py --window settings,history,achievements   # 开发时直接打开指定窗口
python snapask_web.py --window capture                         # 启动后直接进入截图
python snapask_web.py --debug                                  # 打开 WebView2 调试
python snapask_web.py --capture / --quit                       # 控制已运行实例
```

- 页面调试：`--debug` 后可在 WebView2 中打开开发者工具
- JS 语法检查：`node --check webui/app/<file>.js`
- Python 编译检查：`python -m compileall -q ask_screen.py snapask_web.py snapask_web_core.py snapask tests bench`
- 现有单元测试：`python -m unittest discover -s tests -v`
- 打包：`pwsh -File build-exe.ps1`（onedir）或 CI 里的 PyInstaller 命令（onefile）；需要把 `webui` 一起打包进去

## 与旧 Tk 版相比暂未覆盖的细节

核心工作流已经走通，但以下偏外观/便利性的细节仍与 Tk 版有差异，属于后续补齐项：

- 结果窗口的背景光晕/星尘、DWM 自绘圆角投影、窗口位置/尺寸记忆、内容实时自适应高度（`auto_fit`）
- 结果窗口的 `Ctrl+F` 搜索、正文右键菜单（复制全文/所有代码块/引用原图局部）
- 提问条长截图的默认屏数菜单（当前直接按配置采集）
- 设置里的 `auto_fit` 开关未展示；快捷键编辑采用文本输入框而不是按键录制
- 截图采用冻结全屏后裁剪，未实现 Tk 版的即时透明遮罩 `capture_mode: fast`；十字参考线也未单独提供（系统十字光标仍在）
- 打字音效开关存在于设置页，但 Web 版暂未接入逐字音效
- 部分新增窗口（标注的马赛克/模糊/裁切、长截图预览的裁剪/重截、设置模板导入导出）还需要逐项的回归测试

## 第三方组件

- marked — MIT，见 `webui/vendor/LICENSE-marked.txt`
- highlight.js — BSD-3-Clause，见 `webui/vendor/LICENSE-highlightjs.txt`
- Fabric.js 5.3.0 — MIT，见 `webui/vendor/LICENSE-fabric.txt`
