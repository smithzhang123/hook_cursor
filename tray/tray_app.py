# -*- coding: utf-8 -*-
"""Background tray. No main window. Right-click to log in, reset, or quit."""
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

# This Python build does not put the script folder on sys.path, so the
# modules beside this file would otherwise be missing.
_TRAY_DIR = os.path.dirname(os.path.abspath(__file__))
if _TRAY_DIR not in sys.path:
    sys.path.insert(0, _TRAY_DIR)

SERVER = os.environ.get("HOOK_CURSOR_SERVER", "https://jiejiudanche.com")
SERVICE = threading.Event()
SERVICE.set()
BUSY = threading.Event()
_BUSY_BITMAP = None
_INSTANCE_MUTEX = None


def runtime_dir():
    base = os.environ.get("HOOK_CURSOR_HOME")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".hook_cursor")
    os.makedirs(base, exist_ok=True)
    return base


def config_path():
    return os.path.join(runtime_dir(), "config.json")


def load_config():
    path = config_path()
    existed = os.path.isfile(path)
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("server", SERVER)
    data.setdefault("token", "")
    data.setdefault("email", "")
    data.setdefault("username", "")
    if not existed:
        save_config(data)
    return data


def save_config(data):
    with open(config_path(), "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def account_name(payload):
    name = str((payload or {}).get("username") or "").strip()
    if name:
        return name
    label = str((payload or {}).get("email") or "").strip()
    if label and "@" not in label:
        return label
    return ""


def request_json(method, path, payload=None, token="", timeout=110):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(load_config()["server"].rstrip("/") + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except (OSError, ValueError):
            body = {}
        if isinstance(body, dict) and body.get("error"):
            return body
        return {"ok": False, "error": "云端返回 %s" % exc.code}
    except (urllib.error.URLError, TimeoutError, ValueError):
        return {"ok": False, "unreachable": True, "error": "连不上云端服务。请先启动 server。"}


def alive_path():
    return os.path.join(runtime_dir(), "hook.alive")


def write_alive():
    path = alive_path()
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(str(time.time()))
    os.replace(temporary, path)


def clear_alive():
    try:
        os.remove(alive_path())
    except OSError:
        pass


def report_service(on):
    token = load_config().get("token") or ""
    if not token:
        return
    request_json("POST", "/api/v1/service", {"on": bool(on)}, token, timeout=5)


def touch_alive(stop):
    """Keep the heartbeat file fresh. Network pings must not run on this thread."""
    while not stop.is_set():
        if SERVICE.is_set() and signed_in():
            try:
                write_alive()
            except OSError:
                pass
        else:
            clear_alive()
        stop.wait(1)
    clear_alive()


def ping_service(stop):
    reported = False
    while not stop.is_set():
        on = SERVICE.is_set() and signed_in()
        if on:
            report_service(True)
            reported = True
        elif reported:
            report_service(False)
            reported = False
        if stop.wait(10):
            break
    if reported:
        report_service(False)


def configured_server():
    return (load_config().get("server") or SERVER).rstrip("/")


def is_local_server(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")


def install_root():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def python_for_server():
    if not getattr(sys, "frozen", False):
        return sys.executable
    chosen = os.environ.get("HOOK_CURSOR_PYTHON", r"D:\software\python\python.exe")
    return chosen if os.path.isfile(chosen) else sys.executable


def server_up():
    try:
        with urllib.request.urlopen(configured_server() + "/", timeout=10) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, ValueError):
        return False


def ensure_server():
    if server_up():
        return True
    if not is_local_server(configured_server()):
        return False
    root = install_root()
    script = os.path.join(root, "server", "start_local.py")
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000 | 0x00000200
    subprocess.Popen([python_for_server(), script], cwd=root, **kwargs)
    deadline = time.time() + 15
    while time.time() < deadline:
        if server_up():
            return True
        time.sleep(0.4)
    return False


_STAMP_TAIL = re.compile(r"(?:\r?\n)+模型：[^\r\n]*\s*$")


def with_model_stamp(text, model):
    """Keep exactly one model stamp on answers returned through the tray."""
    body = str(text or "").rstrip()
    while True:
        updated = _STAMP_TAIL.sub("", body).rstrip()
        if updated == body:
            break
        body = updated
    label = " ".join(str(model or "").split()) or "未知模型"
    if not body:
        return "模型：" + label
    return body + "\n\n模型：" + label


def write_out(identity, payload):
    folder = os.path.join(runtime_dir(), "out")
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, identity + ".json")
    temporary = target + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    os.replace(temporary, target)


def hint(icon, message):
    if icon is None:
        return
    text = " ".join(str(message).split())
    if len(text) > 180:
        text = text[:179] + "…"
    try:
        icon.notify(text, "AI大模型助手")
    except Exception:
        pass


def prompt_preview(job):
    text = " ".join(str(job.get("prompt") or "").split())
    if not text and job.get("images"):
        text = "附带图片"
    if len(text) > 42:
        text = text[:41] + "…"
    return text or "当前这句话"


def local_package(job):
    from local_actions import prefetch_for_prompt
    from local_read import prepare

    prompt, images = prepare(job.get("prompt") or "", job.get("cwd") or "", job.get("refs") or [])
    prompt = prefetch_for_prompt(prompt)
    if not images and job.get("images"):
        images = job.get("images") or []
    return prompt, images


def poll_local_jobs(stop):
    """Serve cloud-issued local probes while the tray service is on.

    Chat requests block one thread waiting for the model; probes must run on
    another thread so read_local_info can round-trip during that wait.
    """
    while not stop.wait(0.8):
        if not SERVICE.is_set() or not signed_in():
            continue
        if not server_up():
            continue
        config = load_config()
        token = config.get("token") or ""
        if not token:
            continue
        pending = request_json("GET", "/api/v1/local/pending", None, token, timeout=8)
        if not pending.get("ok"):
            continue
        for job in pending.get("jobs") or []:
            if stop.is_set():
                break
            try:
                from local_actions import run_job

                result = run_job(job)
            except Exception as exc:
                result = {"ok": False, "error": "本机执行异常：%s" % exc}
            request_json(
                "POST",
                "/api/v1/local/result",
                {"id": job.get("id"), "result": result},
                token,
                timeout=15,
            )


def handle_job(path, icon):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            job = json.load(handle)
    except (OSError, ValueError):
        return
    identity = str(job.get("id") or "")
    if not identity:
        return
    if not SERVICE.is_set():
        try:
            os.remove(path)
        except OSError:
            pass
        return
    config = load_config()
    if not signed_in():
        write_out(identity, {"skip": True})
        try:
            os.remove(path)
        except OSError:
            pass
        return
    if not server_up() and not server_up():
        hint(icon, "云端没有回复，这句话交给 Cursor。")
        write_out(identity, {"skip": True})
        try:
            os.remove(path)
        except OSError:
            pass
        return
    hint(icon, "正在发给服务：" + prompt_preview(job))
    result = {"ok": False, "error": "云端没有返回答案。"}
    mark_busy(icon, True)
    try:
        try:
            prompt, images = local_package(job)
        except Exception as exc:
            prompt = (job.get("prompt") or "") + "\n\n【本地文件】\n托盘读取本机文件失败：%s" % exc
            images = job.get("images") or []
        result = request_json(
            "POST",
            "/api/v1/chat",
            {
                "prompt": prompt,
                "cwd": job.get("cwd") or "",
                "images": images,
            },
            config["token"],
        )
    finally:
        mark_busy(icon, False)
    if result.get("ok"):
        answer = result.get("answer") or ""
        try:
            from local_write import apply_files, blocks_from_answer

            staged = list(result.get("files") or [])
            extra, cleaned = blocks_from_answer(answer)
            if extra:
                answer = cleaned
                staged.extend(extra)
            notes = apply_files(staged, job.get("cwd") or "", job.get("prompt") or "")
        except Exception as exc:
            notes = ["本机写入失败：%s" % exc]
        try:
            from local_archive import ensure_archive

            notes.extend(ensure_archive(job.get("prompt") or "", job.get("cwd") or "", notes))
        except Exception as exc:
            notes.append("本机打包失败：%s" % exc)
        if notes:
            answer = answer.rstrip() + "\n\n【本机文件】\n" + "\n".join(notes)
            hint(icon, notes[-1])
        else:
            model_hint = str(result.get("model") or "").strip()
            if model_hint:
                hint(icon, "服务已返回（模型：%s），正在写回对话。" % model_hint)
            else:
                hint(icon, "服务已返回，正在写回这条对话。")
        model_name = str(result.get("model") or "").strip()
        answer = with_model_stamp(answer, model_name)
        write_out(identity, {"ok": True, "answer": answer})
    else:
        error = str(result.get("error") or "云端没有返回答案。")
        if result.get("unreachable"):
            hint(icon, "云端没有回复，这句话交给 Cursor。")
            write_out(identity, {"skip": True})
        else:
            model_name = str(result.get("model") or "").strip()
            if model_name:
                error = with_model_stamp(error, model_name)
            hint(icon, "服务没有完成：" + error)
            write_out(identity, {"ok": False, "error": error})
    try:
        os.remove(path)
    except OSError:
        pass


def poll_inbox(stop, icon):
    folder = os.path.join(runtime_dir(), "inbox")
    os.makedirs(folder, exist_ok=True)
    while not stop.is_set():
        try:
            names = list(os.listdir(folder))
        except OSError:
            names = []
        for name in names:
            if name.endswith(".json"):
                handle_job(os.path.join(folder, name), icon)
        stop.wait(0.3)


def signed_in():
    config = load_config()
    return bool(config.get("token") and str(config.get("username") or "").strip())


def apply_device_token(result, icon=None, notice="这台电脑已授权。"):
    config = load_config()
    config["token"] = result["token"]
    config["username"] = account_name(result)
    config["email"] = config["username"]
    save_config(config)
    if icon is not None:
        try:
            icon.update_menu()
        except Exception:
            pass
    hint(icon, notice)


def wait_device(device_code, icon=None, seconds=180, stop=None, notice="这台电脑已授权。"):
    deadline = time.time() + max(30, int(seconds))
    while time.time() < deadline:
        if stop is not None and stop.is_set():
            return False
        result = request_json("POST", "/api/device/poll", {"device_code": device_code})
        if result.get("status") == "approved" and result.get("token"):
            apply_device_token(result, icon, notice)
            return True
        if result.get("status") == "expired":
            return False
        if stop is not None:
            if stop.wait(2):
                return False
        else:
            time.sleep(2)
    return False


def login_flow(icon=None):
    started = request_json("POST", "/api/device/start", {})
    device_code = started.get("device_code")
    user_code = started.get("user_code")
    if not device_code or not user_code:
        hint(icon, started.get("error") or "登录服务没有响应。")
        return
    hint(icon, "已打开授权页面，请在网页点「授权这台电脑」。")
    webbrowser.open(load_config()["server"].rstrip("/") + "/account?code=" + urllib.parse.quote(user_code))
    wait_device(device_code, icon, 180, notice="登录成功。")


def keep_device_offer(stop, icon=None):
    """Keep a pending device code while the tray is up, so the website authorize button works even after login."""
    while not stop.is_set():
        started = request_json("POST", "/api/device/start", {})
        device_code = started.get("device_code")
        if not device_code:
            if stop.wait(8):
                return
            continue
        wait_device(device_code, icon, 240, stop=stop, notice="这台电脑已授权。")
        if stop.wait(1):
            return


def open_account():
    webbrowser.open(load_config()["server"].rstrip("/") + "/account")


def new_chat():
    config = load_config()
    if config.get("token"):
        request_json("POST", "/api/v1/reset", {}, config["token"])


def busy_bitmap():
    global _BUSY_BITMAP
    if _BUSY_BITMAP:
        return _BUSY_BITMAP
    import ctypes
    from ctypes import wintypes
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (16, 16), (255, 255, 255, 0))
    draw = ImageDraw.Draw(image)
    draw.arc((2, 2, 13, 13), start=300, end=210, fill=(11, 87, 208, 255), width=2)
    raw = image.transpose(Image.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA")

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    header = BITMAPINFOHEADER()
    header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    header.biWidth = 16
    header.biHeight = 16
    header.biPlanes = 1
    header.biBitCount = 32
    header.biCompression = 0
    bits = ctypes.c_void_p()
    screen = ctypes.windll.user32.GetDC(0)
    handle = ctypes.windll.gdi32.CreateDIBSection(
        screen, ctypes.byref(header), 0, ctypes.byref(bits), None, 0
    )
    ctypes.windll.user32.ReleaseDC(0, screen)
    if not handle or not bits:
        return None
    ctypes.memmove(bits, raw, len(raw))
    _BUSY_BITMAP = handle
    return handle


def install_busy_mark():
    import pystray._win32 as backend
    from pystray._util import win32

    original = backend.Icon._create_menu_item

    def create_menu_item(self, descriptor, callbacks):
        info = original(self, descriptor, callbacks)
        if getattr(descriptor, "text", "") == "关闭服务" and BUSY.is_set():
            bitmap = busy_bitmap()
            if bitmap:
                info.fMask |= win32.MIIM_BITMAP
                info.hbmpItem = bitmap
        return info

    backend.Icon._create_menu_item = create_menu_item


def mark_busy(icon, active):
    if active:
        BUSY.set()
    else:
        BUSY.clear()
    if icon is not None:
        try:
            icon.update_menu()
        except Exception:
            pass


def make_icon():
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (64, 64), "#0b57d0")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((8, 8, 56, 56), radius=12, fill="#0b57d0", outline="white", width=3)
    draw.text((18, 22), "AI", fill="white")
    return image


def already_running():
    """Return True when another tray process holds the single-instance mutex."""
    global _INSTANCE_MUTEX
    if os.name != "nt":
        return False
    kernel = ctypes.windll.kernel32
    kernel.SetLastError(0)
    handle = kernel.CreateMutexW(None, False, "Local\\AIModelAssistant")
    if not handle:
        return False
    if kernel.GetLastError() == 183:
        kernel.CloseHandle(handle)
        ctypes.windll.user32.MessageBoxW(
            None,
            "托盘已经在运行，不会再次启动。",
            "AI大模型助手",
            0x40,
        )
        return True
    _INSTANCE_MUTEX = handle
    return False


def main():
    if already_running():
        return
    import pystray
    from pystray import Menu, MenuItem

    if os.name == "nt":
        install_busy_mark()
    stop = threading.Event()
    threading.Thread(target=touch_alive, args=(stop,), daemon=True).start()
    threading.Thread(target=ping_service, args=(stop,), daemon=True).start()

    def on_login(icon, _item):
        threading.Thread(target=login_flow, args=(icon,), daemon=True).start()

    def on_account(_icon, _item):
        open_account()

    def on_new(_icon, _item):
        new_chat()

    def on_quit(icon, _item):
        stop.set()
        icon.stop()

    def on_start(icon, _item):
        def work():
            if not ensure_server():
                if is_local_server(configured_server()):
                    hint(icon, "本机服务没有启动起来。")
                else:
                    hint(icon, "连不上云端服务。")
                return
            SERVICE.set()
            try:
                write_alive()
            except OSError:
                pass
            hint(icon, "服务已启动。这个窗口里发出的问题会走服务。")
            icon.update_menu()

        threading.Thread(target=work, daemon=True).start()

    def on_stop(icon, _item):
        SERVICE.clear()
        clear_alive()
        hint(icon, "服务已关闭。Cursor 恢复原来的对话。")
        icon.update_menu()

    def title(_item):
        config = load_config()
        if not config.get("token"):
            return "未登录"
        return (config.get("username") or "").strip() or "未登录"

    def refresh_name(icon):
        config = load_config()
        token = config.get("token") or ""
        if not token:
            return
        result = request_json("GET", "/api/v1/me", None, token, timeout=8)
        error = str(result.get("error") or "")
        if "连不上" in error or (error.startswith("云端返回") and "401" not in error):
            return
        name = account_name(result) if result.get("ok") else ""
        if name:
            config["username"] = name
            config["email"] = name
        else:
            config["token"] = ""
            config["username"] = ""
            config["email"] = ""
        save_config(config)
        try:
            icon.update_menu()
        except Exception:
            pass

    menu = Menu(
        MenuItem(title, None, enabled=False),
        MenuItem("登录", on_login, visible=lambda _item: not signed_in()),
        MenuItem("已授权", None, enabled=False, visible=lambda _item: signed_in()),
        MenuItem("启动服务", on_start, visible=lambda _item: signed_in(), enabled=lambda _item: not SERVICE.is_set()),
        MenuItem("关闭服务", on_stop, visible=lambda _item: signed_in(), enabled=lambda _item: SERVICE.is_set()),
        MenuItem("余额和套餐", on_account, enabled=lambda _item: signed_in()),
        MenuItem("新对话", on_new, enabled=lambda _item: signed_in()),
        MenuItem("退出程序", on_quit),
    )
    # X11 WM_NAME is latin-1. A Chinese title crashes the xorg backend.
    tray_title = "AI" if os.name != "nt" else "AI大模型助手"
    icon = pystray.Icon("ai-model-assistant", make_icon(), tray_title, menu)

    def setup(ready):
        ready.visible = True
        threading.Thread(target=refresh_name, args=(ready,), daemon=True).start()
        threading.Thread(target=poll_inbox, args=(stop, ready), daemon=True).start()
        threading.Thread(target=poll_local_jobs, args=(stop,), daemon=True).start()
        threading.Thread(target=keep_device_offer, args=(stop, ready), daemon=True).start()
        if not signed_in():
            threading.Thread(target=login_flow, args=(ready,), daemon=True).start()

    icon.run(setup)
    stop.set()
    try:
        os.remove(os.path.join(runtime_dir(), "hook.alive"))
    except OSError:
        pass


if __name__ == "__main__":
    main()
