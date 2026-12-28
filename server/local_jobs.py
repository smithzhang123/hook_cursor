# -*- coding: utf-8 -*-
"""In-memory local probe jobs. Cloud agent asks; tray on the user's PC answers."""
import threading
import time
import uuid

_LOCK = threading.Lock()
_JOBS = {}
_MAX_AGE = 180


def _purge_locked(now=None):
    now = time.time() if now is None else now
    dead = [job_id for job_id, job in _JOBS.items() if now - job["created_at"] > _MAX_AGE]
    for job_id in dead:
        job = _JOBS.pop(job_id, None)
        if job is not None:
            job["event"].set()


def create(user_id, kind, args=None, timeout=90):
    job_id = uuid.uuid4().hex
    event = threading.Event()
    job = {
        "id": job_id,
        "user_id": int(user_id),
        "kind": str(kind or "system").strip().lower() or "system",
        "args": args if isinstance(args, dict) else {},
        "created_at": time.time(),
        "timeout": float(timeout or 90),
        "event": event,
        "result": None,
        "taken": False,
    }
    with _LOCK:
        _purge_locked()
        _JOBS[job_id] = job
    return job_id


def pending_for(user_id):
    uid = int(user_id)
    now = time.time()
    items = []
    with _LOCK:
        _purge_locked(now)
        for job in _JOBS.values():
            if job["user_id"] != uid:
                continue
            if job["result"] is not None:
                continue
            if job["taken"]:
                continue
            job["taken"] = True
            items.append(
                {
                    "id": job["id"],
                    "kind": job["kind"],
                    "args": job["args"],
                }
            )
    return items


def submit_result(user_id, job_id, result):
    uid = int(user_id)
    with _LOCK:
        job = _JOBS.get(str(job_id or ""))
        if job is None or job["user_id"] != uid:
            return False
        job["result"] = result if isinstance(result, dict) else {"ok": False, "error": "结果格式不对"}
        job["event"].set()
        return True


def wait_result(job_id, timeout=90):
    with _LOCK:
        job = _JOBS.get(str(job_id or ""))
    if job is None:
        return {"ok": False, "error": "本机任务不存在或已过期。"}
    job["event"].wait(timeout=float(timeout or 90))
    with _LOCK:
        current = _JOBS.pop(str(job_id or ""), job)
    if current.get("result") is None:
        return {
            "ok": False,
            "error": "托盘没有在限定时间内完成本机任务。请确认托盘已启动服务。",
        }
    return current["result"]
