# -*- coding: utf-8 -*-
"""Send a login code through Tencent Cloud SMS."""
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request


_HOST = "sms.tencentcloudapi.com"
_SERVICE = "sms"
_ACTION = "SendSms"
_VERSION = "2021-01-11"
_REGION = "ap-guangzhou"


def _ready():
    names = (
        "TENCENT_SMS_SECRET_ID",
        "TENCENT_SMS_SECRET_KEY",
        "TENCENT_SMS_SDK_APP_ID",
        "TENCENT_SMS_SIGN_NAME",
        "TENCENT_SMS_TEMPLATE_ID",
    )
    return all(os.environ.get(name, "").strip() for name in names)


def configured():
    if os.environ.get("HOOK_CURSOR_SMS_DEV") == "1":
        return True
    return _ready()


def _authorization(secret_id, secret_key, payload, timestamp):
    date = time.strftime("%Y-%m-%d", time.gmtime(timestamp))
    canonical_headers = "content-type:application/json; charset=utf-8\nhost:%s\n" % _HOST
    signed_headers = "content-type;host"
    canonical_request = "\n".join(
        (
            "POST",
            "/",
            "",
            canonical_headers,
            signed_headers,
            hashlib.sha256(payload).hexdigest(),
        )
    )
    scope = "%s/%s/tc3_request" % (date, _SERVICE)
    string_to_sign = "\n".join(
        (
            "TC3-HMAC-SHA256",
            str(timestamp),
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        )
    )

    def sign(key, message):
        return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()

    secret_date = sign(("TC3" + secret_key).encode("utf-8"), date)
    secret_service = sign(secret_date, _SERVICE)
    secret_signing = sign(secret_service, "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return "TC3-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s" % (
        secret_id,
        scope,
        signed_headers,
        signature,
    )


def _tencent_send(phone, code):
    body = {
        "PhoneNumberSet": ["+86" + phone],
        "SmsSdkAppId": os.environ["TENCENT_SMS_SDK_APP_ID"].strip(),
        "SignName": os.environ["TENCENT_SMS_SIGN_NAME"].strip(),
        "TemplateId": os.environ["TENCENT_SMS_TEMPLATE_ID"].strip(),
        "TemplateParamSet": [code],
    }
    payload = json.dumps(body, separators=(",", ":")).encode("utf-8")
    timestamp = int(time.time())
    secret_id = os.environ["TENCENT_SMS_SECRET_ID"].strip()
    secret_key = os.environ["TENCENT_SMS_SECRET_KEY"].strip()
    request = urllib.request.Request(
        "https://%s" % _HOST,
        data=payload,
        method="POST",
        headers={
            "Authorization": _authorization(secret_id, secret_key, payload, timestamp),
            "Content-Type": "application/json; charset=utf-8",
            "Host": _HOST,
            "X-TC-Action": _ACTION,
            "X-TC-Timestamp": str(timestamp),
            "X-TC-Version": _VERSION,
            "X-TC-Region": _REGION,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            parsed = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError):
        return False
    result = parsed.get("Response") or {}
    if result.get("Error"):
        return False
    statuses = result.get("SendStatusSet") or []
    return bool(statuses) and statuses[0].get("Code") == "Ok"


def send_login_code(phone, code):
    if os.environ.get("HOOK_CURSOR_SMS_DEV") == "1":
        sys.stderr.write("开发模式短信 %s %s\n" % (phone, code))
        return True
    if not _ready():
        return False
    return _tencent_send(phone, code)
