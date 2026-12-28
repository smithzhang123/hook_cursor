# -*- coding: utf-8 -*-
"""Desktop control helpers for the tray (Windows-first)."""
import base64
import os
import shutil
import subprocess
import time
import webbrowser

MAX_SHOT_BYTES = 900000


def _ok(**kwargs):
    payload = {"ok": True}
    payload.update(kwargs)
    return payload


def _err(message, **kwargs):
    payload = {"ok": False, "error": str(message)}
    payload.update(kwargs)
    return payload


def _cursor_cmd():
    candidates = []
    local = os.environ.get("LOCALAPPDATA") or ""
    if local:
        candidates.append(
            os.path.join(local, "Programs", "cursor", "resources", "app", "bin", "cursor.cmd")
        )
        candidates.append(os.path.join(local, "Programs", "cursor", "Cursor.exe"))
    which = shutil.which("cursor") or shutil.which("cursor.cmd")
    if which:
        candidates.insert(0, which)
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return ""


def open_agent(args):
    """Open a new Cursor / Grok Build Agent (Glass) window for the workspace."""
    cwd = str((args or {}).get("cwd") or (args or {}).get("path") or "").strip()
    if cwd and not os.path.isdir(cwd):
        return _err("工作区不存在：%s" % cwd, cwd=cwd)
    cmd = _cursor_cmd()
    if not cmd:
        return _err("本机没有找到 Cursor / Grok Build 可执行文件")
    launch = [cmd, "--glass"]
    if cwd:
        launch.append(cwd)
    creationflags = 0x00000008 | 0x00000010  # DETACHED_PROCESS | CREATE_NEW_CONSOLE-ish soft
    try:
        if cmd.lower().endswith(".cmd") or cmd.lower().endswith(".bat"):
            subprocess.Popen(
                " ".join('"%s"' % part if " " in part else part for part in launch),
                shell=True,
                cwd=cwd or None,
                creationflags=0x08000000,
            )
        else:
            subprocess.Popen(
                launch,
                cwd=cwd or None,
                creationflags=0x00000008,
                close_fds=True,
            )
    except OSError as exc:
        return _err(str(exc), command=launch)
    return _ok(action="open_agent", command=launch, cwd=cwd or "")


def open_url(args):
    url = str((args or {}).get("url") or "").strip()
    if not url:
        return _err("缺少 url")
    if not (url.startswith("http://") or url.startswith("https://") or url.startswith("file:")):
        return _err("只允许 http/https/file 链接")
    try:
        webbrowser.open(url)
    except Exception as exc:
        return _err(str(exc), url=url)
    return _ok(action="open_url", url=url)


def list_windows(_args=None):
    if os.name != "nt":
        return _err("当前系统不支持列窗口")
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    items = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        items.append({"hwnd": int(hwnd), "title": title[:200]})
        return len(items) < 80

    user32.EnumWindows(callback, 0)
    return _ok(action="list_windows", windows=items)


def focus_window(args):
    if os.name != "nt":
        return _err("当前系统不支持切换窗口")
    import ctypes
    from ctypes import wintypes

    title = str((args or {}).get("title") or "").strip().lower()
    hwnd_value = (args or {}).get("hwnd")
    user32 = ctypes.windll.user32
    target = None
    if hwnd_value:
        try:
            target = int(hwnd_value)
        except (TypeError, ValueError):
            return _err("hwnd 无效")
    elif title:
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            text = buf.value
            if title in text.lower():
                found.append(int(hwnd))
                return False
            return True

        user32.EnumWindows(callback, 0)
        if not found:
            return _err("没有找到标题包含「%s」的窗口" % title)
        target = found[0]
    else:
        return _err("请提供 title 或 hwnd")

    if not user32.IsWindow(target):
        return _err("窗口句柄无效", hwnd=target)
    user32.ShowWindow(target, 9)  # SW_RESTORE
    user32.SetForegroundWindow(target)
    return _ok(action="focus_window", hwnd=target)


def _vk_map():
    return {
        "enter": 0x0D,
        "return": 0x0D,
        "tab": 0x09,
        "esc": 0x1B,
        "escape": 0x1B,
        "space": 0x20,
        "backspace": 0x08,
        "delete": 0x2E,
        "up": 0x26,
        "down": 0x28,
        "left": 0x25,
        "right": 0x27,
        "home": 0x24,
        "end": 0x23,
        "f1": 0x70,
        "f2": 0x71,
        "f3": 0x72,
        "f4": 0x73,
        "f5": 0x74,
        "ctrl": 0x11,
        "control": 0x11,
        "alt": 0x12,
        "shift": 0x10,
        "win": 0x5B,
        "cmd": 0x5B,
    }


def _press_vk(user32, vk, down=True):
    flags = 0 if down else 0x0002
    user32.keybd_event(vk, 0, flags, 0)


def hotkey(args):
    if os.name != "nt":
        return _err("当前系统不支持热键")
    import ctypes

    keys = (args or {}).get("keys")
    if isinstance(keys, str):
        parts = [part.strip() for part in keys.replace("+", " ").split() if part.strip()]
    elif isinstance(keys, (list, tuple)):
        parts = [str(part).strip() for part in keys if str(part).strip()]
    else:
        parts = []
    if not parts:
        return _err("缺少 keys，例如 ctrl+n 或 [\"ctrl\",\"n\"]")
    mapping = _vk_map()
    vks = []
    for part in parts:
        lower = part.lower()
        if lower in mapping:
            vks.append(mapping[lower])
        elif len(part) == 1:
            code = ctypes.windll.user32.VkKeyScanW(ord(part))
            if code == -1:
                return _err("无法映射按键：%s" % part)
            vks.append(code & 0xFF)
        else:
            return _err("不支持的按键：%s" % part)
    # Block dangerous combos.
    joined = "+".join(p.lower() for p in parts)
    blocked = ("win+l", "ctrl+alt+del", "alt+f4", "ctrl+shift+esc")
    if joined in blocked:
        return _err("该热键被安全策略拦截：%s" % joined)
    user32 = ctypes.windll.user32
    for vk in vks:
        _press_vk(user32, vk, True)
        time.sleep(0.02)
    for vk in reversed(vks):
        _press_vk(user32, vk, False)
        time.sleep(0.02)
    return _ok(action="hotkey", keys=parts)


def type_text(args):
    if os.name != "nt":
        return _err("当前系统不支持模拟输入")
    import ctypes

    text = str((args or {}).get("text") or "")
    if not text:
        return _err("缺少 text")
    if len(text) > 2000:
        return _err("单次输入最多 2000 字")
    # Refuse locking / runaway paste of secrets patterns is out of scope; keep length limited.
    user32 = ctypes.windll.user32

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_ushort),
            ("wScan", ctypes.c_ushort),
            ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class INPUT(ctypes.Structure):
        class _I(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        _anonymous_ = ("i",)
        _fields_ = [("type", ctypes.c_ulong), ("i", _I)]

    KEYEVENTF_UNICODE = 0x0004
    KEYEVENTF_KEYUP = 0x0002
    extra = ctypes.c_ulong(0)
    for ch in text:
        scan = ord(ch)
        down = INPUT(type=1, ki=KEYBDINPUT(0, scan, KEYEVENTF_UNICODE, 0, ctypes.pointer(extra)))
        up = INPUT(
            type=1,
            ki=KEYBDINPUT(0, scan, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, ctypes.pointer(extra)),
        )
        user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(INPUT))
        user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))
        time.sleep(0.005)
    return _ok(action="type_text", chars=len(text))


def screenshot(args):
    if os.name != "nt":
        return _err("当前系统不支持截屏")
    try:
        from PIL import ImageGrab
    except ImportError:
        return _err("本机缺少 Pillow，无法截屏")
    folder = os.path.join(os.path.expanduser("~"), ".hook_cursor", "shots")
    os.makedirs(folder, exist_ok=True)
    path = str((args or {}).get("path") or "").strip()
    if not path:
        path = os.path.join(folder, "shot-%d.png" % int(time.time()))
    try:
        image = ImageGrab.grab(all_screens=True)
        # Shrink for transfer if needed.
        max_side = int((args or {}).get("max_side") or 1280)
        width, height = image.size
        if max(width, height) > max_side:
            scale = max_side / float(max(width, height))
            image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))))
        image.save(path, format="PNG", optimize=True)
    except Exception as exc:
        return _err(str(exc))
    raw = open(path, "rb").read()
    payload = {
        "action": "screenshot",
        "path": path,
        "width": image.size[0],
        "height": image.size[1],
        "bytes": len(raw),
    }
    if len(raw) <= MAX_SHOT_BYTES and (args or {}).get("return_base64", True):
        payload["encoding"] = "base64"
        payload["content"] = base64.b64encode(raw).decode("ascii")
    else:
        payload["note"] = "截图已保存到本机路径，体积较大未内嵌 base64"
    return _ok(**payload)


def notify(args):
    title = str((args or {}).get("title") or "AI大模型助手")[:80]
    text = str((args or {}).get("text") or (args or {}).get("message") or "").strip()
    if not text:
        return _err("缺少提示内容")
    if os.name != "nt":
        return _err("当前系统不支持弹窗提示")
    import ctypes

    ctypes.windll.user32.MessageBoxW(None, text[:500], title, 0x40)
    return _ok(action="notify", title=title, text=text[:200])


_ACTIONS = {
    "open_agent": open_agent,
    "open_url": open_url,
    "list_windows": list_windows,
    "focus_window": focus_window,
    "hotkey": hotkey,
    "type_text": type_text,
    "screenshot": screenshot,
    "notify": notify,
}


def run_control(args):
    action = str((args or {}).get("action") or "").strip().lower()
    if not action:
        return _err(
            "缺少 action。可用：open_agent / open_url / list_windows / focus_window / "
            "hotkey / type_text / screenshot / notify"
        )
    handler = _ACTIONS.get(action)
    if handler is None:
        return _err("不支持的 action：%s" % action, action=action)
    return handler(args or {})
