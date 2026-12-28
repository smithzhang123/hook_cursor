# -*- coding: utf-8 -*-
"""Read the local disk in the tray. The server only receives text and images."""
import base64
import os
import re

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGES = 4
MAX_TEXT_BYTES = 256 * 1024
MAX_TEXT_CHARS = 200000
MAX_TEXT_TOTAL = 200000
MAX_TEXT_FILES = 24
MAX_NOTES = 8
MAX_TREE_LINES = 120
MAX_TREE_DEPTH = 3
MAX_WALK_DEPTH = 8
IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".ico": "image/x-icon",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
}
AUDIO_EXT = {
    ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".wma", ".opus", ".aiff", ".aif",
}
VIDEO_EXT = {
    ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mpeg", ".mpg", ".wmv", ".flv",
}
BINARY_EXT = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".zip", ".7z", ".rar", ".gz", ".tar", ".exe", ".dll", ".bin",
    ".psd", ".ai", ".woff", ".woff2", ".ttf", ".otf", ".db", ".sqlite",
}
SOURCE_EXT = {
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".vue", ".json", ".md", ".mdc",
    ".cmd", ".sh", ".html", ".css", ".toml", ".yml", ".yaml", ".txt", ".xml",
    ".ini", ".cfg", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".qml", ".ui", ".pro",
    ".cmake", ".cs", ".java", ".go", ".rs",
}
SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", "devel",
    "examples", "locales", "locale", "out", ".idea",
}
PRIORITY_NAMES = (
    "readme.md",
    "requirements.txt",
    "package.json",
    "pyproject.toml",
    "cargo.toml",
    "go.mod",
    "hooks.json",
)
PATH_RE = re.compile(
    r'"((?:[A-Za-z]:\\[^"]+|/(?:[^"]+)))"'
    r"|'((?:[A-Za-z]:\\[^']+|/(?:[^']+)))'"
    r"|([A-Za-z]:[\\/][^\s\"']+)"
)
ANALYZE_RE = re.compile(r"分析|架构|源码|代码|框架|结构|项目|目录")


def file_kind(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_MIME:
        return "image"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in VIDEO_EXT:
        return "video"
    if ext in BINARY_EXT:
        return "binary"
    return "text"


def file_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return None


def size_label(size):
    if size is None:
        return "大小未知"
    if size < 1024:
        return "%d B" % size
    if size < 1024 * 1024:
        return "%.1f KB" % (size / 1024.0)
    return "%.1f MB" % (size / (1024.0 * 1024.0))


def normalize_local_path(path):
    path = str(path or "").strip().strip('"').strip("'")
    if path.startswith("file://"):
        path = path[7:]
    if os.name == "nt" and len(path) > 3 and path[0] == "/" and path[2] == ":":
        path = path[1:]
    if os.name == "nt" and re.match(r"^[A-Za-z]:", path):
        path = path.replace("/", os.sep)
    return path


def resolve_path(path, cwd):
    path = normalize_local_path(path)
    cwd = normalize_local_path(cwd)
    if path and (os.path.isfile(path) or os.path.isdir(path)):
        return os.path.abspath(path)
    if path:
        trimmed = path
        while len(trimmed) > 3 and not (os.path.isfile(trimmed) or os.path.isdir(trimmed)):
            trimmed = trimmed[:-1]
        trimmed = trimmed.rstrip("\\/")
        if (
            trimmed
            and trimmed != path
            and (os.path.isfile(trimmed) or os.path.isdir(trimmed))
            and "\\" not in path[len(trimmed):]
            and "/" not in path[len(trimmed):]
            and len(trimmed.rstrip("\\/")) > 3
        ):
            return os.path.abspath(trimmed)
    if cwd and path and not os.path.isabs(path):
        joined = os.path.abspath(os.path.join(cwd, path))
        if os.path.isfile(joined) or os.path.isdir(joined):
            return joined
    return ""


def mentioned_paths(prompt):
    found = []
    for match in PATH_RE.finditer(prompt or ""):
        found.append(next(group for group in match.groups() if group))
    return found


def read_text_file(path):
    """Return (text, True) when the whole file fits.

    Oversized files return ("", False). Binary files and unreadable files
    return None. A prefix is never returned as though it were the file.
    """
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_TEXT_BYTES + 1)
    except OSError:
        return None
    if b"\x00" in raw[:8192]:
        return None
    if len(raw) > MAX_TEXT_BYTES:
        return "", False
    text = raw.decode("utf-8", errors="replace")
    if len(text) > MAX_TEXT_CHARS:
        return "", False
    return text, True


def collect_paths(prompt, cwd, refs):
    files = []
    dirs = []
    seen = set()

    def add(path, role):
        resolved = resolve_path(path, cwd)
        if not resolved:
            return
        key = os.path.normcase(resolved)
        if key in seen:
            return
        seen.add(key)
        if os.path.isdir(resolved):
            dirs.append(resolved)
        else:
            files.append((resolved, role or ""))

    for item in refs or []:
        if isinstance(item, str):
            add(item, "")
            continue
        if isinstance(item, dict):
            add(item.get("path") or item.get("file_path") or "", item.get("role") or item.get("type") or "")
    for path in mentioned_paths(prompt):
        add(path, "")
    return files, dirs, seen


def rank_score(relative, name):
    lower = relative.replace("\\", "/").lower()
    base = name.lower()
    depth = lower.count("/")
    score = 20 - depth
    if base in ("readme.md", "cmakelists.txt") and depth <= 2:
        score += 120
    if base in ("project_build.py", "plugin.json") and depth <= 4:
        score += 100
    if "plugins/bms_host/" in lower:
        score += 90
    if base.endswith(".pro") and depth <= 3:
        score += 70
    if "/dist/" in lower or "/examples/" in lower or "/locales/" in lower:
        score -= 100
    return score


def ranked_files(directory):
    found = []
    root = os.path.abspath(directory)
    for current, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
        depth = current[len(root):].count(os.sep)
        if depth > MAX_WALK_DEPTH:
            dirnames[:] = []
            continue
        for name in filenames:
            path = os.path.join(current, name)
            ext = os.path.splitext(name)[1].lower()
            if name.lower() in ("pnpm-lock.yaml", "package-lock.json", "yarn.lock", "cargo.lock"):
                continue
            if name.lower() not in PRIORITY_NAMES and ext not in SOURCE_EXT:
                continue
            if file_kind(path) != "text":
                continue
            relative = os.path.relpath(path, root)
            found.append((-rank_score(relative, name), depth, relative.lower(), path))
    found.sort()
    return [item[3] for item in found]


def render_tree(root):
    lines = [os.path.abspath(root)]
    truncated = {"done": False}

    def walk(directory, depth):
        if truncated["done"] or depth > MAX_TREE_DEPTH:
            return
        try:
            names = os.listdir(directory)
        except OSError:
            return
        names.sort(key=lambda name: (not os.path.isdir(os.path.join(directory, name)), name.lower()))
        indent = "  " * depth
        for name in names:
            if len(lines) >= MAX_TREE_LINES:
                lines.append("…（目录未列完）")
                truncated["done"] = True
                return
            path = os.path.join(directory, name)
            if os.path.isdir(path):
                lines.append("%s%s/" % (indent, name))
                if name not in SKIP_DIRS:
                    walk(path, depth + 1)
                continue
            lines.append("%s%s" % (indent, name))

    walk(root, 1)
    return "\n".join(lines)


def prepare(prompt, cwd, refs):
    prompt = str(prompt or "").strip()
    cwd = normalize_local_path(cwd)
    images = []
    texts = []
    notes = []
    text_total = 0
    files, dirs, seen = collect_paths(prompt, cwd, refs)

    def add_note(line):
        if len(notes) < MAX_NOTES:
            notes.append(line)

    def add_text(title, text):
        nonlocal text_total
        if text is None:
            return False
        room = MAX_TEXT_TOTAL - text_total
        if len(texts) >= MAX_TEXT_FILES or len(text) > room:
            add_note("- 文本 %s 超过单次文本上限，内容没有传给模型。" % title)
            return False
        text_total += len(text)
        texts.append((title, text))
        return True

    def display_name(path):
        if cwd:
            try:
                relative = os.path.relpath(path, cwd)
            except ValueError:
                relative = ""
            if relative and not relative.startswith(".."):
                return relative
        return os.path.basename(path)

    def absorb(path, role):
        kind = file_kind(path)
        name = os.path.basename(path)
        shown = display_name(path)
        size = file_size(path)
        label = "规则" if str(role).lower() == "rule" else ""
        if kind == "image":
            if len(images) >= MAX_IMAGES:
                add_note("- 图片 %s 超过单次 4 张上限，没有传给模型。" % name)
                return
            if size is not None and size > MAX_IMAGE_BYTES:
                add_note("- 图片 %s（%s）超过 4 MB，没有传给模型。" % (name, size_label(size)))
                return
            try:
                with open(path, "rb") as handle:
                    data = base64.b64encode(handle.read()).decode("ascii")
            except OSError:
                return
            ext = os.path.splitext(path)[1].lower()
            images.append({"name": name, "mime": IMAGE_MIME.get(ext, "application/octet-stream"), "data": data})
            return
        if kind in ("audio", "video"):
            title = "音频" if kind == "audio" else "视频"
            mime = ("audio/" if kind == "audio" else "video/") + os.path.splitext(path)[1].lower().lstrip(".")
            add_note("- %s %s（%s，%s）。接口只接收文字和图片，这段%s的内容没有传给模型。" % (title, name, mime, size_label(size), title))
            return
        if kind == "text":
            title = shown if not label else "%s %s" % (label, shown)
            loaded = read_text_file(path)
            if loaded is None:
                add_note("- 文件 %s（%s，%s）。这是二进制文件，内容没有内嵌。" % (name, os.path.splitext(path)[1].lower() or "未知类型", size_label(size)))
                return
            text, complete = loaded
            if not complete:
                add_note("- 文件 %s（%s）超过单次内嵌上限，内容没有传给模型。请读取磁盘上的完整文件。" % (shown, size_label(size)))
                return
            add_text(title, text)
            return
        add_note("- 文件 %s（%s，%s）。这是二进制文件，内容没有内嵌。" % (name, os.path.splitext(path)[1].lower() or "未知类型", size_label(size)))

    for path, role in files:
        absorb(path, role)

    expand = list(dirs)
    if cwd and os.path.isdir(cwd) and ANALYZE_RE.search(prompt):
        absolute = os.path.abspath(cwd)
        if os.path.normcase(absolute) not in seen:
            expand.append(absolute)
    for directory in expand:
        filled = False
        for path in ranked_files(directory):
            key = os.path.normcase(path)
            if key in seen:
                continue
            if len(texts) >= MAX_TEXT_FILES or text_total >= MAX_TEXT_TOTAL:
                add_note("- 还有文本文件没有内嵌。")
                filled = True
                break
            seen.add(key)
            absorb(path, "")
        if filled:
            break

    parts = []
    if prompt:
        parts.append(prompt)
    if cwd and os.path.isdir(cwd):
        parts.append("【本地目录】\n" + render_tree(cwd))
    elif cwd:
        parts.append("【本地目录】\n" + cwd)
    if texts:
        blocks = ["【本地文件】"]
        for title, text in texts:
            blocks.append("### %s\n%s" % (title, text))
        parts.append("\n\n".join(blocks))
    if notes:
        parts.append("【附带媒体】\n" + "\n".join(notes))
    return "\n\n".join(parts), images
