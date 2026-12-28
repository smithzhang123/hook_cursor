# -*- coding: utf-8 -*-
"""Start the local server with the API key already saved by Cursor Agent."""
import os
import sys

import uvicorn

api = ""
model = ""
if sys.platform == "win32":
    try:
        import winreg

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\CursorAgent\Chat")
        api, _ = winreg.QueryValueEx(key, "apiKey")
        try:
            model, _ = winreg.QueryValueEx(key, "modelId")
        except OSError:
            model = ""
    except OSError:
        api = ""
        model = ""
if not api:
    api = os.environ.get("CURSOR_API_KEY", "")
if not model:
    model = os.environ.get("CURSOR_MODEL", "")

if not api:
    sys.stderr.write("没有找到 API key。\n")
    raise SystemExit(1)

os.environ["CURSOR_API_KEY"] = api
if model:
    os.environ["CURSOR_MODEL"] = model
sys.stderr.write("key_len=%d model=%s\n" % (len(api), model or "composer-2.5"))

if __name__ == "__main__":
    host = os.environ.get("HOOK_CURSOR_HOST", "0.0.0.0")
    port = int(os.environ.get("HOOK_CURSOR_PORT", "8787"))
    uvicorn.run(
        "server.app:app",
        host=host,
        port=port,
        app_dir=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    )
