```python
import os
import shutil
import subprocess
import tempfile
import traceback
from pathlib import Path
from tkinter import Tk, filedialog, messagebox

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUTPUT = ROOT / "installer"
NAME = "AI Model Assistant"
VERSION = "1.0.0"


def find_compiler():
    found = shutil.which("ISCC.exe")
    if found:
        return Path(found)

    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(key)
        if not base:
            continue
        for folder in ("Inno Setup 6", "Programs/Inno Setup 6"):
            path = Path(base) / folder / "ISCC.exe"
            if path.is_file():
                return path
    return None


def get_compiler():
    compiler = find_compiler()
    if compiler:
        return compiler

    if shutil.which("winget") and messagebox.askyesno(
        "安装打包组件",
        "需要 Inno Setup 6 来生成安装包。\n"
        "是否下载安装？仅打包电脑需要此组件。"
    ):
        subprocess.run([
            "winget", "install",
            "--id", "JRSoftware.InnoSetup",
            "--exact",
            "--source", "winget"
        ], check=True)

    compiler = find_compiler()
    if not compiler:
        raise RuntimeError(
            "缺少 Inno Setup 6。\n"
            "官方下载：https://jrsoftware.org/isdl.php"
        )
    return compiler


def select_program():
    folders = [
        ROOT / "dist",
        HERE / "dist",
        ROOT / "release",
        HERE / "release"
    ]

    candidates = []
    for folder in folders:
        if not folder.exists():
            continue
        for exe in folder.rglob("*.exe"):
            if exe.stem.lower() in (
                "ai-model-assistant",
                "ai_model_assistant",
                "tray_app"
            ):
                candidates.append(exe)

    if len(candidates) == 1:
        return candidates[0].resolve()

    selected = filedialog.askopenfilename(
        title="请选择正式发布目录中的托盘主程序",
        initialdir=str(next(
            (p for p in folders if p.exists()), ROOT
        )),
        filetypes=[("Windows 程序", "*.exe")]
    )
    if not selected:
        raise RuntimeError("未选择托盘主程序。")

    return Path(selected).resolve()


def check_release(folder):
    if folder in (ROOT, HERE, ROOT.parent):
        raise RuntimeError("不能直接将项目源码目录作为发布目录。")

    if folder == OUTPUT or folder in OUTPUT.parents:
        raise RuntimeError("安装包输出目录不能位于发布目录内部。")

    sensitive = []
    for path in folder.rglob("*"):
        name = path.name.lower()
        if (
            name in {
                ".git", ".cursor", "sms_pepper",
                "smtp.env", ".env", "hook_cursor.db",
                "credentials.json", "token.json"
            }
            or name.endswith((
                ".env", ".db", ".db-wal", ".db-shm",
                ".sqlite", ".sqlite3", ".pfx",
                ".p12", ".key"
            ))
            or path.is_symlink()
            or (
                path.is_dir()
                and getattr(os.path, "isjunction", lambda p: False)(path)
            )
        ):
            sensitive.append(str(path.relative_to(folder)))

    if sensitive:
        raise RuntimeError(
            "发布目录中存在敏感文件或链接，已停止打包：\n\n"
            + "\n".join(sensitive[:20])
        )


def build():
    compiler = get_compiler()
    release_script = HERE / "build_release.bat"

    if release_script.exists():
        if messagebox.askyesno(
            "构建安装包",
            "是否先重新编译托盘程序？\n\n"
            "选择“否”将使用已有发布文件。"
        ):
            subprocess.run(
                ["cmd.exe", "/d", "/c", "call build_release.bat"],
                cwd=HERE,
                check=True
            )

    program = select_program()
    folder = program.parent

    check_release(folder)

    if not messagebox.askyesno(
        "确认发布目录",
        f"主程序：{program.name}\n\n"
        f"发布目录：{folder}\n\n"
        "将打包该目录下的程序及其运行依赖。\n"
        "请确认目录仅包含正式发布文件，"
        "没有个人账号、登录信息或私人配置。"
    ):
        return

    OUTPUT.mkdir(parents=True, exist_ok=True)

    script = r'''
[Setup]
AppId={{6B47E927-7449-4EC0-A852-96815AB09771}
AppName=AI Model Assistant
AppVersion=@VERSION@
AppPublisher=AI Model Assistant
DefaultDirName={localappdata}\Programs\AI Model Assistant
DefaultGroupName=AI Model Assistant
OutputDir=@OUTPUT@
OutputBaseFilename=AI-Model-Assistant-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableWelcomePage=yes
DisableReadyPage=no
UninstallDisplayIcon={app}\@EXE@
CloseApplications=yes
RestartApplications=no
UsePreviousAppDir=yes
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
SetupWindowTitle=安装 AI Model Assistant
ButtonNext=下一步(&N) >
ButtonBack=< 上一步(&B)
ButtonInstall=安装(&I)
ButtonFinish=完成(&F)
ButtonCancel=取消
WizardSelectTasks=选择安装选项
SelectTasksDesc=请选择需要启用的功能。
SelectTasksLabel2=安装时需要执行以下哪些操作？
WizardReady=准备安装
ReadyLabel1=安装程序已准备好安装 AI Model Assistant。
ReadyLabel2a=点击“安装”开始安装。
WizardInstalling=正在安装
InstallingLabel=正在安装 AI Model Assistant，请稍候……
FinishedHeadingLabel=安装完成
FinishedLabel=AI Model Assistant 已成功安装。
ClickFinish=点击“完成”退出安装程序。

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"
Name: "autostart"; Description: "登录 Windows 时自动启动"; Flags: unchecked

[Files]
Source: "@SOURCE@\*"; DestDir: "{app}"; Excludes: ".git\*,.cursor\*,__pycache__\*,*.pyc,*.log,*.env,*.db,*.db-wal,*.db-shm,sms_pepper,*.spec"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\AI Model Assistant"; Filename: "{app}\@EXE@"; WorkingDir: "{app}"
Name: "{userdesktop}\AI Model Assistant"; Filename: "{app}\@EXE@"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userstartup}\AI Model Assistant"; Filename: "{app}\@EXE@"; WorkingDir: "{app}"; Tasks: autostart

[Run]
Filename: "{app}\@EXE@"; Description: "立即启动 AI Model Assistant"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
'''

    script = (
        script.replace("@VERSION@", VERSION)
        .replace("@OUTPUT@", str(OUTPUT))
        .replace("@SOURCE@", str(folder))
        .replace("@EXE@", program.name)
    )

    with tempfile.TemporaryDirectory() as tmp:
        iss = Path(tmp) / "setup.iss"
        iss.write_text(script, encoding="utf-8-sig")
        subprocess.run([str(compiler), str(iss)], check=True)

    result = OUTPUT / "AI-Model-Assistant-Setup.exe"
    if not result.is_file():
        raise RuntimeError("未找到生成的安装包。")

    size = result.stat().st_size / 1024 / 1024

    messagebox.showinfo(
        "打包成功",
        f"安装包已生成：\n{result}\n\n"
        f"文件大小：{size:.2f} MB"
    )
    subprocess.Popen(["explorer.exe", "/select,", str(result)])


if __name__ == "__main__":
    window = Tk()
    window.withdraw()

    try:
        build()
    except Exception as exc:
        traceback.print_exc()
        messagebox.showerror("打包失败", str(exc))
    finally:
        window.destroy()
```