# -*- coding: utf-8 -*-
"""Windows fixes required before the Cursor SDK starts its local bridge."""
import os
import subprocess
import sys
import time


def apply():
    if sys.platform != "win32":
        return
    real_get = getattr(os, "get_blocking", None)
    real_set = getattr(os, "set_blocking", None)

    def get_blocking(fd):
        if real_get is None:
            return True
        try:
            return real_get(fd)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 10038:
                return True
            raise

    def set_blocking(fd, blocking):
        if real_set is None:
            return None
        try:
            return real_set(fd, blocking)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 10038:
                return None
            raise

    os.get_blocking = get_blocking
    os.set_blocking = set_blocking

    from cursor_sdk import Cursor
    import cursor_sdk._bridge as bridge

    Cursor.configure(local={"use_http1_for_agent": True})
    original_popen = bridge.subprocess.Popen

    def popen(args, **kwargs):
        command = args[0] if isinstance(args, (list, tuple)) and args else str(args)
        if "cursor-sdk-bridge" in str(command).replace("\\", "/"):
            kwargs.setdefault("stdin", subprocess.DEVNULL)
            flags = kwargs.get("creationflags", 0)
            flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
            flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            kwargs["creationflags"] = flags
        return original_popen(args, **kwargs)

    bridge.subprocess.Popen = popen

    def pipe_has_data(fd):
        import ctypes
        import msvcrt
        from ctypes import wintypes

        handle = msvcrt.get_osfhandle(fd)
        avail = wintypes.DWORD()
        ok = ctypes.windll.kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(avail), None)
        if not ok:
            return False
        return avail.value > 0

    def read_discovery(process, timeout, lines=None):
        if process.stderr is None:
            raise bridge.CursorSDKError("Bridge process stderr is unavailable")
        buffered = lines if lines is not None else bridge.StderrLines()
        stream = process.stderr
        binary = getattr(stream, "buffer", stream)
        raw = getattr(binary, "raw", None)
        fd = raw.fileno() if raw is not None else stream.fileno()
        deadline = time.monotonic() + timeout
        stderr_lines = []

        def drain():
            while pipe_has_data(fd):
                read1 = getattr(binary, "read1", None)
                chunk = read1(8192) if read1 is not None else binary.read(8192)
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8", errors="replace")
                if not chunk:
                    last = buffered.finish()
                    if last is None:
                        return None
                    stderr_lines.append(last)
                    return bridge.parse_discovery_line(last)
                buffered.feed(chunk)
                while True:
                    line = buffered.pop_line()
                    if line is None:
                        break
                    stderr_lines.append(line)
                    found = bridge.parse_discovery_line(line)
                    if found is not None:
                        return found
            return None

        while time.monotonic() < deadline:
            found = drain()
            if found is not None:
                return found
            exit_code = process.poll()
            if exit_code is not None:
                found = drain()
                if found is not None:
                    return found
                detail = "".join(stderr_lines) + (buffered.finish() or "")
                raise bridge.CursorSDKError(
                    "Bridge exited before discovery with status %s: %s" % (exit_code, detail.strip())
                )
            time.sleep(0.05)
        detail = "".join(stderr_lines).strip()
        message = "Timed out waiting for bridge discovery"
        if detail:
            message = "%s: %s" % (message, detail[-500:])
        raise bridge.CursorSDKError(message)

    bridge._read_discovery = read_discovery
