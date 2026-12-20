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
| `webui/app/` | 生产页面：`result.*`、`askbar.*`、`askbar_menu.*`、`askbar_preview.*`、`overlay.*`、`settings.*`、`history.*`、`achievements.*`、`annotate.*`、`longshot.*`、`pin.*`、`common.*` |
| `webui/vendor/` | 第三方前端库：marked、highlight.js、Fabric.js、mesh-gradient、SiriWave（含许可证） |
| `webui/assets/` | 图标资源 |
| `webui/` | 旧的原型（`prototype.py` 等）已移除 |
| `ask_screen.py` | 旧 Tk 入口，同时是新应用的后端模块 |

新应用启动时创建一个隐藏的 pywebview controller 窗口维持消息循环，其余窗口按需创建。`askbar` / `overlay` 采用 1×1 预热窗口再隐藏，避免 WebView2 隐藏窗口不加载页面的问题。

## 已迁移的功能

- 结果窗口：真实流式输出、Markdown/代码高亮、停止/重试、追问、引用、隐私确认、历史保存、导出 Markdown / 卡片 / CSV、朗读、贴图、`Ctrl+F` 查找高亮、正文右键菜单（复制全部回答 / 复制所有代码块 / 引用选中文字 / 引用原图局部）、窗口位置与尺寸记忆、拖动边缘调整窗口大小、`auto_fit` 流式自适应高度、打字音效
- 提问条：预设问题、自定义问题、人格/目标语言、翻译、OCR、标注、贴图、重新框选、长截图（可选屏数）、空闲收起；点击缩略图打开原图预览窗（点击任意处或 Esc 关闭，打开期间暂停提问条空闲收起，关闭后焦点回到输入框）；快捷提问、偏好设置与图像工具分组显示并配图标，无预设时收起快捷提问行，翻译/OCR/长截图面板打开时高亮对应按钮；人格/译至使用独立圆角菜单浮层，不撑高提问条窗口，也不再弹出系统原生菜单
- 框选浮层：全屏压暗、拖拽选区、悬停智能窗口、放大镜、双击整屏、右键/Esc 取消、`Ctrl+Shift+L` 长截图
- 设置：账户、外观、行为、其他（快捷键、开机启动、本地 Ollama、模板导入导出、预设、诊断打包、打开数据目录）；结果窗齿轮 / 「填写 Key」在窗口内以右侧玻璃抽屉打开（内嵌同一套设置页，通过 postMessage 桥接），不再弹独立设置窗口；窗口位置记忆；`auto_fit` 与打字音效开关已接入；外观页新增动效开关
- 动效：聊天、设置、历史和成就页共用渐变粒子背景，设置页签滑动切换，成就进度条展开显示；提问框和追问框聚焦时下沿出现流动粒子，输入时短暂提亮，生成、翻译或识别期间增强，以应用内动效开关为准；设置抽屉的流动 mesh-gradient 背景与指针光晕（仅鼠标位于抽屉内时显示，移出后淡出，跟随指针轻微视差，关闭抽屉暂停 canvas）、结果窗流式 SiriWave 状态（结束后回落为静止线）、按钮/页签/抽屉的弹簧式 CSS 微交互；对应 `config.json` 的 `motion` 字段
- 历史：搜索、按日期/收藏分组、查看详情、收藏、删除、导出
- 成就：7 项成就及进度、历史入口；结果窗的成就徽章在右侧玻璃抽屉展开，不再弹独立成就窗口（托盘入口仍保留独立窗口）
- 标注：矩形、箭头、马赛克、模糊、画笔、橡皮、裁切、文字、拖动、撤销（Fabric.js 实现）；默认黑色标注，支持滚轮缩放、中键平移、`Ctrl+0` 复位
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

## 迁移后的已知差异

以下偏外观/性能的细节与旧 Tk 版不同，不属于核心工作流：

- 结果窗口没有旧版的背景光晕/星尘、DWM 自绘光影视效；Web 窗口由 CSS 自己绘制阴影/圆角
- 截图遮罩采用「冻结整屏后裁剪」的方式，未实现 Tk 版的即时透明遮罩 `capture_mode: fast`；系统十字光标保留，截图十字参考线未单独提供
- 设置里的快捷键编辑使用文本输入框，而不是独立的按键录制窗口；校验规则与旧版一致
- 提问条仍优先贴在选区旁边（并支持拖动），不沿用 `win_pos.askbar` 作为默认位置；设置 / 历史 / 成就窗口会记住 `win_pos` 中的位置
- 托盘的「设置」在结果窗不在前台或尚未打开时仍会打开独立设置窗口；从结果窗打开的设置已经是窗口内抽屉
- 托盘的「成就」仍会打开独立成就窗口；从结果窗成就徽章打开的是窗口内抽屉
- 结果窗口自绘标题栏支持拖动和双击最大化，并可通过窗口边缘拖动调整大小（设置/历史/成就/长截图预览同样支持）；窗口贴边分屏等系统行为交给 Windows

## 回归验证记录

迁移完成后用本地 Mock OpenAI SSE 服务 + 独立测试数据目录做了端到端回归，覆盖：

- 框选 → 提问条 → 结果窗真实流式渲染、`auto_fit` 高度增长与窗口几何保存 / 恢复
- 结果窗 `Ctrl+F` 查找（含代码块内命中、回车切换）、右键菜单四项动作、引用条
- 结果窗 Markdown / 卡片 PNG / CSV 导出，正文复制使用纯文本
- 标注：矩形、箭头、马赛克、模糊、橡皮、文字、裁切、撤销与「完成」回填提问条
- 长截图：屏数菜单（3/6/8/到底为止）、采集预览、Esc 取消并恢复到原窗口
- 设置：`auto_fit` 开关读写、设置窗口位置持久化
- 动效：流式 SiriWave 的启动 / 结束回落、设置抽屉 mesh 背景的指针跟随与关闭后重开、深色主题下的配色切换、动效开关读写
- 标注：滚轮缩放、中键平移、`Ctrl+0` 复位，以及缩放状态下导出完整图片
- 提问条：快捷提问行显隐、工具区分组与图标、长截图面板高亮、深浅主题下的布局
- 提问条：人格/译至圆角菜单浮层的开合、选中态、键盘操作与值写回，且打开菜单时提问条窗口尺寸不变；菜单在屏幕外预加载，加载完成后才显示，避免弹出时闪现；加载期间点击提问条其他位置或切换窗口会取消；Esc/点击外部/再次点击触发器关闭、预览窗与菜单互斥、关闭提问条时菜单同步关闭、菜单期间暂停空闲收起
- 成就：结果窗徽章在右侧抽屉展开、列表数据加载、Esc/遮罩/关闭按钮关闭、与设置抽屉互斥
- 设置抽屉指针流光坐标与鼠标对齐（内嵌设置页与抽屉标题区）
- 设置抽屉的流动背景与指针光晕在鼠标离开抽屉后隐藏、重新移入后恢复，静态玻璃底仍保持文字可读
- 可缩放无边框窗口在浅色/深色主题下的 DWM 标题栏框颜色与自绘标题栏一致，边缘缩放仍可用
- 框选覆盖层采用「屏幕外显示并渲染完成后再移入屏幕」的流程，避免 WebView2 首帧黑屏；载入失败/超时会取消本次框选
- 提问条缩略图可点击打开等比预览窗：点击任意处或 Esc 关闭、关闭后焦点回到输入框；预览期间提问条不会空闲收起，关闭提问条时预览窗同步关闭
- 提问条长截图菜单会持久化 `longshot_max`；设置 / 历史 / 成就 / 结果窗口的位置与几何写入原 `config.json` 字段

另有真实 DeepSeek API 下的问答 / 追问 / 工具条、托盘、热键注册、单实例、贴图与窗口渲染验证。仍需在发布前用手工再抽查设置模板导入导出（原生文件对话框）和剪贴板接管，以及独立 exe 的首次启动。

## 第三方组件

- marked — MIT，见 `webui/vendor/LICENSE-marked.txt`
- highlight.js — BSD-3-Clause，见 `webui/vendor/LICENSE-highlightjs.txt`
- Fabric.js 5.3.0 — MIT，见 `webui/vendor/LICENSE-fabric.txt`
- mesh-gradient (`@mesh-gradient/core` 2.0.2) — MIT，见 `webui/vendor/LICENSE-mesh-gradient.txt`
- SiriWave 2.4.0 — MIT，见 `webui/vendor/LICENSE-siriwave.txt`
