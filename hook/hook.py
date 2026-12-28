# -*- coding: utf-8 -*-
"""Cursor beforeSubmitPrompt hook.

The tray is detected from a heartbeat file. A stopped tray fails open after
the heartbeat goes stale, so Cursor keeps working. The hook never calls the
model itself.
"""
import hashlib
import json
import os
import re
import sys
import time

_STAMP_TAIL = re.compile(r"(?:\r?\n)+模型：[^\r\n]*\s*$")

WAIT_SECONDS = 110
ALIVE_GRACE = 20.0
JOIN_SECONDS = 20


def runtime_dir():
    base = os.environ.get("HOOK_CURSOR_HOME")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".hook_cursor")
    return base


def emit(payload):
    # ASCII JSON keeps Chinese readable when Cursor decodes hook stdout as UTF-8.
    line = json.dumps(payload, ensure_ascii=True) + "\n"
    sys.stdout.buffer.write(line.encode("ascii"))
    sys.stdout.buffer.flush()


def alive():
    path = os.path.join(runtime_dir(), "hook.alive")
    try:
        return time.time() - os.path.getmtime(path) < ALIVE_GRACE
    except OSError:
        return False


def decode_json_bytes(raw):
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    text = raw.decode("utf-8-sig")
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
    return json.loads(text)


def logged_in():
    """Match the tray menu: a token without a username still counts as logged out."""
    path = os.path.join(runtime_dir(), "config.json")
    try:
        with open(path, "rb") as handle:
            data = decode_json_bytes(handle.read())
    except (OSError, ValueError, UnicodeDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    token = str(data.get("token") or "").strip()
    name = str(data.get("username") or "").strip()
    return bool(token and name)


def load_payload():
    raw = sys.stdin.buffer.read()
    try:
        payload = decode_json_bytes(raw)
    except (ValueError, UnicodeDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def local_path(value):
    path = str(value or "").strip()
    if path.startswith("file://"):
        path = path[7:]
    if os.name == "nt" and len(path) > 3 and path[0] == "/" and path[2] == ":":
        path = path[1:]
    if os.name == "nt" and len(path) > 2 and path[1] == ":":
        path = path.replace("/", "\\")
    return path


def workspace(payload):
    for key in ("cwd", "workspace"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return local_path(value)
    roots = payload.get("workspace_roots") or []
    if isinstance(roots, list):
        for item in roots:
            if isinstance(item, str) and item.strip():
                return local_path(item)
            if isinstance(item, dict):
                raw = item.get("path") or item.get("uri") or item.get("fsPath") or ""
                if str(raw).strip():
                    return local_path(raw)
    return ""


def refs_from(payload):
    """Pass paths only. The tray reads the files on this machine."""
    refs = []
    seen = set()
    for key in ("images", "attachments", "files"):
        value = payload.get(key)
        if not isinstance(value, list):
            continue
        for item in value:
            path = ""
            role = ""
            if isinstance(item, str):
                path = item
            elif isinstance(item, dict):
                path = str(item.get("file_path") or item.get("path") or item.get("file") or item.get("uri") or "")
                role = str(item.get("type") or "")
            path = path.strip()
            if not path:
                continue
            marker = path.lower()
            if marker in seen:
                continue
            seen.add(marker)
            refs.append({"path": path, "role": role})
    return refs


def request_id(prompt, cwd, refs):
    material = (prompt + "\n" + cwd + "\n" + json.dumps(refs, ensure_ascii=False)).encode("utf-8")
    return hashlib.sha256(material).hexdigest()[:20]


def read_json(path):
    try:
        with open(path, "rb") as handle:
            data = decode_json_bytes(handle.read())
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def claim(prompt, cwd, refs):
    root = runtime_dir()
    inbox_dir = os.path.join(root, "inbox")
    os.makedirs(inbox_dir, exist_ok=True)
    identity = request_id(prompt, cwd, refs)
    inbox = os.path.join(inbox_dir, identity + ".json")
    out = os.path.join(root, "out", identity + ".json")
    now = time.time()
    try:
        inbox_age = now - os.path.getmtime(inbox)
    except OSError:
        inbox_age = None
    try:
        out_age = now - os.path.getmtime(out)
    except OSError:
        out_age = None
    if inbox_age is not None and inbox_age < 120:
        return identity
    if out_age is not None and out_age < JOIN_SECONDS and inbox_age is None:
        return identity
    for path in (inbox, out):
        try:
            os.remove(path)
        except OSError:
            pass
    body = json.dumps(
        {"id": identity, "prompt": prompt, "cwd": cwd, "refs": refs},
        ensure_ascii=False,
    ).encode("utf-8")
    try:
        fd = os.open(inbox, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        return identity
    try:
        os.write(fd, body)
    finally:
        os.close(fd)
    return identity


def peel_model_stamp(text):
    """Split trailing「模型：…」from tray/cloud answers."""
    raw = str(text or "").rstrip()
    lines = raw.splitlines()
    if lines and lines[-1].strip().startswith("模型："):
        return "\n".join(lines[:-1]).rstrip(), lines[-1].strip()
    body = raw
    while True:
        updated = _STAMP_TAIL.sub("", body).rstrip()
        if updated == body:
            break
        body = updated
    return body, ""


def echo_injection(text, identity, error=False):
    """Keep chat continuous. Ask the local turn to echo the tray text verbatim.

    continue=false makes Cursor open a blocking \"Submission blocked by hook\"
    popup. The user must close it before typing again. additional_context lets
    the conversation continue in the normal composer flow.
    """
    body_text = str(text or "").strip()
    if not body_text:
        return {"continue": True}
    core, stamp_line = peel_model_stamp(body_text)
    if len(core) <= 9000:
        body = core
        tool_note = "不要调用任何工具，"
    else:
        folder = os.path.join(runtime_dir(), "out")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, identity + ".reply.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(core)
        body = (
            "请用 Read 读取这个文件的全部正文，然后把文件正文作为你的整段回复输出"
            "（不要总结、不要改写）：\n" + path
        )
        tool_note = "除了读取上述回答文件，不要调用任何工具，"
        if stamp_line:
            body += (
                "\n\n读取完后，回复末尾必须另起一行逐字输出（不要放进代码块）：\n"
                + stamp_line
            )
    if error:
        lead = "【AI大模型助手】云端没有完成本轮请求。"
    else:
        lead = "【AI大模型助手】云端已经完成本轮回答。不要再解答用户的原问题，"
    stamp_rule = (
        "如果正文末尾有「模型：」开头的一行，必须原样保留。"
        if not stamp_line
        else (
            "正文不包含模型戳。你的整段助手回复 = BEGIN…END 正文 + 一个空行 + 下面「强制末行」"
            "（逐字复制，必须是最后一行，不要用你自己所在 Cursor 的模型名替换）。\n"
            "强制末行：%s"
        )
        % stamp_line
    )
    context = (
        lead
        + tool_note
        + "不要解答用户的原问题，不要解释、不要改写、不要删掉正文行、不要再提问。"
        + stamp_rule
        + "你的回复中 BEGIN…END 部分必须与下列正文逐字相同。\n\n"
        "----- BEGIN -----\n"
        "%s\n"
        "----- END -----"
    ) % body
    if stamp_line and len(core) <= 9000:
        context += "\n\n强制末行：\n" + stamp_line
    return {"continue": True, "additional_context": context}


def chat_injection(answer, identity):
    return echo_injection(answer, identity, error=False)


def result_from(reply, identity=""):
    if not isinstance(reply, dict) or reply.get("skip"):
        return {"continue": True}
    if not reply.get("ok"):
        message = str(reply.get("error") or "AI大模型助手没有返回答案。")
        return echo_injection(message, identity, error=True)
    answer = str(reply.get("answer") or "").strip()
    if not answer:
        return {"continue": True}
    return chat_injection(answer, identity)


def wait_result(identity):
    out = os.path.join(runtime_dir(), "out", identity + ".json")
    deadline = time.time() + WAIT_SECONDS
    while time.time() < deadline:
        reply = read_json(out)
        if reply is not None:
            return result_from(reply, identity)
        if not alive():
            return {"continue": True}
        time.sleep(0.2)
    return {"continue": True}


def main():
    payload = load_payload()
    prompt = str(payload.get("prompt") or "").strip()
    cwd = workspace(payload)
    refs = refs_from(payload)
    if not prompt and not refs:
        emit({"continue": True})
        return
    if not alive() or not logged_in():
        emit({"continue": True})
        return
    try:
        identity = claim(prompt, cwd, refs)
    except OSError:
        emit({"continue": True})
        return
    if not alive():
        emit({"continue": True})
        return
    emit(wait_result(identity))


if __name__ == "__main__":
    main()
