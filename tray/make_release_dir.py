# -*- coding: utf-8 -*-
"""Assemble dist/AI-model-assistant and zip it for other PCs."""
import os
import shutil
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "dist", "build")
OUT = os.path.join(ROOT, "dist", "AI-model-assistant")
ZIP_PATH = os.path.join(ROOT, "dist", "AI-model-assistant.zip")

TRAY_EXE = os.path.join(BUILD, "AI-model-assistant.exe")
HOOK_EXE = os.path.join(BUILD, "hook.exe")


README = """AI大模型助手（托盘）安装说明
================================

一、安装
1. 解压本文件夹到任意位置（不要只解压 exe，请保留整个文件夹）。
2. 右键以管理员身份运行更好，也可普通运行：install.bat
3. 如果已经安装过，再次运行会覆盖原程序，登录状态保留。
4. 安装完成后，桌面会出现「AI大模型助手」快捷方式；开机可自启。
5. 打开 Cursor，执行一次「Developer: Reload Window」重载窗口，钩子才会生效。

二、使用
1. 双击桌面图标，右下角出现托盘图标。
2. 右键托盘 → 登录（浏览器打开 https://jiejiudanche.com ）。
3. 登录并授权后，右键 → 启动服务。
4. 在 Cursor 里正常提问；托盘服务开启且已登录时，问题会交给云端，回答会出现在 Cursor 对话里。

三、说明
- 默认云端地址：https://jiejiudanche.com
- 本机配置目录：%USERPROFILE%\\.hook_cursor\\config.json
- 卸载：运行 uninstall.bat（不会删除你的账号余额）

四、常见问题
- 提示连不上云端：检查本机网络，浏览器能否打开上述地址。
- Cursor 不走助手：确认托盘已「启动服务」，并已重载过 Cursor 窗口。
"""

HOOK_CMD = """@echo off
"%~dp0hook.exe"
"""

INSTALL_BAT = r"""@echo off
chcp 65001 >nul
setlocal EnableExtensions
set "SRC=%~dp0"
set "SRC=%SRC:~0,-1%"
set "DEST=%LOCALAPPDATA%\AI-model-assistant"
set "HOOK_HOME=%USERPROFILE%\.hook_cursor"
set "CURSOR_HOOKS=%USERPROFILE%\.cursor"

echo 正在安装到 %DEST% ...
if exist "%DEST%\AI-model-assistant.exe" echo 检测到已安装，将覆盖原程序。
taskkill /IM AI-model-assistant.exe /F >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root=[IO.Path]::GetFullPath('%DEST%'); Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and ([IO.Path]::GetFullPath($_.ExecutablePath).StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 1 /nobreak >nul
mkdir "%DEST%" 2>nul
mkdir "%DEST%\hook" 2>nul
mkdir "%HOOK_HOME%" 2>nul
mkdir "%CURSOR_HOOKS%" 2>nul

copy /Y "%SRC%\AI-model-assistant.exe" "%DEST%\AI-model-assistant.exe" >nul
copy /Y "%SRC%\hook\hook.exe" "%DEST%\hook\hook.exe" >nul
copy /Y "%SRC%\hook\cursor_hook.cmd" "%DEST%\hook\cursor_hook.cmd" >nul
copy /Y "%SRC%\使用说明.txt" "%DEST%\使用说明.txt" >nul
copy /Y "%SRC%\uninstall.bat" "%DEST%\uninstall.bat" >nul

powershell -NoProfile -ExecutionPolicy Bypass -File "%SRC%\install_hooks.ps1" -InstallRoot "%DEST%"
if errorlevel 1 (
  echo 写入 Cursor 钩子失败。
  pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws=New-Object -ComObject WScript.Shell; $d=[Environment]::GetFolderPath('Desktop'); $s=$ws.CreateShortcut((Join-Path $d 'AI大模型助手.lnk')); $s.TargetPath='%DEST%\AI-model-assistant.exe'; $s.WorkingDirectory='%DEST%'; $s.Description='AI大模型助手'; $s.Save(); $startup=[Environment]::GetFolderPath('Startup'); $s2=$ws.CreateShortcut((Join-Path $startup 'AI大模型助手.lnk')); $s2.TargetPath='%DEST%\AI-model-assistant.exe'; $s2.WorkingDirectory='%DEST%'; $s2.Save()"

echo.
echo 安装完成。
echo 1. 请打开 Cursor，执行命令：Developer: Reload Window
echo 2. 双击桌面「AI大模型助手」登录并启动服务
echo.
pause
"""

UNINSTALL_BAT = r"""@echo off
chcp 65001 >nul
setlocal
set "DEST=%LOCALAPPDATA%\AI-model-assistant"

echo 正在卸载托盘与钩子...
taskkill /IM AI-model-assistant.exe /F >nul 2>&1

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$utf8=New-Object System.Text.UTF8Encoding $false; $p=Join-Path $env:USERPROFILE '.cursor\hooks.json'; if(Test-Path $p){ $j=Get-Content $p -Raw -Encoding UTF8 | ConvertFrom-Json; if($j.hooks -and $j.hooks.beforeSubmitPrompt){ $j.hooks.beforeSubmitPrompt=@($j.hooks.beforeSubmitPrompt | Where-Object { $c=[string]$_.command; $c -notmatch 'AI-model-assistant\\hook' -and $c -notmatch 'hook_cursor' -and ([IO.Path]::GetFileName($c) -notin @('cursor_hook.cmd','cursor_hook.sh','hook.py','hook.exe')) } ); [System.IO.File]::WriteAllText($p, ($j | ConvertTo-Json -Depth 8), $utf8) } }"

del /F /Q "%USERPROFILE%\Desktop\AI大模型助手.lnk" >nul 2>&1
del /F /Q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\AI大模型助手.lnk" >nul 2>&1

if exist "%DEST%" rd /s /q "%DEST%"

echo 卸载完成。账号数据仍保留在 %%USERPROFILE%%\.hook_cursor
pause
"""

INSTALL_PS1 = r"""param(
  [Parameter(Mandatory = $true)][string]$InstallRoot
)

$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding $false
function Write-Utf8NoBom([string]$Path, [string]$Text) {
  [System.IO.File]::WriteAllText($Path, $Text, $utf8)
}
$hookCmd = Join-Path $InstallRoot 'hook\cursor_hook.cmd'
$hookHome = Join-Path $env:USERPROFILE '.hook_cursor'
$configPath = Join-Path $hookHome 'config.json'
$cursorDir = Join-Path $env:USERPROFILE '.cursor'
$hooksPath = Join-Path $cursorDir 'hooks.json'

New-Item -ItemType Directory -Force -Path $hookHome | Out-Null
New-Item -ItemType Directory -Force -Path $cursorDir | Out-Null

$server = 'https://jiejiudanche.com'
if (Test-Path $configPath) {
  try {
    $cfg = Get-Content $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
  } catch {
    $cfg = [pscustomobject]@{}
  }
  if (-not $cfg) { $cfg = [pscustomobject]@{} }
  $cfg | Add-Member -NotePropertyName server -NotePropertyValue $server -Force
  if (-not $cfg.PSObject.Properties['token']) { $cfg | Add-Member token '' }
  if (-not $cfg.PSObject.Properties['email']) { $cfg | Add-Member email '' }
  if (-not $cfg.PSObject.Properties['username']) { $cfg | Add-Member username '' }
} else {
  $cfg = [pscustomobject]@{
    server = $server
    token = ''
    email = ''
    username = ''
  }
}
Write-Utf8NoBom $configPath (($cfg | ConvertTo-Json -Depth 5) + [Environment]::NewLine)

$hooksDoc = $null
if (Test-Path $hooksPath) {
  try {
    $hooksDoc = Get-Content $hooksPath -Raw -Encoding UTF8 | ConvertFrom-Json
  } catch {
    $hooksDoc = $null
  }
}
if (-not $hooksDoc) {
  $hooksDoc = [pscustomobject]@{ version = 1; hooks = [pscustomobject]@{} }
}
if (-not $hooksDoc.hooks) {
  $hooksDoc | Add-Member -NotePropertyName hooks -NotePropertyValue ([pscustomobject]@{}) -Force
}

$existing = @()
if ($hooksDoc.hooks.PSObject.Properties['beforeSubmitPrompt']) {
  $existing = @($hooksDoc.hooks.beforeSubmitPrompt)
}
$kept = @()
foreach ($item in $existing) {
  if (-not $item) { continue }
  $command = [string]$item.command
  $base = [IO.Path]::GetFileName($command)
  if ($base -in @('cursor_hook.cmd', 'cursor_hook.sh', 'hook.py', 'hook.exe')) { continue }
  if ($command -match 'hook_cursor|AI-model-assistant\\hook') { continue }
  $kept += $item
}
$kept += [pscustomobject]@{ command = $hookCmd; timeout = 120 }
$hooksDoc.hooks | Add-Member -NotePropertyName beforeSubmitPrompt -NotePropertyValue $kept -Force
if (-not $hooksDoc.PSObject.Properties['version']) {
  $hooksDoc | Add-Member version 1
}
Write-Utf8NoBom $hooksPath (($hooksDoc | ConvertTo-Json -Depth 8) + [Environment]::NewLine)
Write-Host "已写入 $hooksPath"
Write-Host "已写入 $configPath"
"""


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
        handle.write(text)


def main():
    if not os.path.isfile(TRAY_EXE):
        raise SystemExit("missing " + TRAY_EXE)
    if not os.path.isfile(HOOK_EXE):
        raise SystemExit("missing " + HOOK_EXE)

    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(os.path.join(OUT, "hook"), exist_ok=True)

    shutil.copy2(TRAY_EXE, os.path.join(OUT, "AI-model-assistant.exe"))
    shutil.copy2(HOOK_EXE, os.path.join(OUT, "hook", "hook.exe"))
    write(os.path.join(OUT, "hook", "cursor_hook.cmd"), HOOK_CMD)
    write(os.path.join(OUT, "使用说明.txt"), README)
    write(os.path.join(OUT, "install.bat"), INSTALL_BAT)
    write(os.path.join(OUT, "uninstall.bat"), UNINSTALL_BAT)
    write(os.path.join(OUT, "install_hooks.ps1"), INSTALL_PS1)

    if os.path.isfile(ZIP_PATH):
        os.remove(ZIP_PATH)
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
        for folder, _, files in os.walk(OUT):
            for name in files:
                full = os.path.join(folder, name)
                arc = os.path.relpath(full, os.path.dirname(OUT))
                zf.write(full, arc)

    print("created", OUT)
    print("created", ZIP_PATH)


if __name__ == "__main__":
    main()
