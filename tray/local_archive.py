# -*- coding: utf-8 -*-
"""Pack a named local directory when the user asked for an encrypted file."""
import base64
import hashlib
import os
import re
import secrets
import sqlite3
import subprocess
import tempfile

_ASK_RE = re.compile(r"加密|打包|备份")
_OUT_RE = re.compile(r"放到\s*([^\s，。,]+)")


def _seven_zip():
    candidates = [
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "7-Zip", "7z.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "7-Zip", "7z.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return ""


def _source_dir(prompt, cwd):
    from local_read import mentioned_paths, resolve_path

    found = ""
    for raw in mentioned_paths(prompt or ""):
        resolved = resolve_path(raw, cwd or "")
        if resolved and os.path.isdir(resolved):
            if not found or len(resolved) > len(found):
                found = resolved
    return found


def _target_path(prompt, source):
    match = _OUT_RE.search(prompt or "")
    if not match or not source:
        return ""
    name = match.group(1).strip().strip('"').strip("'")
    if not name or name.endswith(("\\", "/")):
        return ""
    if os.path.isabs(name) or (len(name) > 2 and name[1] == ":"):
        return os.path.abspath(name)
    return os.path.abspath(os.path.join(os.path.dirname(source), name))


def _copy_tree(source, dest):
    copied = subprocess.run(
        ["robocopy", source, dest, "/E", "/COPY:DAT", "/R:1", "/W:1", "/NFL", "/NDL", "/NJH", "/NJS", "/NP"],
        check=False,
    )
    # 0–7 mean the copy finished. 8 and above mean files were missed.
    if copied.returncode >= 8:
        return False
    for current, _dirs, names in os.walk(source):
        for name in names:
            if not name.endswith(".db"):
                continue
            src = os.path.join(current, name)
            dst = os.path.join(dest, os.path.relpath(src, source))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            origin = sqlite3.connect(src)
            copy = sqlite3.connect(dst)
            try:
                origin.backup(copy)
            finally:
                copy.close()
                origin.close()
    return True


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_base64(archive, encoded_path):
    # Standard Base64 of the 7z bytes. certutil -encode wraps them in its own
    # header, so a normal Base64 decode does not start with the 7z signature.
    with open(archive, "rb") as reader, open(encoded_path, "wb") as writer:
        base64.encode(reader, writer)
        writer.flush()
        os.fsync(writer.fileno())


def _verify_archive(encoded_path, archive, decoded_path, zip_path, password):
    try:
        with open(encoded_path, "rb") as reader, open(decoded_path, "wb") as writer:
            base64.decode(reader, writer)
    except (OSError, ValueError):
        return "编码校验失败，已丢弃这次备份。"
    if not os.path.isfile(decoded_path) or _sha256(decoded_path) != _sha256(archive):
        return "编码校验失败，已丢弃这次备份。"
    checked = subprocess.run(
        [zip_path, "t", "-p" + password, decoded_path],
        check=False,
        capture_output=True,
    )
    if checked.returncode != 0:
        return "压缩包校验失败，已丢弃这次备份。"
    return ""


def pack_encrypted(source, target):
    zip_path = _seven_zip()
    if not zip_path:
        return "没有写入 %s。本机没有 7-Zip。" % target
    parent = os.path.dirname(os.path.abspath(target))
    if not parent or not os.path.isdir(parent):
        return "没有写入 %s。目标目录不存在。" % target
    password = secrets.token_hex(8)
    stage = tempfile.mkdtemp(prefix="hc-pack-")
    archive = os.path.join(tempfile.gettempdir(), "hc-%s.7z" % secrets.token_hex(4))
    decoded_path = os.path.join(tempfile.gettempdir(), "hc-%s.chk.7z" % secrets.token_hex(4))
    encoded_path = ""
    folder = os.path.basename(source.rstrip("\\/"))
    staged = os.path.join(stage, folder)
    try:
        if not _copy_tree(source, staged):
            return "没有写入 %s。复制项目失败。" % target
        made = subprocess.run(
            [zip_path, "a", "-t7z", "-mx=9", "-mhe=on", "-p" + password, archive, staged],
            check=False,
            capture_output=True,
        )
        if made.returncode != 0 or not os.path.isfile(archive):
            return "没有写入 %s。加密打包失败。" % target
        encoded_path = target + ".part"
        if os.path.exists(encoded_path):
            os.remove(encoded_path)
        try:
            _write_base64(archive, encoded_path)
        except OSError:
            return "没有写入 %s。文本编码失败。" % target
        if not os.path.isfile(encoded_path):
            return "没有写入 %s。文本编码失败。" % target
        problem = _verify_archive(encoded_path, archive, decoded_path, zip_path, password)
        if problem:
            return "没有写入 %s。%s" % (target, problem)
        try:
            os.replace(encoded_path, target)
        except OSError:
            return "没有写入 %s。无法覆盖目标文件。" % target
        encoded_path = ""
        size = os.path.getsize(target)
        return "已写入 %s（%d 字节，标准 Base64）。已核对解码结果与压缩包。解密密码：%s" % (target, size, password)
    finally:
        for path in (archive, decoded_path, encoded_path):
            if not path:
                continue
            try:
                os.remove(path)
            except OSError:
                pass
        try:
            import shutil
            shutil.rmtree(stage, ignore_errors=True)
        except OSError:
            pass


def ensure_archive(prompt, cwd, notes):
    if not _ASK_RE.search(prompt or ""):
        return []
    source = _source_dir(prompt, cwd)
    target = _target_path(prompt, source)
    if not source or not target:
        return []
    for line in notes or []:
        if str(line).startswith("已写入") and os.path.normcase(target) in os.path.normcase(str(line)):
            return []
    return [pack_encrypted(source, target)]
