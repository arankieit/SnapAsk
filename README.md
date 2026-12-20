# 截问 SnapAsk · 截图提问

> **Windows 截图提问工具**：按一下快捷键框选屏幕，直接问 DeepSeek，答案流式显示。支持悬停智能选区、标注打码、就地翻译、OCR（含公式 LaTeX）、滚动长截图、贴图置顶、对话历史与卡片导出。纯本地存储，截图只走内存。

从 2026-12 起，界面默认迁移到 **pywebview + 本地 WebView2**（HTML/CSS/JS）；旧的 Tk 界面保留在 `ask_screen.py` 作为旧入口和后端模块。迁移范围、架构与仍待补齐的细节见 [`WEBUI.md`](WEBUI.md)，旧版说明见 [`docs/legacy-tk.md`](docs/legacy-tk.md)。

## 它是什么

截问 SnapAsk 把「截图」和「提问」压成一个动作：框选屏幕任意区域 → 提问条上选问题或自己写 → 发给 DeepSeek 视觉模型（默认 `deepseek-flash`）→ 结果窗口**流式**显示回答。同一个窗口可以继续追问，也可以把新的框选**加**进当前会话。

## 安装与运行

**源码运行（推荐，功能最新）**

```powershell
git clone https://github.com/arankieit/SnapAsk.git
cd SnapAsk
pip install -r requirements.txt
python snapask_web.py
```

把 `config.json` 的 `api_key` 填上，或设置环境变量 `DEEPSEEK_API_KEY`。也可以双击 `启动 SnapAsk.bat`，或用 `pythonw snapask_web.py` 让它在后台常驻。首次启动会自动迁移旧的 `config.json` / `stats.json` / `history.jsonl`。

运行环境：Windows 10/11 + **WebView2 Runtime**（Windows 11 自带；Windows 10 缺失时从微软官网安装 Evergreen Runtime）。

**打包成 exe**

```powershell
pwsh -File build-exe.ps1
# 产物：dist\SnapAsk\SnapAsk.exe（onedir，整个 SnapAsk 文件夹可任意搬移）
```

CI 的 PyInstaller 命令也已改为打包 `snapask_web.py` 并把 `webui/` 一起打进去，见 `.github/workflows/build.yml`。

**快捷方式与开机自启**

- `install-shortcut.ps1`：创建桌面和开始菜单快捷方式，指向 `snapask_web.py`
- 设置 → 其他 → 开机自动启动：写入注册表 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`，命令指向 Web 入口
- `install-startup.ps1`：把 Web 入口加入启动文件夹

## 快捷键

| 快捷键 | 作用 |
|---|---|
| `Ctrl + Alt + S` | 框选截图并提问 |
| `Ctrl + Alt + Shift + S` | 全屏截图并提问 |
| `Ctrl + Alt + A` | 把新截图追加到当前会话（可在设置中修改） |
| `Ctrl + Alt + D` | 保存当前截图到桌面 |
| `Ctrl + Alt + Shift + Q` | 退出 |

程序内快捷键：

- 提问条：`Ctrl+O` 提取文字、`Ctrl+E` 标注、`Ctrl+P` 贴图、`Esc` 关闭
- 结果窗口：`Ctrl+H` 历史、`Ctrl+R` 朗读、`Ctrl+P` 贴图、`Ctrl+S` 导出 Markdown、`Ctrl+Shift+S` 导出卡片、`F2` 加图、`Esc` 关闭
- 框选浮层：拖动选区、双击整屏、`Ctrl+Shift+L` 长截图、右键/`Esc` 取消
- 标注窗口：鼠标滚轮缩放、中键拖动平移、`Ctrl+0` 复位缩放

全局热键被系统或其他程序占用时会按备选表自动降级，启动日志里的「实际快捷键」一行会显示最终绑定结果。

## 已迁移的窗口与功能

- **框选浮层**：全屏压暗、拖拽选区、悬停高亮窗口/控件、放大镜、尺寸标签、双击整屏、右键/Esc 取消
- **提问条**：缩略图（点击放大预览，点击任意处或 Esc 关闭）、预设问题、自定义问题、人格与目标语言、翻译、OCR、标注、贴图、重新截图、长截图（3/6/8 屏或到底）；快捷提问、偏好设置与图像工具分组显示，动作按钮带图标，无预设时自动收起快捷提问行；人格/译至使用独立圆角浮层菜单，不撑高提问条窗口，也不再弹出系统原生菜单
- **结果窗口**：真实流式输出、Markdown/代码高亮、停止/重试、追问、划词引用、附加图片、隐私确认、历史保存、导出 Markdown / 卡片 / CSV、朗读、贴图、`Ctrl+F` 查找、正文右键菜单、窗口位置与尺寸记忆、拖动边缘调整窗口大小、自动高度、打字音效
- **设置**：从结果窗齿轮或「填写 Key」打开为**窗口内右侧玻璃抽屉**（完整账户/外观/行为/其他四页），不再单独弹出设置窗口；支持 API Key、模型列表、深浅主题、字号、本地 Ollama、快捷键、预设、模板导入导出、诊断打包、打开数据目录、开机自启；设置/历史/成就窗口位置记忆，行为页包含 `auto_fit` 与打字音效（托盘的「设置」仍打开独立窗口）
- **动效**：聊天、设置、历史和成就页共用渐变粒子背景，设置页签滑动切换，成就进度条展开显示；提问框和追问框聚焦时下沿出现流动粒子，输入时短暂提亮，生成、翻译或识别期间增强，以应用内动效开关为准；设置抽屉玻璃下叠加流动的 mesh-gradient 与指针光晕（仅鼠标位于抽屉内时显示，移出后淡出，轻微跟随指针；关闭抽屉立即暂停 canvas），结果窗流式输出时在状态圆点旁显示细 SiriWave（结束后回落为静止线），按钮、页签与抽屉使用纯 CSS 弹簧式微交互；统一由 设置 → 外观 → 动效 开关控制
- **历史**：搜索、收藏、按日期分组、查看详情、复制、删除、导出
- **成就**：7 项成就进度与记录；结果窗的成就徽章在右侧玻璃抽屉展开，不再弹独立成就窗口（托盘入口仍保留独立窗口）
- **标注**：矩形、箭头、马赛克、模糊、画笔、橡皮、裁切、文字、拖动与撤销；默认黑色标注，支持滚轮缩放、中键平移、`Ctrl+0` 复位
- **贴图**：置顶贴图窗口，可拖动，右键/双击/Esc 关闭
- **长截图**：滚动采集、HUD 实时进度、停止/完成、预览、按屏裁掉顶部/底部、重截
- **系统集成**：左键托盘图标框选截图，右键可截图、查看历史与成就、打开数据目录和设置、切换主题与开机启动、重启或退出 SnapAsk。支持全局热键、剪贴板图片/文字监听、单实例信号、开机自启

## 数据与隐私

- 配置 `config.json`、统计 `stats.json`、历史 `history.jsonl`、日志 `app.log` 存放在数据目录：优先 `数据目录环境变量 SNAPASK_DATA` → 项目目录下的 `data/` → `%APPDATA%\SnapAsk`（如果前一个位置不可写）
- 截图只在内存里流转，不写磁盘；只有你主动导出卡片、保存截图或使用「打开数据目录」查看时才会产生文件
- 唯一的网络请求发往你配置的 API 地址（DeepSeek 或本地 Ollama）
- 新应用直接复用旧版的数据文件格式与读写逻辑

## 开发

```powershell
python snapask_web.py                                        # 后台常驻启动
python snapask_web.py --window settings,history,achievements # 开发：直接开指定窗口
python snapask_web.py --window capture                        # 开发：启动后进入截图
python snapask_web.py --debug                                 # 允许 WebView2 调试
python snapask_web.py --capture                               # 让已运行实例进入截图
python snapask_web.py --quit                                  # 退出已运行实例
```

- 页面与样式在 `webui/app/`；打包时 `webui/` 会整体带上
- 桥接 API 与流式会话在 `snapask_web_core.py`；入口、托盘、热键、截图流程在 `snapask_web.py`
- JS 语法检查：`node --check webui/app/<file>.js`
- Python 编译检查：`python -m compileall -q ask_screen.py snapask_web.py snapask_web_core.py snapask tests bench`
- 单元测试：`python -m unittest discover -s tests -v`

## 与旧 Tk 版的关系

`ask_screen.py` 仍保留旧 Tk 界面，同时继续提供新应用复用的后端能力（配置、API 客户端、统计、历史、长截图采集、托盘、热键等）。新应用有自己的入口、窗口和前端页面，不再启动 Tk 界面。

新旧版本的区别、已迁移的范围、回归验证记录和仍存在的视觉/性能差异（如结果窗口背景光晕、即时透明遮罩模式等）见 [`WEBUI.md`](WEBUI.md)。

## 第三方组件

- marked — MIT
- highlight.js — BSD-3-Clause
- Fabric.js 5.3.0 — MIT
- mesh-gradient (`@mesh-gradient/core` 2.0.2) — MIT
- SiriWave 2.4.0 — MIT

许可证文本放在 `webui/vendor/` 下。
