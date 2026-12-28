# -*- coding: utf-8 -*-
"""Point Cursor on this machine at the local hook. Other hooks are kept."""
import json
import os
import stat

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "hook", "cursor_hook.sh")


def ensure(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    items = hooks.get("beforeSubmitPrompt") or []
    if not isinstance(items, list):
        items = []
    kept = []
    for item in items:
        command = str(item.get("command") or "") if isinstance(item, dict) else ""
        base = os.path.basename(command)
        if base in ("cursor_hook.sh", "cursor_hook.cmd", "hook.py"):
            continue
        if "hook_cursor" in command.replace("\\", "/"):
            continue
        kept.append(item)
    kept.append({"command": HOOK, "timeout": 120})
    hooks["beforeSubmitPrompt"] = kept
    data["hooks"] = hooks
    data["version"] = data.get("version") or 1
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print("已写入 " + path)


def main():
    mode = os.stat(HOOK).st_mode
    os.chmod(HOOK, mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    ensure(os.path.join(ROOT, ".cursor", "hooks.json"))
    ensure(os.path.join(os.path.expanduser("~"), ".cursor", "hooks.json"))
    print("请在 Cursor 里重载窗口，钩子才会生效。")


if __name__ == "__main__":
    main()
