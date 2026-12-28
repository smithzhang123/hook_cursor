# -*- coding: utf-8 -*-
"""Write files staged by the server. The server never touches this disk."""
import base64
import os
import re

MAX_FILE_BYTES = 16 * 1024 * 1024

_PATH_RE = re.compile(
    r'"((?:[A-Za-z]:\\[^"]+|/(?:[^"]+)))"'
    r"|'((?:[A-Za-z]:\\[^']+|/(?:[^']+)))'"
    r"|([A-Za-z]:[\\/][^\s\"']+)"
)


def normalize_path(path):
    path = str(path or "").strip().strip('"').strip("'").strip("`")
    # Models sometimes glue the workspace and an absolute path, or drop the slash after the drive.
    if os.name == "nt":
        found = re.findall(r"[A-Za-z]:[\\/][^\r\n`\"']+", path)
        if found:
            path = found[-1].strip().strip("`").strip('"').strip("'")
        elif re.match(r"^[A-Za-z]:[^\\/]", path):
            path = path[:2] + "\\" + path[2:]
    if path.startswith("file://"):
        path = path[7:]
    if os.name == "nt" and len(path) > 3 and path[0] == "/" and path[2] == ":":
        path = path[1:]
    if os.name == "nt" and re.match(r"^[A-Za-z]:", path):
        path = path.replace("/", os.sep)
    return path


def _parents(cwd, prompt):
    found = []
    cwd = normalize_path(cwd)
    if cwd and os.path.isdir(cwd):
        cwd = os.path.abspath(cwd)
        found.append(cwd)
        parent = os.path.dirname(cwd)
        if parent and parent != cwd:
            found.append(parent)
    for match in _PATH_RE.finditer(prompt or ""):
        raw = next(group for group in match.groups() if group)
        path = normalize_path(raw)
        if not path:
            continue
        if not os.path.isabs(path) and cwd:
            path = os.path.abspath(os.path.join(cwd, path))
        if os.path.isdir(path):
            found.append(os.path.abspath(path))
        elif os.path.isfile(path):
            found.append(os.path.dirname(os.path.abspath(path)))
        else:
            found.append(os.path.dirname(os.path.abspath(path)))
    return found


def name_in_prompt(name, prompt):
    return re.search(r"(?<![\w.])" + re.escape(name) + r"(?![\w.])", prompt or "", re.I) is not None


WRITE_INTENT_RE = re.compile(
    r"写|写入|保存|创建|新建|修改|改成|覆盖|生成|打包|修复|实现|补上|加上|删掉|删除"
)


def prompt_allows_write(prompt):
    text = str(prompt or "")
    return bool(WRITE_INTENT_RE.search(text) or _PATH_RE.search(text))


def allowed(path, cwd, prompt):
    path = os.path.abspath(path)
    name = os.path.basename(path)
    if not name or name in (".", ".."):
        return False
    cwd_abs = ""
    raw = normalize_path(cwd)
    if raw and os.path.isdir(raw):
        cwd_abs = os.path.abspath(raw)
        root = os.path.normcase(cwd_abs + os.sep)
        if os.path.normcase(path).startswith(root):
            return bool(name_in_prompt(name, prompt) or prompt_allows_write(prompt))
    if not name_in_prompt(name, prompt):
        return False
    parent = os.path.normcase(os.path.dirname(path))
    parents = []
    if cwd_abs:
        parents.append(os.path.normcase(os.path.dirname(cwd_abs)))
    for directory in _parents(cwd, prompt):
        parents.append(os.path.normcase(directory))
    return parent in parents


def blocks_from_answer(answer):
    pattern = re.compile(
        r"【写入文件】\s*路径[:：]\s*(?P<path>[^\r\n]+)\s*"
        r"编码[:：]\s*(?P<encoding>text|base64)\s*"
        r"内容[:：]\s*\n(?P<body>.*?)\n?【写入结束】",
        re.I | re.S,
    )
    files = []
    for match in pattern.finditer(answer or ""):
        path = match.group("path").strip()
        body = match.group("body")
        if match.group("encoding").lower() == "base64":
            files.append({"path": path, "base64": "".join(body.split())})
        else:
            files.append({"path": path, "base64": base64.b64encode(body.encode("utf-8")).decode("ascii")})
    cleaned = pattern.sub("", answer or "").strip()
    return files, cleaned


def apply_files(files, cwd, prompt):
    notes = []
    for item in files or []:
        if not isinstance(item, dict):
            continue
        path = normalize_path(item.get("path") or "")
        if path and not os.path.isabs(path):
            base = normalize_path(cwd)
            if base:
                path = os.path.abspath(os.path.join(base, path))
        if not path or not allowed(path, cwd, prompt):
            notes.append("没有写入 %s。路径不在这次提问允许的目录里。" % (path or "空路径"))
            continue
        try:
            data = base64.b64decode(str(item.get("base64") or ""), validate=True)
        except (ValueError, TypeError):
            notes.append("没有写入 %s。内容无法解码。" % path)
            continue
        if len(data) > MAX_FILE_BYTES:
            notes.append("没有写入 %s。超过 8 MB。" % path)
            continue
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            temporary = path + ".hookwrite"
            with open(temporary, "wb") as handle:
                handle.write(data)
            os.replace(temporary, path)
        except OSError as exc:
            notes.append("没有写入 %s。%s" % (path, exc))
            continue
        notes.append("已写入 %s（%d 字节）。" % (path, len(data)))
    return notes
