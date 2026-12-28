# -*- coding: utf-8 -*-
"""Send a login code through SMTP."""
import os
import smtplib
import sys
from email.message import EmailMessage

_DEV_FLAGS = ("HOOK_CURSOR_MAIL_DEV", "HOOK_CURSOR_SMS_DEV")


def _dev():
    return any(os.environ.get(name) == "1" for name in _DEV_FLAGS)


def _load_local():
    """Fill missing SMTP settings from data/smtp.env. Environment variables win."""
    if _ready():
        return
    base = os.environ.get("HOOK_CURSOR_DATA")
    if not base:
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    path = os.path.join(base, "smtp.env")
    if not os.path.isfile(path):
        return
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text or text.startswith("#") or "=" not in text:
                continue
            name, value = text.split("=", 1)
            name = name.strip()
            if name.startswith("HOOK_CURSOR_SMTP_") and not os.environ.get(name, "").strip():
                os.environ[name] = value.strip()


def _ready():
    names = (
        "HOOK_CURSOR_SMTP_HOST",
        "HOOK_CURSOR_SMTP_USER",
        "HOOK_CURSOR_SMTP_PASSWORD",
    )
    return all(os.environ.get(name, "").strip() for name in names)


def configured():
    if _dev():
        return True
    _load_local()
    return _ready()


def send_text(address, subject, body):
    if _dev():
        sys.stderr.write("开发模式邮件 %s %s\n%s" % (address, subject, body))
        return True
    _load_local()
    if not _ready():
        return False
    host = os.environ["HOOK_CURSOR_SMTP_HOST"].strip()
    user = os.environ["HOOK_CURSOR_SMTP_USER"].strip()
    password = os.environ["HOOK_CURSOR_SMTP_PASSWORD"].strip()
    sender = os.environ.get("HOOK_CURSOR_SMTP_FROM", "").strip() or user
    try:
        port = int(os.environ.get("HOOK_CURSOR_SMTP_PORT", "465").strip() or "465")
    except ValueError:
        return False
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = address
    message.set_content(body)
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20) as smtp:
                smtp.login(user, password)
                smtp.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=20) as smtp:
                smtp.ehlo()
                smtp.starttls()
                smtp.ehlo()
                smtp.login(user, password)
                smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException, ValueError):
        return False


def send_login_code(address, code):
    body = "你的注册验证码是 %s，5 分钟内有效。如果不是你本人操作，忽略这封邮件即可。\n" % code
    return send_text(address, "注册验证码", body)


def send_reset_code(address, code):
    body = "你的密码重置验证码是 %s，5 分钟内有效。请回到网页自己设置新密码。如果不是你本人操作，忽略这封邮件即可。\n" % code
    return send_text(address, "重置密码验证码", body)
