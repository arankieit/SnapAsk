# 创建「截问 SnapAsk」的桌面快捷方式和开始菜单快捷方式
# 用法：右键 -> 使用 PowerShell 运行；或：powershell -ExecutionPolicy Bypass -File .\install-shortcut.ps1
# 会使用当前目录的 snapask_web.py 和 icon.ico，自动找 pythonw.exe

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path $here "snapask_web.py"

$pyw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pyw) {
    $fallback = "C:\PythonHere\Anaconda\pythonw.exe"
    if (Test-Path $fallback) { $pyw = $fallback }
}
if (-not $pyw) {
    Write-Host "[!] 找不到 pythonw.exe，请先安装 Python 3 并把它加入 PATH，或改脚本里的 fallback 路径。" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path $script)) {
    Write-Host "[!] 找不到 $script" -ForegroundColor Red
    exit 1
}

$ws = New-Object -ComObject WScript.Shell
$ico = Join-Path $here "icon.ico"

function New-SnapAskLink($path) {
    # WScript.Shell 在部分代码页下不能直接保存中文文件名的快捷方式，
    # 先保存到 ASCII 临时名再移动过去。
    $tmp = Join-Path $env:TEMP ("snapask-link-" + [guid]::NewGuid().ToString("N") + ".lnk")
    $sc = $ws.CreateShortcut($tmp)
    $sc.TargetPath = $pyw
    $sc.Arguments = '"' + $script + '"'
    $sc.WorkingDirectory = $here
    $sc.WindowStyle = 7
    if (Test-Path $ico) { $sc.IconLocation = $ico }
    $sc.Description = "截问 SnapAsk — 截图并问 DeepSeek"
    $sc.Save()
    Move-Item -LiteralPath $tmp -Destination $path -Force
    Write-Host "[OK] $path" -ForegroundColor Green
}

$desktop = [Environment]::GetFolderPath("Desktop")
$programs = [Environment]::GetFolderPath("Programs")

New-SnapAskLink (Join-Path $desktop "截问 SnapAsk.lnk")
New-SnapAskLink (Join-Path $programs "截问 SnapAsk.lnk")

Write-Host ""
Write-Host "现在可以：双击桌面上的「截问 SnapAsk」；或在开始菜单里搜 SnapAsk。" -ForegroundColor Cyan
Write-Host "程序已在运行时再点一次图标，会直接进入截图（框选提问）。"
