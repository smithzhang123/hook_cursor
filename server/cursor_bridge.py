# -*- coding: utf-8 -*-
"""Call Cursor with the server API key. No shell and no file tools.

write_local_file only stages bytes. The tray writes them on the user's machine.
"""
import base64
import json
import os
import re
import threading
import time

from server import win_bridge

win_bridge.apply()

_AGENT_LOCKS = {}
_AGENT_LOCKS_GUARD = threading.Lock()
_LIVE_AGENTS = {}
_LIVE_LIMIT = 4
_MAX_FILE_BYTES = 16 * 1024 * 1024
_MAX_FILES = 24
_WRITE_NOTE = (
    "【本机写入】修改用户电脑上的文件时，必须调用 write_local_file（同步写入托盘）。"
    "path 用绝对路径或相对工作区路径；内容用 text 或 base64。"
    "不要只给命令让用户自己改。若工具失败，可输出：\n"
    "【写入文件】\n路径: 绝对路径\n编码: text\n内容:\n文件正文\n【写入结束】\n"
)
_LOCAL_NOTE = (
    "【本机能力】本次会话已挂载托盘工具，必须直接调用这些名字，禁止调用 Shell/Glob/CallMcpTool，"
    "禁止声称工具未接入或无法操作本机："
    "read_local_info（system/display/gpu/memory/disks/processes/network）、"
    "read_local_file、list_local_dir、glob_local、grep_local、"
    "write_local_file、run_local_shell、control_local。"
    "control_local 可控制用户电脑桌面：action=open_agent（新开 Agent 窗口）、"
    "open_url、list_windows、focus_window、hotkey、type_text、screenshot、notify。"
    "用户要再开一个 Agent 对话框时立刻 control_local(action=open_agent, cwd=工作区)；"
    "问分辨率用 read_local_info(kind=display)；改代码先 read/grep 再 write；验证用 run_local_shell。"
    "只有工具返回 ok=false 时，才可说明失败原因；不要让用户自己点界面完成你能调用的操作。"
)


class BridgeError(Exception):
    pass


_MODEL_CACHE = {"at": 0.0, "items": None}
_MODEL_CACHE_SECONDS = 120


_EFFORT_EN = {
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "xhigh": "Extra High",
    "max": "Max",
}


def _clean_name(text):
    cleaned = "".join(ch for ch in str(text or "") if ch.isprintable() and ch not in "\u200b\u200c\u200d\ufeff")
    return re.sub(r"\s+", " ", cleaned).strip()


def _param_map(variant):
    if variant is None:
        return {}
    return {str(item.id): str(item.value) for item in variant.params}


def _effort_value(params):
    return params.get("reasoning_effort") or params.get("effort") or params.get("reasoning") or ""


def _fast_sibling(variants, variant):
    current = _param_map(variant)
    if "fast" not in current:
        return None
    target = dict(current)
    target["fast"] = "false" if current.get("fast") == "true" else "true"
    for other in variants:
        if _param_map(other) == target:
            return other
    return None


def _option_label(model_name, variant, fast_on):
    raw = _clean_name(getattr(variant, "display_name", "") or "") or model_name
    if raw.lower() == model_name.lower():
        effort = _EFFORT_EN.get(_effort_value(_param_map(variant)), "")
        raw = ("%s %s" % (model_name, effort)).strip()
    if fast_on:
        if "fast" not in raw.lower():
            raw = "%s Fast" % raw
        return raw
    raw = re.sub(r"\s*fast\b", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s+", " ", raw).strip()
    return raw or model_name


def _option_value(model_id, variant, is_default):
    if is_default:
        return model_id
    params = [{"id": key, "value": value} for key, value in _param_map(variant).items()]
    return json.dumps({"id": model_id, "params": params}, ensure_ascii=False, separators=(",", ":"))


def _family_note(model_id):
    ident = model_id.lower()
    if ident == "default":
        return "自动选择模型，不用自己指定。"
    if ident.startswith("composer"):
        return "适合日常改代码、按步骤完成任务。"
    if ident.startswith("grok"):
        return "适合写代码和需要推理的任务。"
    if "opus" in ident or "fable" in ident:
        return "适合复杂设计、大段修改和难题。"
    if "sonnet" in ident:
        return "适合多数编码任务，比 Opus 轻一些。"
    if "haiku" in ident:
        return "适合短回复和简单修改。"
    if "flash" in ident or "nano" in ident or "mini" in ident:
        return "速度优先，适合简单问题和短改动。"
    if ident.startswith("gemini"):
        return "适合代码和较长上下文。"
    if ident.startswith("gpt"):
        return "通用模型，适合编码和解释。"
    if "kimi" in ident or ident.startswith("glm") or "deepseek" in ident:
        return "适合中文和代码任务。"
    return "可用于编码和问答。"


def _cost_note(model_id, fast, effort):
    billing = "扣费按该档官方 token 价格，售价中 20% 为盈利。1 个额度 ¥0.02。"
    ident = model_id.lower()
    if ident == "default":
        return "消耗取决于云端实际选中的模型。未单独标价时按 Composer 2.5 普通档。" + billing
    if ident.startswith("composer"):
        if fast:
            return "Composer 2.5 Fast：输入 $3、缓存读取 $0.50、输出 $15 / 百万 token。" + billing
        return "Composer 2.5 普通档：输入 $0.50、缓存读取 $0.20、输出 $2.50 / 百万 token。" + billing
    heavy = ident.startswith("claude-opus") or ident.startswith("gpt") or "fable" in ident
    light = "flash" in ident or "haiku" in ident or "nano" in ident or "mini" in ident
    if heavy and fast:
        return "这一档本身就比 Composer 贵，Fast 通常再高几倍。本站仍按 Composer 2.5 普通档计价。" + billing
    if heavy and effort in ("xhigh", "max"):
        return "高推理档的云端标价明显高于 Composer。本站仍按 Composer 2.5 普通档计价。" + billing
    if heavy:
        return "这一档的云端标价明显高于 Composer。本站仍按 Composer 2.5 普通档计价。" + billing
    if light and not fast:
        return "这一档的云端标价通常比 Composer 低。本站仍按 Composer 2.5 普通档计价。" + billing
    if fast:
        return "Fast 按 Composer 2.5 Fast 的官方价格扣费。" + billing
    if effort in ("xhigh", "max"):
        return "超高推理的云端标价更高。本站仍按 Composer 2.5 普通档计价。" + billing
    return "本站按 Composer 2.5 普通档的官方 token 价格扣费。" + billing


def _option_note(model_id, params):
    fast = params.get("fast") == "true"
    effort = _effort_value(params)
    parts = [_family_note(model_id)]
    if "fast" in params:
        parts.append("Fast 优先速度，同样的问题回复更快。" if fast else "这是普通速度。")
    effort_note = {
        "low": "推理力度低，适合短修改。",
        "medium": "推理力度中等。",
        "high": "推理力度高，复杂任务更稳，也更慢。",
        "xhigh": "推理力度超高，适合难题，等待更久。",
        "max": "推理力度最高，适合最难的任务，等待最久。",
    }.get(effort)
    if effort_note:
        parts.append(effort_note)
    if params.get("thinking") == "true":
        parts.append("会先思考再回答。")
    context = params.get("context") or ""
    if context == "1m":
        parts.append("上下文约 1M，能一次看更长的代码，长输入更贵。")
    elif context == "500k":
        parts.append("上下文约 500K。")
    parts.append(_cost_note(model_id, fast, effort))
    return "".join(parts)


def _catalog_options(models):
    items = []
    seen_values = set()
    for model in models:
        model_id = _clean_name(getattr(model, "id", ""))
        if not model_id or model_id in {item["model_id"] for item in items}:
            continue
        model_name = _clean_name(getattr(model, "display_name", "")) or model_id
        variants = list(getattr(model, "variants", ()) or ())
        default = next((item for item in variants if item.is_default), None)
        if default is None and variants:
            default = variants[0]
        picked = []
        if default is not None:
            picked.append(default)
            sibling = _fast_sibling(variants, default)
            if sibling is not None:
                picked.append(sibling)
        if not picked:
            value = model_id
            if value in seen_values:
                continue
            seen_values.add(value)
            items.append({
                "value": value,
                "label": model_name,
                "note": _option_note(model_id, {}),
                "model_id": model_id,
                "default": True,
            })
            continue
        for index, variant in enumerate(picked):
            params = _param_map(variant)
            is_default = index == 0
            value = _option_value(model_id, variant, is_default)
            if value in seen_values:
                continue
            seen_values.add(value)
            items.append({
                "value": value,
                "label": _option_label(model_name, variant, params.get("fast") == "true"),
                "note": _option_note(model_id, params),
                "model_id": model_id,
                "default": is_default,
            })
    return items


def available_models():
    """Selectable models, including the Fast variant of each default. Empty means the catalog was not loaded."""
    now = time.time()
    cached = _MODEL_CACHE["items"]
    if cached is not None and now - _MODEL_CACHE["at"] < _MODEL_CACHE_SECONDS:
        return [dict(item) for item in cached], ""
    from server import db

    secret = db.peek_key_secret()
    if not secret:
        return [], "服务器还没有配置 API key，列不出可用模型。"
    try:
        from cursor_sdk import Cursor

        models = Cursor.models.list(api_key=secret)
    except Exception:
        return [], "没有取到云端模型列表，请稍后再打开这个页面。"
    items = _catalog_options(models)
    _MODEL_CACHE["at"] = now
    _MODEL_CACHE["items"] = items
    return [dict(item) for item in items], ""


def model_for_sdk(stored):
    """Plain ids stay plain. A saved Fast or other variant becomes a model selection."""
    text = str(stored or "").strip()
    if not text.startswith("{"):
        return text
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if not isinstance(data, dict) or not data.get("id"):
        return text
    params = []
    for item in data.get("params") or []:
        if isinstance(item, dict) and item.get("id"):
            params.append({"id": str(item["id"]), "value": str(item.get("value") or "")})
    if not params:
        return str(data["id"])
    return {"id": str(data["id"]), "params": params}


_STAMP_TAIL = re.compile(r"(?:\r?\n)+模型：[^\r\n]*\s*$")


def with_model_stamp(text, model):
    """One trailing model stamp on every answer the proxy returns."""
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


def model_label(stored, choices=None):
    text = str(stored or "").strip()
    items = choices
    if items is None:
        items, _error = available_models()
    for item in items or []:
        if item.get("value") == text:
            return item.get("label") or text
    for item in items or []:
        if item.get("default") and item.get("model_id") == text:
            return item.get("label") or text
    payload = model_for_sdk(text)
    if isinstance(payload, dict):
        return str(payload.get("id") or text)
    return text


# Composer 2.5 list price in hundredths of a USD per million tokens.
# Input, cache read, and output are billed separately. Cache write is not priced.
# USD/CNY is the ECB reference on 2026-12-17 (6.7051), rounded to 6.71.
_USD_CNY_HUNDREDTHS = 671
_COMPOSER_STANDARD = (50, 20, 250)
_COMPOSER_FAST = (300, 50, 1500)


def model_is_fast(stored):
    payload = model_for_sdk(stored)
    if isinstance(payload, dict):
        for item in payload.get("params") or []:
            if item.get("id") == "fast" and str(item.get("value") or "").lower() == "true":
                return True
        return False
    return "fast" in str(stored or "").lower()


def estimate_tokens(text):
    """CJK is about one token per character. Other text is about four characters per token."""
    cjk = 0
    other = 0
    for ch in text or "":
        code = ord(ch)
        if (
            0x4E00 <= code <= 0x9FFF
            or 0x3400 <= code <= 0x4DBF
            or 0x3040 <= code <= 0x30FF
            or 0xAC00 <= code <= 0xD7AF
        ):
            cjk += 1
        elif not ch.isspace():
            other += 1
    return cjk + (other + 3) // 4


def credits_for_tokens(input_tokens, output_tokens, cache_read_tokens=0, fast=False):
    """Credits for one turn. Profit is 20% of the price, so the price is 1.25 times list cost."""
    from server import db

    rates = _COMPOSER_FAST if fast else _COMPOSER_STANDARD
    weighted = (
        int(input_tokens or 0) * rates[0]
        + int(cache_read_tokens or 0) * rates[1]
        + int(output_tokens or 0) * rates[2]
    )
    if weighted <= 0:
        return 1
    # cost in fen is weighted * 6.71 / 1e6. Price is cost * 20/16, then divided by ¥0.02.
    numerator = weighted * _USD_CNY_HUNDREDTHS * db.CREDIT_PRICE_TENTHS
    denominator = db.CREDIT_COST_TENTHS * db.CREDIT_PRICE_CENTS * 100_000_000
    return max(1, (numerator + denominator - 1) // denominator)


def credits_for_turn(prompt, answer, usage, stored_model):
    fast = model_is_fast(stored_model)
    usage = usage or {}
    input_tokens = int(usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    cache_read_tokens = int(usage.get("cache_read_tokens") or 0)
    if input_tokens or output_tokens or cache_read_tokens:
        return credits_for_tokens(input_tokens, output_tokens, cache_read_tokens, fast=fast)
    return credits_for_tokens(estimate_tokens(prompt), estimate_tokens(answer), 0, fast=fast)


def _agent_lock(user_id, cwd):
    key = (str(user_id or ""), str(cwd or ""))
    with _AGENT_LOCKS_GUARD:
        lock = _AGENT_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _AGENT_LOCKS[key] = lock
        return lock


def _server_workdir(cwd, user_id):
    if cwd and os.path.isdir(cwd):
        return cwd
    root = os.environ.get("HOOK_CURSOR_DATA") or os.path.join(os.path.dirname(__file__), "..", "data")
    safe = "".join(ch for ch in str(user_id or "") if ch.isdigit()) or "0"
    work = os.path.join(root, "workspace", "user-%s" % safe)
    os.makedirs(work, exist_ok=True)
    return work


def stage_file(staged, args):
    if len(staged) >= _MAX_FILES:
        return {"ok": False, "error": "单次最多交给托盘 8 个文件。"}
    path = str((args or {}).get("path") or "").strip()
    if not path or path.endswith(("/", "\\")):
        return {"ok": False, "error": "缺少文件路径。"}
    raw = (args or {}).get("base64")
    text = (args or {}).get("text")
    if raw:
        try:
            data = base64.b64decode(str(raw), validate=True)
        except (ValueError, TypeError):
            return {"ok": False, "error": "base64 无法解码。"}
    elif text is not None:
        data = str(text).encode("utf-8")
    else:
        return {"ok": False, "error": "没有文件内容。"}
    if len(data) > _MAX_FILE_BYTES:
        return {"ok": False, "error": "单个文件超过 8 MB。"}
    staged.append({"path": path, "base64": base64.b64encode(data).decode("ascii")})
    return {"ok": True, "staged": path, "bytes": len(data)}


class _Stage:
    """Mutable file list so a kept-alive agent can stage a new request."""

    def __init__(self):
        self.items = []


def _drop_live(key):
    slot = _LIVE_AGENTS.pop(key, None)
    if slot is None:
        return
    try:
        slot["agent"].close()
    except Exception:
        pass


def _remember_live(key, slot):
    if key not in _LIVE_AGENTS and len(_LIVE_AGENTS) >= _LIVE_LIMIT:
        _drop_live(next(iter(_LIVE_AGENTS)))
    _LIVE_AGENTS[key] = slot


def _call_local(user_id, kind, args, timeout=90):
    from server import local_jobs

    job_id = local_jobs.create(user_id, kind, args or {}, timeout=timeout)
    return local_jobs.wait_result(job_id, timeout=timeout)


def _options(api_key, model, cwd, user_id, stage):
    from cursor_sdk import AgentOptions, CustomTool, LocalAgentOptions

    work = _server_workdir(cwd, user_id)
    workspace = cwd if cwd and cwd not in ("(未提供工作区)",) else work

    def with_cwd(args):
        payload = dict(args or {})
        if not payload.get("cwd"):
            payload["cwd"] = workspace
        return payload

    def execute_write(args, _context):
        payload = with_cwd(args)
        result = _call_local(user_id, "write_file", payload, timeout=60)
        # Keep a copy for the tray response notes when ok.
        if isinstance(result, dict) and result.get("ok"):
            staged = stage_file(
                stage.items,
                {
                    "path": payload.get("path"),
                    "text": payload.get("text"),
                    "base64": payload.get("base64"),
                },
            )
            if isinstance(staged, dict) and not staged.get("ok"):
                # Sync write already succeeded; staging failure is non-fatal.
                pass
        return result

    def execute_info(args, _context):
        kind = str((args or {}).get("kind") or "system").strip().lower() or "system"
        return _call_local(user_id, kind, with_cwd(args), timeout=60)

    def execute_read(args, _context):
        return _call_local(user_id, "read_file", with_cwd(args), timeout=60)

    def execute_list(args, _context):
        return _call_local(user_id, "list_dir", with_cwd(args), timeout=45)

    def execute_glob(args, _context):
        return _call_local(user_id, "glob", with_cwd(args), timeout=60)

    def execute_grep(args, _context):
        return _call_local(user_id, "grep", with_cwd(args), timeout=90)

    def execute_shell(args, _context):
        return _call_local(user_id, "shell", with_cwd(args), timeout=120)

    def execute_control(args, _context):
        return _call_local(user_id, "control", with_cwd(args), timeout=60)

    tools = {
        "write_local_file": CustomTool(
            description="在用户电脑上同步写入文件（经托盘落盘）。",
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "绝对路径或相对工作区路径"},
                    "text": {"type": "string", "description": "文本内容，与 base64 二选一"},
                    "base64": {"type": "string", "description": "文件字节的 base64"},
                },
                "required": ["path"],
            },
            execute=execute_write,
        ),
        "read_local_info": CustomTool(
            description="采集用户电脑硬件/分辨率/显卡/内存/磁盘/进程/网络。",
            input_schema={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "description": "system|display|gpu|memory|disks|processes|network",
                    },
                },
                "required": ["kind"],
            },
            execute=execute_info,
        ),
        "read_local_file": CustomTool(
            description="读取用户电脑上的文件内容。",
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "文件路径"},
                },
                "required": ["path"],
            },
            execute=execute_read,
        ),
        "list_local_dir": CustomTool(
            description="列出用户电脑上的目录。",
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "目录路径，默认工作区"},
                },
            },
            execute=execute_list,
        ),
        "glob_local": CustomTool(
            description="在用户电脑上按模式查找文件。",
            input_schema={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "如 **/*.py"},
                    "root": {"type": "string", "description": "搜索根目录，默认工作区"},
                },
                "required": ["pattern"],
            },
            execute=execute_glob,
        ),
        "grep_local": CustomTool(
            description="在用户电脑上按正则搜索文件内容。",
            input_schema={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "正则"},
                    "root": {"type": "string", "description": "搜索根目录，默认工作区"},
                    "glob": {"type": "string", "description": "文件名过滤，如 *.py"},
                },
                "required": ["pattern"],
            },
            execute=execute_grep,
        ),
        "run_local_shell": CustomTool(
            description="在用户电脑上执行命令（PowerShell）。用于验证、查询、安装等。",
            input_schema={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的命令"},
                    "cwd": {"type": "string", "description": "工作目录"},
                    "timeout": {"type": "integer", "description": "超时秒数，默认 90，最大 120"},
                },
                "required": ["command"],
            },
            execute=execute_shell,
        ),
        "control_local": CustomTool(
            description=(
                "控制用户电脑桌面：打开新的 Agent 窗口、打开网址、列/切窗口、热键、输入文字、截屏、弹窗提示。"
                "需要操作本机界面时必须调用本工具，不要让用户自己点。"
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "description": (
                            "open_agent|open_url|list_windows|focus_window|hotkey|type_text|screenshot|notify"
                        ),
                    },
                    "cwd": {"type": "string", "description": "open_agent 时的工作区路径"},
                    "path": {"type": "string", "description": "工作区或截图保存路径"},
                    "url": {"type": "string", "description": "open_url 的链接"},
                    "title": {"type": "string", "description": "focus_window / notify 的窗口或标题"},
                    "hwnd": {"type": "integer", "description": "focus_window 的窗口句柄"},
                    "keys": {
                        "description": "hotkey，如 ctrl+n 或 [\"ctrl\",\"n\"]",
                    },
                    "text": {"type": "string", "description": "type_text / notify 的文字"},
                    "message": {"type": "string", "description": "notify 的提示正文"},
                    "max_side": {"type": "integer", "description": "截图最长边，默认 1280"},
                    "return_base64": {"type": "boolean", "description": "截图是否返回 base64"},
                },
                "required": ["action"],
            },
            execute=execute_control,
        ),
    }
    return AgentOptions(
        model=(model or os.environ.get("CURSOR_MODEL") or "composer-2.5"),
        api_key=api_key,
        local=LocalAgentOptions(cwd=work, custom_tools=tools),
        tools=[],
    )


def _images(images):
    from cursor_sdk import SDKImage

    payloads = []
    for item in images or []:
        data = item.get("data") or ""
        mime = item.get("mime") or "image/png"
        if not data:
            continue
        payloads.append(SDKImage.from_data(data, mime))
    return payloads


def _answer_from(result, streamed):
    text = (streamed or "").strip()
    if text:
        return text
    value = getattr(result, "result", None)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return ""


def complete(api_key, model, cwd, prompt, images, agent_id, summary, user_id=""):
    if not api_key:
        raise BridgeError("服务器还没有可用的 API key。")
    if not prompt and not images:
        raise BridgeError("没有可发送的内容。")
    try:
        from cursor_sdk import Agent, SendOptions
    except ImportError as exc:
        raise BridgeError("服务器没有安装 cursor-sdk。") from exc

    created_new = False
    streamed = []
    live_key = (str(user_id or ""), str(cwd or ""), str(model or ""))

    def on_delta(update):
        if getattr(update, "type", "") == "text-delta":
            streamed.append(getattr(update, "text", "") or "")

    with _agent_lock(user_id, cwd):
        # Always create a fresh agent so custom tray tools are attached.
        # Resumed cloud agents often keep an old tool set without read_local_*.
        _drop_live(live_key)
        stage = _Stage()
        options = _options(api_key, model, cwd, user_id, stage)
        agent = Agent.create(options)
        created_new = True
        slot = {"agent": agent, "stage": stage}
        _remember_live(live_key, slot)
        agent_id = getattr(agent, "agent_id", None) or ""

        text = prompt or "请看附带的内容。"
        text = _WRITE_NOTE + "\n\n" + _LOCAL_NOTE + "\n\n" + text
        if summary:
            text = "此前对话摘要：\n%s\n\n当前问题：\n%s" % (summary[-1200:], text)
        body = {"text": text, "images": _images(images)} if images else text
        try:
            run = agent.send(body, SendOptions(on_delta=on_delta))
            result = run.wait()
        except Exception:
            _drop_live(live_key)
            raise
        files = list(slot["stage"].items)
        if getattr(result, "status", "finished") in ("error", "expired"):
            _drop_live(live_key)

    status = getattr(result, "status", "finished")
    if status in ("error", "expired"):
        raise BridgeError(str(getattr(result, "result", "") or status))
    answer = _answer_from(result, "".join(streamed))
    if not answer:
        raise BridgeError("模型没有返回文字。")
    usage = getattr(result, "usage", None)
    usage_payload = None
    if usage is not None:
        usage_payload = {
            "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
            "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
            "cache_read_tokens": int(getattr(usage, "cache_read_tokens", 0) or 0),
            "cache_write_tokens": int(getattr(usage, "cache_write_tokens", 0) or 0),
        }
    return {"answer": answer, "agent_id": agent_id or "", "files": files, "usage": usage_payload}
