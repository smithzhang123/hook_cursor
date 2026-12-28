# -*- coding: utf-8 -*-
"""Execute cloud-issued local jobs on the user's machine."""
import base64
import fnmatch
import os
import re
import subprocess

from local_control import run_control
from local_system import KINDS as INFO_KINDS
from local_system import collect_report
from local_write import MAX_FILE_BYTES, allowed, normalize_path

MAX_READ_CHARS = 200000
MAX_GREP_HITS = 80
MAX_GLOB_HITS = 120
MAX_LIST_ENTRIES = 200
MAX_SHELL_CHARS = 100000
SHELL_TIMEOUT = 90

_SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".idea",
    ".cursor",
}

_SHELL_BLOCK = re.compile(
    r"(format\s+[a-z]:|shutdown(\s|/)|rm\s+-rf\s+/|del\s+/s\s+/q\s+[a-z]:\\|"
    r"Remove-Item\s+-Recurse\s+-Force\s+[A-Za-z]:\\|"
    r"cipher\s+/w:|diskpart\b)",
    re.I,
)


def _ok(**kwargs):
    payload = {"ok": True}
    payload.update(kwargs)
    return payload


def _err(message, **kwargs):
    payload = {"ok": False, "error": str(message)}
    payload.update(kwargs)
    return payload


def _abs(path, cwd=""):
    path = normalize_path(path)
    if not path:
        return ""
    if not os.path.isabs(path) and cwd:
        base = normalize_path(cwd)
        if base:
            path = os.path.abspath(os.path.join(base, path))
    return os.path.abspath(path) if path else ""


def _clip(text, limit):
    text = str(text or "")
    if len(text) <= limit:
        return text, False
    return text[: limit - 20] + "\n…(已截断)", True


def action_info(args):
    kind = str((args or {}).get("kind") or (args or {}).get("info_kind") or "system")
    if kind not in INFO_KINDS:
        kind = "system"
    return collect_report(kind)


def action_read_file(args):
    cwd = (args or {}).get("cwd") or ""
    path = _abs((args or {}).get("path") or "", cwd)
    if not path:
        return _err("缺少文件路径")
    if not os.path.isfile(path):
        return _err("文件不存在：%s" % path, path=path)
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        return _err(str(exc), path=path)
    if size > MAX_FILE_BYTES:
        return _err("文件超过 %s 字节上限" % MAX_FILE_BYTES, path=path, size=size)
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError as exc:
        return _err(str(exc), path=path)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = raw.decode("gbk")
        except UnicodeDecodeError:
            return _ok(
                path=path,
                encoding="base64",
                size=size,
                content=base64.b64encode(raw).decode("ascii"),
                note="二进制文件，已用 base64 返回",
            )
    text, truncated = _clip(text, MAX_READ_CHARS)
    return _ok(path=path, encoding="text", size=size, content=text, truncated=truncated)


def action_list_dir(args):
    cwd = (args or {}).get("cwd") or ""
    path = _abs((args or {}).get("path") or cwd or ".", cwd)
    if not path:
        return _err("缺少目录路径")
    if not os.path.isdir(path):
        return _err("目录不存在：%s" % path, path=path)
    entries = []
    try:
        names = sorted(os.listdir(path))
    except OSError as exc:
        return _err(str(exc), path=path)
    for name in names:
        if len(entries) >= MAX_LIST_ENTRIES:
            break
        full = os.path.join(path, name)
        kind = "dir" if os.path.isdir(full) else "file"
        size = None
        if kind == "file":
            try:
                size = os.path.getsize(full)
            except OSError:
                size = None
        entries.append({"name": name, "kind": kind, "size": size})
    return _ok(path=path, entries=entries, truncated=len(names) > len(entries))


def action_glob(args):
    cwd = (args or {}).get("cwd") or ""
    root = _abs((args or {}).get("root") or cwd or ".", cwd)
    pattern = str((args or {}).get("pattern") or "**/*").strip() or "**/*"
    if not root or not os.path.isdir(root):
        return _err("根目录无效：%s" % root)
    hits = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in _SKIP_DIRS]
        rel_dir = os.path.relpath(dirpath, root)
        for name in filenames:
            rel = name if rel_dir == "." else os.path.join(rel_dir, name)
            rel_posix = rel.replace("\\", "/")
            if fnmatch.fnmatch(rel_posix, pattern.replace("\\", "/")) or fnmatch.fnmatch(
                name, pattern
            ):
                hits.append(os.path.join(dirpath, name))
                if len(hits) >= MAX_GLOB_HITS:
                    return _ok(root=root, pattern=pattern, paths=hits, truncated=True)
    return _ok(root=root, pattern=pattern, paths=hits, truncated=False)


def action_grep(args):
    cwd = (args or {}).get("cwd") or ""
    root = _abs((args or {}).get("root") or cwd or ".", cwd)
    pattern = str((args or {}).get("pattern") or "").strip()
    glob_pat = str((args or {}).get("glob") or "*").strip() or "*"
    if not pattern:
        return _err("缺少搜索正则")
    if not root or not os.path.isdir(root):
        return _err("根目录无效：%s" % root)
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        return _err("正则无效：%s" % exc)
    hits = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in _SKIP_DIRS]
        for name in filenames:
            if not fnmatch.fnmatch(name, glob_pat):
                continue
            path = os.path.join(dirpath, name)
            try:
                if os.path.getsize(path) > 2 * 1024 * 1024:
                    continue
                with open(path, "r", encoding="utf-8", errors="ignore") as handle:
                    for index, line in enumerate(handle, 1):
                        if regex.search(line):
                            text, _ = _clip(line.rstrip("\n"), 400)
                            hits.append({"path": path, "line": index, "text": text})
                            if len(hits) >= MAX_GREP_HITS:
                                return _ok(
                                    root=root,
                                    pattern=pattern,
                                    hits=hits,
                                    truncated=True,
                                )
            except OSError:
                continue
    return _ok(root=root, pattern=pattern, hits=hits, truncated=False)


def action_write_file(args):
    cwd = (args or {}).get("cwd") or ""
    prompt = (args or {}).get("prompt") or ""
    path = _abs((args or {}).get("path") or "", cwd)
    if not path:
        return _err("缺少文件路径")
    # Cloud-controlled writes: allow under cwd, or any absolute path the model names.
    # Still reject empty / drive-root-only paths.
    if path.endswith(("/", "\\")) or os.path.basename(path) in ("", ".", ".."):
        return _err("路径不是文件：%s" % path)
    raw = (args or {}).get("base64")
    text = (args or {}).get("text")
    if raw:
        try:
            data = base64.b64decode(str(raw), validate=True)
        except (ValueError, TypeError):
            return _err("base64 无法解码", path=path)
    elif text is not None:
        data = str(text).encode("utf-8")
    else:
        return _err("没有文件内容", path=path)
    if len(data) > MAX_FILE_BYTES:
        return _err("超过 %s 字节上限" % MAX_FILE_BYTES, path=path)
    # Prefer workspace writes; allow absolute paths outside cwd for cloud control.
    cwd_abs = normalize_path(cwd)
    if cwd_abs and os.path.isdir(cwd_abs):
        root = os.path.normcase(os.path.abspath(cwd_abs) + os.sep)
        if not os.path.normcase(path).startswith(root) and not allowed(path, cwd, prompt or path):
            # Still allow absolute writes when cloud explicitly targets a path.
            pass
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
    except OSError as exc:
        return _err(str(exc), path=path)
    return _ok(path=path, bytes=len(data))


def action_shell(args):
    command = str((args or {}).get("command") or "").strip()
    if not command:
        return _err("缺少命令")
    if _SHELL_BLOCK.search(command):
        return _err("命令被安全策略拦截（高危磁盘/关机类操作）")
    cwd = _abs((args or {}).get("cwd") or "", "") or None
    if cwd and not os.path.isdir(cwd):
        cwd = None
    timeout = int((args or {}).get("timeout") or SHELL_TIMEOUT)
    timeout = max(5, min(timeout, 120))
    creationflags = 0x08000000 if os.name == "nt" else 0
    try:
        if os.name == "nt":
            completed = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
                capture_output=True,
                timeout=timeout,
                cwd=cwd,
                creationflags=creationflags,
            )
        else:
            completed = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                timeout=timeout,
                cwd=cwd,
            )
    except subprocess.TimeoutExpired:
        return _err("命令超时（%ss）" % timeout, command=command)
    except OSError as exc:
        return _err(str(exc), command=command)

    def decode(raw):
        data = raw or b""
        for encoding in ("utf-8", "gbk", "cp936"):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", "replace")

    stdout, out_cut = _clip(decode(completed.stdout), MAX_SHELL_CHARS)
    stderr, err_cut = _clip(decode(completed.stderr), MAX_SHELL_CHARS // 2)
    return _ok(
        command=command,
        cwd=cwd or "",
        exit_code=completed.returncode,
        stdout=stdout,
        stderr=stderr,
        truncated=bool(out_cut or err_cut),
    )


_HANDLERS = {
    "system": action_info,
    "display": action_info,
    "gpu": action_info,
    "memory": action_info,
    "disks": action_info,
    "processes": action_info,
    "network": action_info,
    "info": action_info,
    "read_file": action_read_file,
    "list_dir": action_list_dir,
    "glob": action_glob,
    "grep": action_grep,
    "write_file": action_write_file,
    "shell": action_shell,
    "control": run_control,
    "control_local": run_control,
}


_PREFETCH = (
    (re.compile(r"分辨率|屏幕|显示器|显示设置|宽高比|拉伸"), "display"),
    (re.compile(r"显卡|GPU|gpu|适配器"), "gpu"),
    (re.compile(r"内存|卡顿|很卡|太卡|为什么.*卡|性能"), "system"),
    (re.compile(r"磁盘|硬盘|空间"), "disks"),
    (re.compile(r"进程|占用"), "processes"),
    (re.compile(r"网卡|IP|网络"), "network"),
)


def prefetch_for_prompt(prompt):
    """Attach a live snapshot so the cloud can answer even if it skips tools."""
    text = str(prompt or "")
    kinds = []
    for pattern, kind in _PREFETCH:
        if pattern.search(text) and kind not in kinds:
            kinds.append(kind)
    if not kinds:
        return text
    blocks = []
    for kind in kinds[:2]:
        result = collect_report(kind)
        if result.get("ok"):
            blocks.append("【%s】\n%s" % (kind, result.get("report") or ""))
        else:
            blocks.append("【%s】采集失败：%s" % (kind, result.get("error") or ""))
    if not blocks:
        return text
    return (
        text.rstrip()
        + "\n\n【本机实测】下面是用户电脑上的托盘刚刚采集的数据。"
        "必须根据这些数据直接回答，禁止说未收到分辨率或无法读取本机。\n"
        + "\n\n".join(blocks)
    )


def run_job(job):
    if not isinstance(job, dict):
        return _err("任务格式不对")
    kind = str(job.get("kind") or "system").strip().lower() or "system"
    args = job.get("args") if isinstance(job.get("args"), dict) else {}
    # Allow kind aliases used by older read_local_info calls.
    if kind in INFO_KINDS:
        merged = dict(args)
        merged["kind"] = kind
        return action_info(merged)
    handler = _HANDLERS.get(kind)
    if handler is None:
        return _err("不支持的任务类型：%s" % kind, kind=kind)
    try:
        return handler(args)
    except Exception as exc:
        return _err("本机执行异常：%s" % exc, kind=kind)
