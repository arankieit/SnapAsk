# 打包 SnapAsk 为 Windows 可执行文件
# 用法：右键「使用 PowerShell 运行」或 pwsh -File build-exe.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "检查 PyInstaller…"
python -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "未安装 PyInstaller，正在安装…"
    python -m pip install pyinstaller
}

Write-Host "开始打包（onedir 模式，启动快、不需要写临时目录）…"
python -m PyInstaller --noconfirm --clean --onedir --windowed `
    --name SnapAsk `
    --icon icon.ico `
    --add-data "icon.ico;." `
    --add-data "icon.png;." `
    --add-data "webui;webui" `
    --collect-all webview `
    --hidden-import PIL._tkinter_finder `
    snapask_web.py

if (Test-Path "dist\SnapAsk\SnapAsk.exe") {
    Write-Host ""
    Write-Host "完成：dist\SnapAsk\SnapAsk.exe" -ForegroundColor Green
    Write-Host "可把整个 dist\SnapAsk 文件夹拷到任意位置，双击 SnapAsk.exe 即可运行。"
} else {
    Write-Host "打包失败，请查看上面的输出。" -ForegroundColor Red
}
