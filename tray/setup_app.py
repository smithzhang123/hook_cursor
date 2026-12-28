# -*- coding: utf-8 -*-
"""Next-next-finish installer. Payload is bundled by PyInstaller."""
import os
import shutil
import subprocess
import sys
import time
import tkinter as tk
from tkinter import ttk


def payload_dir():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "payload")


def hidden():
    return 0x08000000 if os.name == "nt" else 0


def run(cmd):
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=hidden(),
    )


def install_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "AI-model-assistant")


def already_installed():
    return os.path.isfile(os.path.join(install_dir(), "AI-model-assistant.exe"))


def process_running(image_name):
    completed = run(["tasklist", "/FI", "IMAGENAME eq " + image_name, "/FO", "CSV", "/NH"])
    text = (completed.stdout or "").lower()
    return image_name.lower() in text and "no tasks" not in text and "没有运行" not in text


def stop_installed(dest):
    """Stop the tray and any hook still running from the install folder."""
    run(["taskkill", "/IM", "AI-model-assistant.exe", "/F"])
    if os.name == "nt" and dest:
        dest_ps = dest.replace("'", "''")
        run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                (
                    "$root=[IO.Path]::GetFullPath('%s'); "
                    "Get-CimInstance Win32_Process | Where-Object { "
                    "$_.ExecutablePath -and "
                    "([IO.Path]::GetFullPath($_.ExecutablePath).StartsWith($root, "
                    "[StringComparison]::OrdinalIgnoreCase)) "
                    "} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
                )
                % dest_ps,
            ]
        )
    deadline = time.time() + 8
    while time.time() < deadline:
        if not process_running("AI-model-assistant.exe"):
            break
        time.sleep(0.2)
    time.sleep(0.3)


def replace_install(src, dest):
    """Install or overwrite the program files. Login stays in ~/.hook_cursor."""
    stop_installed(dest)
    for _ in range(12):
        if os.path.isdir(dest):
            shutil.rmtree(dest, ignore_errors=True)
        if not os.path.exists(dest):
            break
        stop_installed(dest)
        time.sleep(0.3)
    try:
        if os.path.isdir(dest):
            shutil.copytree(src, dest, dirs_exist_ok=True)
        else:
            shutil.copytree(src, dest)
    except OSError as exc:
        raise RuntimeError("覆盖安装失败，请先退出托盘后再运行安装包：%s" % exc)
    needed = (
        os.path.join(dest, "AI-model-assistant.exe"),
        os.path.join(dest, "hook", "hook.exe"),
    )
    missing = [path for path in needed if not os.path.isfile(path)]
    if missing:
        raise RuntimeError("覆盖安装后缺少文件：%s" % missing[0])


class Wizard(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("AI大模型助手 安装")
        self.geometry("520x320")
        self.resizable(False, False)
        self.autostart = tk.BooleanVar(value=True)
        self.step = 0
        self.body = ttk.Frame(self, padding=24)
        self.body.pack(fill="both", expand=True)
        bar = ttk.Frame(self, padding=(16, 8))
        bar.pack(fill="x")
        self.back = ttk.Button(bar, text="上一步", command=self.on_back)
        self.back.pack(side="left")
        self.next = ttk.Button(bar, text="下一步", command=self.on_next)
        self.next.pack(side="right")
        self.show_welcome()

    def clear(self):
        for child in self.body.winfo_children():
            child.destroy()

    def show_welcome(self):
        self.step = 0
        self.clear()
        title = "欢迎安装 AI大模型助手"
        detail = (
            "\n点「下一步」后将自动完成：\n"
            "· 安装托盘程序（无需 Python）\n"
            "· 配置 Cursor 钩子\n"
            "· 开机启动，并立即运行\n"
            "· 服务默认开启\n"
            "· 首次弹出浏览器，登录一次即可\n"
        )
        if already_installed():
            title = "覆盖安装 AI大模型助手"
            detail = (
                "\n检测到这台电脑已经安装过。\n"
                "点「下一步」后将覆盖原程序，登录状态会保留：\n"
                "· 先退出正在运行的托盘和钩子\n"
                "· 覆盖托盘程序和 Cursor 钩子\n"
                "· 开机启动，并立即运行\n"
                "· 服务默认开启\n"
            )
        ttk.Label(self.body, text=title, font=("Microsoft YaHei UI", 16)).pack(anchor="w")
        ttk.Label(self.body, justify="left", text=detail).pack(anchor="w")
        self.back.state(["disabled"])
        self.next.configure(text="下一步", state="normal")

    def show_options(self):
        self.step = 1
        self.clear()
        ttk.Label(self.body, text="安装选项", font=("Microsoft YaHei UI", 16)).pack(anchor="w", pady=(0, 12))
        dest = install_dir()
        ttk.Label(self.body, text="安装位置").pack(anchor="w")
        ttk.Label(self.body, text=dest).pack(anchor="w", pady=(0, 16))
        ttk.Checkbutton(self.body, text="开机自动启动", variable=self.autostart).pack(anchor="w")
        note = "\n登录状态保存在这台电脑上，不会带上其他电脑的账号。"
        if already_installed():
            note = "\n已安装的程序会被覆盖。登录状态仍保留在这台电脑上。"
        ttk.Label(self.body, text=note).pack(anchor="w")
        self.back.state(["!disabled"])
        self.next.configure(text="覆盖安装" if already_installed() else "安装", state="normal")

    def show_done(self, text):
        self.step = 2
        self.clear()
        ttk.Label(self.body, text="安装完成", font=("Microsoft YaHei UI", 16)).pack(anchor="w", pady=(0, 12))
        ttk.Label(self.body, justify="left", text=text).pack(anchor="w")
        self.back.state(["disabled"])
        self.next.configure(text="完成", state="normal")

    def on_back(self):
        if self.step == 1:
            self.show_welcome()

    def on_next(self):
        if self.step == 0:
            self.show_options()
            return
        if self.step == 2:
            self.destroy()
            return
        self.next.configure(state="disabled")
        self.back.state(["disabled"])
        self.update_idletasks()
        upgrading = already_installed()
        try:
            install(self.autostart.get())
        except Exception as exc:
            self.show_done("安装失败：\n\n%s" % exc)
            return
        if upgrading:
            self.show_done(
                "已覆盖原来的安装，托盘已重新启动。\n\n"
                "登录状态保持不变。\n"
                "以后开机自动运行，不用再点「启动服务」。\n"
                "Cursor 若已打开，请执行一次 Developer: Reload Window。"
            )
            return
        self.show_done(
            "托盘已启动，服务已开启。\n\n"
            "如果弹出了浏览器，登录一次并允许这台电脑即可。\n"
            "以后开机自动运行，不用再点「启动服务」。\n"
            "Cursor 若已打开，钩子会自动加载；没有生效时重开一次 Cursor。"
        )


def install(autostart):
    src = payload_dir()
    exe_name = "AI-model-assistant.exe"
    if not os.path.isfile(os.path.join(src, exe_name)):
        raise RuntimeError("安装包内容不完整，缺少托盘程序。")
    dest = install_dir()
    replace_install(src, dest)
    completed = run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            os.path.join(dest, "install_hooks.ps1"),
            "-InstallRoot",
            dest,
        ]
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(detail[:500] or "写入 Cursor 钩子失败。")
    target = os.path.join(dest, exe_name).replace("'", "''")
    work = dest.replace("'", "''")
    uninstall = os.path.join(dest, "uninstall.bat").replace("'", "''")
    startup = ""
    if autostart:
        startup = (
            "$startup=[Environment]::GetFolderPath('Startup'); "
            "$s2=$ws.CreateShortcut((Join-Path $startup 'AI大模型助手.lnk')); "
            "$s2.TargetPath='%s'; $s2.WorkingDirectory='%s'; $s2.Save(); "
        ) % (target, work)
    else:
        startup = (
            "Remove-Item -Force -ErrorAction SilentlyContinue "
            "(Join-Path ([Environment]::GetFolderPath('Startup')) 'AI大模型助手.lnk'); "
        )
    script = (
        "$ws=New-Object -ComObject WScript.Shell; "
        "$d=[Environment]::GetFolderPath('Desktop'); "
        "$s=$ws.CreateShortcut((Join-Path $d 'AI大模型助手.lnk')); "
        "$s.TargetPath='%s'; $s.WorkingDirectory='%s'; $s.Save(); "
        "%s"
        "$menu=[Environment]::GetFolderPath('Programs'); "
        "$dir=Join-Path $menu 'AI大模型助手'; New-Item -ItemType Directory -Force -Path $dir | Out-Null; "
        "$s3=$ws.CreateShortcut((Join-Path $dir 'AI大模型助手.lnk')); "
        "$s3.TargetPath='%s'; $s3.WorkingDirectory='%s'; $s3.Save(); "
        "$s4=$ws.CreateShortcut((Join-Path $dir '卸载.lnk')); "
        "$s4.TargetPath='%s'; $s4.WorkingDirectory='%s'; $s4.Save()"
    ) % (target, work, startup, target, work, uninstall, work)
    run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script])
    subprocess.Popen([os.path.join(dest, exe_name)], cwd=dest, creationflags=hidden())


def main():
    Wizard().mainloop()


if __name__ == "__main__":
    main()
