# 安装：把「截问 SnapAsk」加入开机启动
# 用法：右键 -> 使用 PowerShell 运行；或在 PowerShell 里执行 .\install-startup.ps1

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path $here "snapask_web.py"

$pyw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pyw) {
    Write-Host "[!] 找不到 pythonw.exe，请先安装 Python 3 并把它加入 PATH。" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path $script)) {
    Write-Host "[!] 找不到 $script" -ForegroundColor Red
    exit 1
}

$startup = [Environment]::GetFolderPath("Startup")
$lnk = Join-Path $startup "截问 SnapAsk.lnk"

$ws = New-Object -ComObject WScript.Shell
$tmp = Join-Path $env:TEMP ("snapask-startup-" + [guid]::NewGuid().ToString("N") + ".lnk")
$sc = $ws.CreateShortcut($tmp)
$sc.TargetPath = $pyw
$sc.Arguments = '"' + $script + '"'
$sc.WorkingDirectory = $here
$sc.WindowStyle = 7
$ico = Join-Path $here "icon.ico"
if (Test-Path $ico) { $sc.IconLocation = $ico }
$sc.Description = "按快捷键截图并让 DeepSeek 分析"
$sc.Save()
Move-Item -LiteralPath $tmp -Destination $lnk -Force

Write-Host "[OK] 已加入开机启动：" -ForegroundColor Green
Write-Host "     $lnk"
Write-Host "     取消：删除该快捷方式即可。"
