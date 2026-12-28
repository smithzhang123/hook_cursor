# -*- coding: utf-8 -*-
import asyncio
import concurrent.futures
import html
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, quote, urlparse

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from server import cursor_bridge, db, local_jobs, mail


@asynccontextmanager
async def lifespan(_app):
    loop = asyncio.get_running_loop()
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=16, thread_name_prefix="hook-cursor")
    loop.set_default_executor(pool)
    try:
        yield
    finally:
        pool.shutdown(wait=False, cancel_futures=False)


app = FastAPI(title="AI大模型助手", lifespan=lifespan)
db.init()


def page(title, body, status_code=200, user=None, gate=False, wide=False):
    if gate:
        nav = ""
    elif user is None:
        nav = "<a href='/login'>登录</a><a href='/register'>注册</a>"
    else:
        label = db.user_label(user) or "用户"
        cancel = "" if _is_admin(user) else "<a href='/account/cancel'>注销用户</a>"
        nav = (
            "<span class='who'><span class='avatar'>%s</span>%s</span>"
            "<details class='menu'><summary>菜单</summary>"
            "<div class='menu-panel'><a href='/password'>修改密码</a>%s<a href='/logout'>退出</a></div></details>"
        ) % (html.escape(label[:1]), html.escape(label), cancel)
    bar = (
        "<header class='topbar'><a class='brand' href='/'>AI大模型助手</a>"
        "<nav class='topnav'>%s</nav></header>"
    ) % nav
    if user is not None and _is_admin(user):
        links = (("统计", "/admin", "统计"), ("密钥", "/admin/keys", "API key"))
    elif user is not None:
        links = (
            ("主页", "/account", "账户"),
            ("最近记录", "/records", "最近记录"),
            ("购买套餐", "/plans", "购买套餐"),
        )
    else:
        links = (("登录", "/login", "登录"), ("注册", "/register", "注册"), ("找回密码", "/forgot", "找回密码"))
    if gate:
        side = ""
    else:
        side = "<aside class='side'>%s</aside>" % "".join(
        "<a class='active' href='%s'>%s</a>" % (href, text) if title == marker else "<a href='%s'>%s</a>" % (href, text)
        for text, href, marker in links
    )
    document = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
body { margin: 0; font: 15px/1.5 "Segoe UI", sans-serif; background: #f4f6f8; color: #1c1f24; }
.topbar { display: flex; align-items: center; justify-content: space-between; height: 52px; padding: 0 20px; background: #0c3d6e; color: #fff; }
.brand { color: #fff; font-weight: 650; font-size: 18px; text-decoration: none; }
.topnav { display: flex; align-items: center; gap: 18px; }
.topbar a { color: #fff; text-decoration: none; }
.who { display: inline-flex; align-items: center; gap: 8px; }
.avatar { width: 28px; height: 28px; border-radius: 50%; background: #5aa2e0; display: inline-flex; align-items: center; justify-content: center; font-size: 13px; }
.menu { position: relative; }
.menu summary { list-style: none; cursor: pointer; border: 1px solid rgba(255,255,255,.55); border-radius: 4px; padding: 4px 10px; }
.menu summary::-webkit-details-marker { display: none; }
.menu-panel { position: absolute; right: 0; top: 36px; min-width: 148px; background: #fff; border: 1px solid #e1e4ea; border-radius: 8px; padding: 6px; box-shadow: 0 8px 24px rgba(0,0,0,.12); z-index: 5; }
.topbar .menu-panel a { display: block; padding: 8px 10px; border-radius: 6px; color: #1c1f24; text-decoration: none; }
.topbar .menu-panel a:hover { background: #e7f1fb; color: #0b57d0; }
.shell { display: flex; align-items: stretch; min-height: calc(100vh - 52px); }
.side { width: 216px; flex: none; background: #fff; border-right: 1px solid #e6e9ef; padding: 12px 0; }
.side a { display: block; margin: 2px 12px; padding: 8px 12px; border-radius: 6px; color: #1c1f24; text-decoration: none; }
.side a.active, .side a:hover { background: #e7f1fb; color: #0b57d0; }
main { flex: 1; min-width: 0; margin: 0; padding: 28px 32px 48px; }
h1 { font-size: 22px; margin: 0 0 8px; }
a { color: #0b57d0; }
form, .card { background: #fff; border: 1px solid #e1e4ea; border-radius: 8px; padding: 16px; margin: 12px 0; }
form { max-width: 560px; }
label { display: block; margin: 10px 0 4px; }
input, select { width: 100%; box-sizing: border-box; padding: 8px; border: 1px solid #c9ced6; border-radius: 6px; background: #fff; }
input[type=radio], input[type=checkbox] { width: auto; padding: 0; }
.agree { display: flex; align-items: flex-start; gap: 8px; margin-top: 12px; font-size: 14px; line-height: 1.4; }
.agree input { margin: 3px 0 0; }
.doc h2 { font-size: 16px; margin: 18px 0 6px; }
.doc ul { margin: 6px 0 0; padding-left: 1.2em; }
.doc li { margin: 4px 0; }
form.checkout { max-width: none; display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 16px; align-items: start; }
.choice { display: flex; align-items: center; gap: 8px; margin: 8px 0; }
.choice span { display: block; }
.choice.plan { position: relative; align-items: flex-start; margin: 8px 0; padding: 12px 96px 12px 10px; border: 1px solid #e1e4ea; border-radius: 8px; }
.plan-badge { position: absolute; top: 8px; right: 10px; font-size: 12px; line-height: 1.3; color: #0b57d0; }
.plan-badge.empty { color: #9a3412; }
td form.inline { display: flex; gap: 8px; align-items: center; }
td form.inline input { width: 120px; }
.paybox { max-width: 440px; }
.qr { width: 232px; height: 232px; margin: 12px 0; padding: 12px; background: #fff; border: 1px solid #e1e4ea; border-radius: 8px; box-sizing: border-box; }
.qr svg { width: 100%; height: 100%; display: block; }
.break { word-break: break-all; }
@media (max-width: 800px) { form.checkout { grid-template-columns: 1fr; } }
button { margin-top: 12px; background: #0b57d0; color: #fff; border: 0; border-radius: 6px; padding: 8px 14px; cursor: pointer; }
button:disabled { opacity: .72; cursor: wait; }
form.login button { display: block; margin: 16px auto 0; }
.flash { margin: 12px 0; padding: 10px 12px; border-radius: 8px; border: 1px solid transparent; }
.flash.ok { background: #e8f7ee; border-color: #b7e0c4; color: #0f5132; }
.flash.err { background: #fdecee; border-color: #f1c0c5; color: #842029; }
.flash.info { background: #e7f1fb; border-color: #bfd6f6; color: #084298; }
.row, .stats { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.stats .card { flex: 1; min-width: 140px; margin: 12px 0; }
.stats b { font-size: 22px; }
h2 { font-size: 16px; margin: 28px 0 8px; }
.muted { color: #5c6570; }
table { width: 100%; border-collapse: separate; border-spacing: 0; background: #fff; border: 1px solid #e1e6ee; border-radius: 8px; overflow: hidden; }
td { padding: 11px 14px; border-bottom: 1px solid #eef1f5; text-align: left; vertical-align: middle; }
tr:first-child td { background: #f3f6fa; color: #5c6b7a; font-size: 13px; font-weight: 650; }
tr:last-child td { border-bottom: 0; }
tr:not(:first-child):hover td { background: #f7fbff; }
td form { margin: 0; padding: 0; border: 0; background: transparent; max-width: none; }
td button { margin: 0; padding: 4px 10px; }
.pager { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin: 12px 0 0; }
.pager a, .pager .current, .pager .off { display: inline-flex; align-items: center; justify-content: center; min-width: 32px; height: 32px; padding: 0 10px; border: 1px solid #d5dbe3; border-radius: 6px; background: #fff; color: #1c1f24; text-decoration: none; box-sizing: border-box; }
.pager .current { background: #0c3d6e; border-color: #0c3d6e; color: #fff; }
.pager .off { color: #9aa3ad; background: #f4f6f8; }
.pager .meta { color: #5c6570; }
@media (max-width: 720px) {
  .shell { flex-direction: column; }
  .side { width: auto; display: flex; gap: 4px; border-right: 0; border-bottom: 1px solid #e6e9ef; overflow-x: auto; }
  .side a { white-space: nowrap; }
  main { padding: 20px 16px 40px; }
}
body.gate .topnav { display: none; }
body.gate .shell { min-height: calc(100vh - 52px); align-items: safe center; justify-content: safe center; }
body.gate main { flex: 0 1 420px; width: min(420px, calc(100% - 32px)); padding: 24px 0 48px; }
body.gate h1, body.gate .muted, body.gate main > p { text-align: center; }
body.gate form { max-width: none; }
body.gate.wide main { flex-basis: 680px; width: min(680px, calc(100% - 32px)); }
body.gate.wide .doc, body.gate.wide .doc p, body.gate.wide .doc li { text-align: left; }
body.gate .flash { text-align: left; }
</style>
<script>
document.addEventListener("click", function (event) {
  var btn = event.target.closest("button");
  if (!btn || !btn.form || btn.disabled) return;
  if (btn.type && btn.type !== "submit") return;
  btn.form.setAttribute("data-clicked", btn.getAttribute("data-busy") || "处理中…");
});
document.addEventListener("submit", function (event) {
  var form = event.target;
  if (!form || form.tagName !== "FORM" || form.getAttribute("data-busy") === "1") {
    event.preventDefault();
    return;
  }
  form.setAttribute("data-busy", "1");
  var label = form.getAttribute("data-clicked") || "处理中…";
  var buttons = form.querySelectorAll("button");
  for (var i = 0; i < buttons.length; i++) {
    buttons[i].disabled = true;
  }
  var active = document.activeElement;
  if (active && active.tagName === "BUTTON" && active.form === form) {
    if (!active.getAttribute("data-label")) active.setAttribute("data-label", active.textContent);
    active.textContent = label;
  } else if (buttons.length) {
    var first = buttons[0];
    if (!first.getAttribute("data-label")) first.setAttribute("data-label", first.textContent);
    first.textContent = label;
  }
});
</script>
</head>
<body class="__CLASS__">__BAR__<div class="shell">__SIDE__<main>__BODY__</main></div></body>
</html>""".replace("__TITLE__", html.escape(title)).replace("__CLASS__", "gate wide" if gate and wide else "gate" if gate else "").replace("__BAR__", bar).replace("__SIDE__", side).replace("__BODY__", body)
    return HTMLResponse(document, status_code=status_code)


def flash(note, kind="", status_code=200):
    text = str(note or "").strip()
    if not text:
        return ""
    if not kind:
        if int(status_code or 200) >= 400:
            kind = "err"
        else:
            bad = ("没有", "失败", "不对", "失效", "不可", "不能", "错误", "请先", "请确认", "请从", "请输入", "请重新", "稍后再试", "找不到", "缺少")
            good = ("已授权", "已发送", "已发到", "已保存", "已更新", "已修改", "已到账", "支付完成", "成功", "密码已")
            if any(item in text for item in bad):
                kind = "err"
            elif any(item in text for item in good):
                kind = "ok"
            else:
                kind = "info"
    return "<div class='flash %s' role='status'>%s</div>" % (html.escape(kind), html.escape(text))


def current_user(request):
    return db.user_by_token(request.cookies.get("hc_session", ""))


def bearer(request):
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return db.user_by_token(header[7:].strip())
    return None


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    user = current_user(request)
    if user is not None:
        return RedirectResponse("/admin" if _is_admin(user) else "/account")
    return page(
        "AI大模型助手",
        "<h1>AI大模型助手</h1><p class='muted'>注册后用用户名和密码登录。托盘只负责把当前这句话交给这里。</p>"
        "<p><a href='/register'>注册</a> · <a href='/login'>登录</a></p>",
    )


def client_ip(request):
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    if request.client is None:
        return ""
    return request.client.host or ""


def safe_next(value):
    text = str(value or "/account")
    if not text.startswith("/") or text.startswith("//"):
        return "/account"
    return text


def device_code_from_next(next_path):
    parsed = urlparse(str(next_path or ""))
    if parsed.path not in ("/device", "/account"):
        return ""
    return (parse_qs(parsed.query).get("code") or [""])[0].strip()


def login_page(next_path, username="", note="", status_code=200, agreed=False):
    note_html = flash(note, status_code=status_code)
    code = device_code_from_next(next_path)
    if code:
        title = "登录并授权这台电脑"
        hint = "<p>登录后会授权这台电脑。托盘才能把 Cursor 里的问题交给云端。</p>"
        button = "登录并授权这台电脑"
    else:
        title = "登录"
        hint = ""
        button = "登录"
    body = (
        "<h1>%s</h1>%s%s"
        "<form class='login' method='post' action='/login'>"
        "<input type='hidden' name='next' value='%s'>"
        "<label>用户名</label><input name='username' maxlength='32' autocomplete='username' required value='%s'>"
        "<label>密码</label><input name='password' type='password' autocomplete='current-password' required>"
        "<label class='agree'><input type='checkbox' name='agree' value='1'%s required> 同意<a href='/privacy' target='_blank' rel='noopener'>隐私条款</a>和<a href='/terms' target='_blank' rel='noopener'>用户协议</a></label>"
        "<button type='submit' data-busy='登录中…'>%s</button></form>"
        "<p><a href='/register'>注册</a> · <a href='/forgot'>忘记密码</a></p>"
    ) % (title, note_html, hint, html.escape(next_path), html.escape(username), " checked" if agreed else "", button)
    return page("登录", body, status_code=status_code, gate=True)


def authorize_page(user, code, note="", status_code=200):
    return page(
        "授权这台电脑",
        "<h1>授权这台电脑</h1>%s"
        "<p>当前账号：%s</p>"
        "<p>授权后，这台电脑的托盘才能把 Cursor 里的问题交给云端。</p>"
        "<form class='login' method='post' action='/device'>"
        "<input type='hidden' name='code' value='%s'>"
        "<button type='submit' data-busy='授权中…'>授权这台电脑</button></form>"
        % (flash(note, status_code=status_code), html.escape(db.user_label(user)), html.escape(code)),
        user=user,
        gate=True,
        status_code=status_code,
    )


def _legal(title, body):
    return page(title, "<h1>%s</h1><div class='doc'>%s</div><p><a href='/login'>返回登录</a></p>" % (title, body), gate=True, wide=True)


@app.get("/privacy", response_class=HTMLResponse)
def privacy_page():
    return _legal(
        "隐私条款",
        "<p class='muted'>生效日期：2026-12-18</p>"
        "<p>本条款说明 AI大模型助手如何处理账号和对话信息。</p>"
        "<h2>保存的信息</h2><ul>"
        "<li>用户名、邮箱，以及密码的哈希。密码不以明文保存。</li>"
        "<li>登录会话。网页使用 Cookie「hc_session」。托盘在本机另行保存自己的登录状态，网页退出不会清掉托盘。</li>"
        "<li>注册和找回密码时的验证码记录，以及当时的 IP，用于限制频繁发送。</li>"
        "<li>选择的模型、额度、套餐、充值和赠送记录。</li>"
        "<li>提交的问题和云端返回的答案，用于完成这次对话并计算额度。</li>"
        "</ul>"
        "<h2>用来做什么</h2><ul>"
        "<li>登录、注册、找回密码，以及区分账号。账号以内部编号识别。</li>"
        "<li>把当前问题发给所选的云端模型，并按 Cursor 公布的 Composer 2.5 token 价格扣额度。套餐售价里的盈利按档不同。</li>"
        "<li>处理套餐、额度和注销。注销只做标记，流水和订单仍留在原账号上。</li>"
        "</ul>"
        "<h2>另外说明</h2><ul>"
        "<li>注销后，原来的用户名和邮箱可以重新注册。新注册是另一个账号，不继承原额度、订单和对话记录。</li>"
        "<li>当前页面上的确认支付只在本站记账，不会向微信或支付宝发起真实扣款。</li>"
        "<li>可以在网页退出登录，或在账户菜单里注销。管理员账号不能注销。</li>"
        "</ul>",
    )


@app.get("/terms", response_class=HTMLResponse)
def terms_page():
    return _legal(
        "用户协议",
        "<p class='muted'>生效日期：2026-12-18</p>"
        "<p>登录并使用 AI大模型助手，表示同意遵守下面的约定。</p>"
        "<h2>账号</h2><ul>"
        "<li>使用本人的用户名、邮箱和密码，不要把账号交给别人。</li>"
        "<li>未注销的账号之间，用户名和邮箱不能重复。</li>"
        "<li>注销后可以重新注册。新账号不继承原额度、订单和对话记录。</li>"
        "</ul>"
        "<h2>使用</h2><ul>"
        "<li>一次提问会交给云端模型一次。很长的任务也可能只返回一次结果。</li>"
        "<li>请合法使用，不要用本服务生成或传播违法内容。</li>"
        "</ul>"
        "<h2>额度与套餐</h2><ul>"
        "<li>扣费按 Cursor 公布的 Composer 2.5 价格：普通档输入 $0.50、缓存读取 $0.20、输出 $2.50 / 百万 token；Fast 为 $3、$0.50、$15。汇率按 1 美元 = ¥6.71。按个数加购按当前套餐的单价计算，不延长到期时间。月套餐、季套餐、年套餐再加 5%，尝鲜版和体验版不加。套餐为：尝鲜 ¥5 / 230 额度，体验 ¥30 / 1400 额度，月套餐 ¥149 / 7500 额度，季套餐 ¥429 / 22400 额度，年套餐 ¥1589 / 89500 额度。其它模型的云端标价可能更高，本站仍按 Composer 2.5 计价。云端没返回 token 数时，汉字按 1 字 1 token、其它文字按 4 字 1 token 估算。</li>"
        "<li>套餐同时受额度和有效期限制，先用完额度或先到期都会停止使用。</li>"
        "<li>在有效套餐上按个数补充的额度，到期后随该套餐一起结束，不延长有效期。</li>"
        "<li>注册赠送的额度没有单独的到期日。</li>"
        "<li>当前确认支付只在本站记账，不会向微信或支付宝真实扣款。</li>"
        "</ul>"
        "<h2>退出与注销</h2><ul>"
        "<li>退出只结束这次网页登录。</li>"
        "<li>注销会停用这个账号并保留记录。管理员账号不能注销。</li>"
        "</ul>",
    )


def register_page(username="", email="", note="", status_code=200):
    note_html = flash(note, status_code=status_code)
    body = (
        "<h1>注册</h1><p class='muted'>验证码只在注册时使用。完成后用用户名和密码登录，并送上 50 额度。</p>%s"
        "<form method='post' action='/register'>"
        "<label>用户名</label><input name='username' maxlength='32' required value='%s'>"
        "<label>邮箱</label><input name='email' type='email' maxlength='120' required value='%s'>"
        "<button type='submit' formaction='/register/code' formnovalidate data-busy='发送中…'>获取验证码</button>"
        "<label>验证码</label><input name='code' inputmode='numeric' maxlength='6' autocomplete='one-time-code' required>"
        "<label>密码</label><input name='password' type='password' autocomplete='new-password' required>"
        "<label>确认密码</label><input name='password2' type='password' autocomplete='new-password' required>"
        "<button type='submit' data-busy='注册中…'>注册</button></form>"
        "<p><a href='/login'>已有账号，去登录</a></p>"
    ) % (note_html, html.escape(username), html.escape(email))
    return page("注册", body, status_code=status_code, gate=True)


def forgot_page(account="", note="", status_code=200):
    note_html = flash(note, status_code=status_code)
    body = (
        "<h1>找回密码</h1><p class='muted'>验证码发到注册邮箱。收到后在这里自己设置新密码。</p>%s"
        "<form method='post' action='/forgot'>"
        "<label>用户名或邮箱</label><input name='account' maxlength='120' required value='%s'>"
        "<button type='submit' formaction='/forgot/code' formnovalidate data-busy='发送中…'>获取验证码</button>"
        "<label>验证码</label><input name='code' inputmode='numeric' maxlength='6' autocomplete='one-time-code' required>"
        "<label>新密码</label><input name='password' type='password' autocomplete='new-password' required>"
        "<label>确认新密码</label><input name='password2' type='password' autocomplete='new-password' required>"
        "<button type='submit' data-busy='保存中…'>设置新密码</button></form>"
        "<p><a href='/login'>返回登录</a></p>"
    ) % (note_html, html.escape(account))
    return page("找回密码", body, status_code=status_code, gate=True)


@app.get("/register", response_class=HTMLResponse)
def register_form():
    return register_page()


@app.post("/register/code", response_class=HTMLResponse)
async def register_code(request: Request):
    form = await request.form()
    username = db.normalize_username(form.get("username"))
    email = db.normalize_email(form.get("email"))
    shown_user = username or str(form.get("username") or "")
    shown_email = email or str(form.get("email") or "")
    if not username:
        return register_page(shown_user, shown_email, "用户名用 2 到 32 位中文、字母、数字或下划线。", 400)
    if username == "admin":
        return register_page(shown_user, shown_email, "这个用户名不可用。", 400)
    if not email:
        return register_page(username, shown_email, "请输入邮箱。", 400)
    if db.user_by_username(username) is not None:
        return register_page(username, email, "这个用户名已经有人用了。", 400)
    if db.user_by_email(email) is not None:
        return register_page(username, email, "这个邮箱已经注册过了。", 400)
    if not mail.configured():
        return register_page(username, email, "还没有配置发信邮箱。", 503)
    issued = db.issue_mail(email, client_ip(request))
    if issued["error"]:
        return register_page(username, email, issued["error"], 429)
    if not mail.send_login_code(email, issued["code"]):
        db.drop_mail(issued["id"])
        return register_page(username, email, "邮件没有发出，请稍后再试。", 502)
    return register_page(username, email, "验证码已发送到邮箱，5 分钟内有效。")


@app.post("/register", response_class=HTMLResponse)
async def register(request: Request):
    form = await request.form()
    username = db.normalize_username(form.get("username"))
    email = db.normalize_email(form.get("email"))
    password = str(form.get("password") or "")
    password2 = str(form.get("password2") or "")
    shown_user = username or str(form.get("username") or "")
    shown_email = email or str(form.get("email") or "")
    if not username:
        return register_page(shown_user, shown_email, "用户名用 2 到 32 位中文、字母、数字或下划线。", 400)
    if username == "admin":
        return register_page(shown_user, shown_email, "这个用户名不可用。", 400)
    if not email:
        return register_page(username, shown_email, "请输入邮箱。", 400)
    if password != password2:
        return register_page(username, email, "两次密码不一致。", 400)
    if not db.password_ok(password):
        return register_page(username, email, "密码至少 8 位。", 400)
    if db.user_by_username(username) is not None:
        return register_page(username, email, "这个用户名已经有人用了。", 400)
    if db.user_by_email(email) is not None:
        return register_page(username, email, "这个邮箱已经注册过了。", 400)
    if not db.consume_mail(email, form.get("code")):
        return register_page(username, email, "验证码不对或已过期。", 400)
    user_id, error = db.register_user(username, email, password)
    if user_id is None:
        return register_page(username, email, error or "注册没有完成，请重新获取验证码。", 400)
    token = db.open_session(user_id)
    response = RedirectResponse("/account", status_code=303)
    response.set_cookie("hc_session", token, httponly=True, samesite="lax")
    return response


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str = "/account"):
    nxt = safe_next(next)
    code = device_code_from_next(nxt)
    user = current_user(request)
    if user is not None and code and not _is_admin(user):
        return RedirectResponse("/account?code=%s" % quote(code), status_code=303)
    return login_page(nxt)


@app.post("/login", response_class=HTMLResponse)
async def login(request: Request):
    form = await request.form()
    nxt = safe_next(form.get("next"))
    username = db.normalize_username(form.get("username"))
    shown = username or str(form.get("username") or "")
    agreed = str(form.get("agree") or "") == "1"
    if not agreed:
        return login_page(nxt, shown, "请先同意隐私条款和用户协议。", 400)
    user_id = db.authenticate(username, str(form.get("password") or ""))
    if user_id is None:
        return login_page(nxt, shown, "用户名或密码不对。", 400, True)
    if username == "admin":
        nxt = "/admin"
    token = db.open_session(user_id)
    code = device_code_from_next(nxt)
    if code and username != "admin":
        nxt = "/account?code=%s" % quote(code)
    response = RedirectResponse(nxt, status_code=303)
    response.set_cookie("hc_session", token, httponly=True, samesite="lax")
    return response


@app.get("/forgot", response_class=HTMLResponse)
def forgot_form():
    return forgot_page()


def _forgot_user(account):
    user = db.user_by_account(account)
    if user is None or not (user["username"] or ""):
        return None, "没有找到这个用户名或邮箱。"
    if str(user["username"] or "") == "admin":
        return None, "这个账号不能在这里找回密码。"
    return user, ""


@app.post("/forgot/code", response_class=HTMLResponse)
async def forgot_code(request: Request):
    form = await request.form()
    account = str(form.get("account") or "").strip()
    user, error = _forgot_user(account)
    if user is None:
        return forgot_page(account, error, 400)
    if not mail.configured():
        return forgot_page(account, "还没有配置发信邮箱。", 503)
    issued = db.issue_mail(user["email"], client_ip(request))
    if issued["error"]:
        return forgot_page(account, issued["error"], 429)
    if not mail.send_reset_code(user["email"], issued["code"]):
        db.drop_mail(issued["id"])
        return forgot_page(account, "邮件没有发出，请稍后再试。", 502)
    return forgot_page(account, "验证码已发送到注册邮箱，5 分钟内有效。")


@app.post("/forgot", response_class=HTMLResponse)
async def forgot(request: Request):
    form = await request.form()
    account = str(form.get("account") or "").strip()
    password = str(form.get("password") or "")
    user, error = _forgot_user(account)
    if user is None:
        return forgot_page(account, error, 400)
    if password != str(form.get("password2") or ""):
        return forgot_page(account, "两次密码不一致。", 400)
    if not db.password_ok(password):
        return forgot_page(account, "密码至少 8 位。", 400)
    if not db.consume_mail(user["email"], form.get("code")):
        return forgot_page(account, "验证码不对或已过期。", 400)
    if not db.set_password(user["id"], password):
        return forgot_page(account, "密码没有修改，请稍后再试。", 500)
    return forgot_page(account, "密码已更新，请用新密码登录。")


@app.get("/account", response_class=HTMLResponse)
def account(request: Request, note: str = "", code: str = ""):
    user = current_user(request)
    code = str(code or "").strip()
    if user is None:
        target = "/account?code=%s" % quote(code) if code else "/account"
        return RedirectResponse("/login?next=%s" % quote(target, safe=""))
    if _is_admin(user):
        return RedirectResponse("/admin")
    current_model = (user["model"] or os.environ.get("CURSOR_MODEL") or "composer-2.5").strip()
    current_label = cursor_bridge.model_label(current_model)
    email = str(user["email"] or "")
    note_html = flash(note)
    if code:
        authorize = (
            "<form method='post' action='/device'>"
            "<input type='hidden' name='code' value='%s'>"
            "<p>点下面的按钮，允许这台电脑的托盘把 Cursor 里的问题交给云端。</p>"
            "<button type='submit' data-busy='授权中…'>授权这台电脑</button></form>"
        ) % html.escape(code)
    else:
        authorize = (
            "<form method='post' action='/device/latest'>"
            "<p>点下面的按钮，允许这台电脑的托盘把 Cursor 里的问题交给云端。</p>"
            "<button type='submit' data-busy='授权中…'>授权这台电脑</button></form>"
        )
    body = (
        "<h1>%s</h1><p class='muted'>%s</p>%s"
        "<div class='stats'><div class='card'><div class='muted'>余额</div><b>%d</b> 额度</div>"
        "<div class='card'><div class='muted'>当前模型</div><b>%s</b></div></div>"
        "%s"
        "<h2>模型</h2>"
        "<form method='post' action='/model'><label>选用模型</label>"
        "%s<button type='submit' data-busy='保存中…'>保存并开始新对话</button></form>"
        "<h2>套餐</h2><p><a href='/plans'>购买套餐</a></p>"
    ) % (
        html.escape(db.user_label(user)),
        html.escape(email) or "已登录",
        note_html,
        user["balance"],
        html.escape(current_label),
        authorize,
        model_select(current_model),
    )
    grants = db.open_grants(user["id"])
    if grants:
        grant_rows = "".join(
            "<tr><td>%s</td><td>%d</td><td>%s</td></tr>"
            % (html.escape(item["name"]), int(item["credits_left"]), html.escape(item["expires_at"]))
            for item in grants
        )
        extra = ""
        if any(int(item["credits_left"]) < 1 for item in grants):
            extra = (
                "<p><a href='/plans'>升级套餐</a> · <a href='/plans#topup'>按个数购买</a></p>"
                "<p class='muted'>按个数购买加在当前这档上，不延长到期时间。月套餐、季套餐、年套餐按单价再加 5%，尝鲜版和体验版不加。</p>"
            )
        body += (
            "<h2>有效额度</h2><table><tr><td>套餐</td><td>剩余</td><td>到期</td></tr>"
            + grant_rows
            + "</table><p class='muted'>购买的额度先用完或先到期都会停。注册赠送没有写在这张表里，不设期限。</p>"
            + extra
        )
    return page("账户", body, user=user)


def records_body(user, page_value):
    items, total, page_no, pages = db.ledger_page(user["id"], page_value)
    rows = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s</td></tr>"
        % (html.escape(item["created_at"]), html.escape(item["note"]), item["credits"])
        for item in items
    )
    return (
        "<h1>最近记录</h1>"
        "<table><tr><td>时间</td><td>说明</td><td>额度</td></tr>"
        + (rows or "<tr><td colspan='3'>还没有记录</td></tr>")
        + "</table>"
        + pager("/records", page_no, pages, total)
    )


@app.get("/records", response_class=HTMLResponse)
def records(request: Request):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/records")
    if _is_admin(user):
        return RedirectResponse("/admin")
    return page("最近记录", records_body(user, request.query_params.get("page", "1")), user=user)


def password_form(note="", status_code=200):
    note_html = flash(note, status_code=status_code)
    return (
        "<h1>修改密码</h1>%s"
        "<form method='post' action='/password'>"
        "<label>当前密码</label><input name='old_password' type='password' autocomplete='current-password' required>"
        "<label>新密码</label><input name='password' type='password' autocomplete='new-password' required>"
        "<label>确认新密码</label><input name='password2' type='password' autocomplete='new-password' required>"
        "<button type='submit' data-busy='保存中…'>保存新密码</button></form>"
    ) % note_html


@app.get("/password", response_class=HTMLResponse)
def password_page(request: Request, note: str = ""):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/password")
    return page("修改密码", password_form(note), user=user)


@app.post("/password", response_class=HTMLResponse)
async def update_password(request: Request):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/password")
    form = await request.form()
    password = str(form.get("password") or "")
    if password != str(form.get("password2") or ""):
        return page("修改密码", password_form("两次密码不一致。", 400), user=user, status_code=400)
    error = db.change_password(user["id"], str(form.get("old_password") or ""), password)
    if error:
        return page("修改密码", password_form(error, 400), user=user, status_code=400)
    return page("修改密码", password_form("密码已修改。"), user=user)


@app.get("/account/cancel", response_class=HTMLResponse)
def cancel_page(request: Request):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/account/cancel")
    if _is_admin(user):
        return RedirectResponse("/admin")
    body = (
        "<h1>注销用户</h1>"
        "<p>注销后这个账号不能再登录。额度、订单和最近记录都会保留，并标成已注销。</p>"
        "<p>用户名和邮箱可以再次注册，新注册是另一个账号，不会接回原来的记录。</p>"
        "<form method='post' action='/account/cancel' onsubmit=\"return confirm('确定注销这个账号？记录会保留，用户名和邮箱可以重新注册。')\">"
        "<button type='submit'>确认注销</button></form>"
        "<p><a href='/account'>返回主页</a></p>"
    )
    return page("注销用户", body, user=user)


@app.post("/account/cancel", response_class=HTMLResponse)
def cancel_account(request: Request):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/account/cancel")
    if _is_admin(user):
        return RedirectResponse("/admin")
    error = db.cancel_account(user["id"])
    if error:
        return page("注销用户", "<h1>注销用户</h1><p>%s</p><p><a href='/account'>返回主页</a></p>" % html.escape(error), user=user, status_code=400)
    db.drop_session(request.cookies.get("hc_session") or "")
    response = RedirectResponse("/login?next=/account", status_code=303)
    response.delete_cookie("hc_session")
    return response


def model_select(current):
    choices, error = cursor_bridge.available_models()
    options = list(choices)
    known = {item["value"] for item in options}
    known_default = {item["model_id"] for item in options if item.get("default")}
    if current and current not in known and current not in known_default:
        options.insert(0, {"value": current, "label": current, "note": "", "model_id": current, "default": True})
    tags = []
    notes = {}
    for item in options:
        selected = item["value"] == current or (item.get("default") and item.get("model_id") == current and current not in known)
        tags.append(
            "<option value='%s'%s>%s</option>"
            % (html.escape(item["value"], quote=True), " selected" if selected else "", html.escape(item["label"]))
        )
        notes[item["value"]] = item.get("note") or ""
    notice = "<p class='muted'>%s</p>" % html.escape(error) if error else ""
    if not tags:
        tags.append("<option value='%s' selected>%s</option>" % (html.escape(current, quote=True), html.escape(current)))
    payload = json.dumps(notes, ensure_ascii=False).replace("<", "\\u003c")
    return (
        notice
        + "<select id='model-pick' name='model'>%s</select>" % "".join(tags)
        + "<p class='muted' id='model-note'></p>"
        + "<script>var modelNotes=%s;var box=document.getElementById('model-pick');"
        "var note=document.getElementById('model-note');function showModel(){note.textContent=modelNotes[box.value]||'';}"
        "box.addEventListener('change',showModel);showModel();</script>" % payload
    )


@app.post("/model")
async def save_model(request: Request):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login")
    form = await request.form()
    chosen = str(form.get("model") or "").strip()
    choices, _error = cursor_bridge.available_models()
    allowed = {item["value"] for item in choices}
    if not chosen or (allowed and chosen not in allowed):
        return RedirectResponse("/account?note=%s" % quote("请从列表里选择模型。"), status_code=303)
    db.set_model(user["id"], chosen)
    return RedirectResponse("/account?note=%s" % quote("模型已保存，之后的提问会开始新对话。"), status_code=303)


def _plan_price(cents):
    cents = int(cents)
    if cents % 100 == 0:
        return "¥%d" % (cents // 100)
    return "¥%.2f" % (cents / 100.0)


def _plan_monthly(item):
    """Price of one credit, so a longer plan shows up as cheaper."""
    credits = int(item["credits"])
    if credits <= 0 or int(item["price_cents"]) <= 0:
        return ""
    return " · 每个额度 ¥%.3f" % (item["price_cents"] / credits / 100.0)


def plans_body(note="", selected="", channel="", user=None, status_code=200):
    note_html = flash(note, status_code=status_code)
    plans = []
    picked = False
    for item in db.packages():
        price = "免费" if item["price_cents"] == 0 else _plan_price(item["price_cents"])
        credits = int(item["credits"])
        available = credits > 0
        checked = ""
        if available and (item["name"] == selected or (not selected and not picked)):
            checked = " checked"
            picked = True
        badge = "%d 额度" % credits if available else "没有额度"
        plans.append(
            "<label class='choice plan'><input type='radio' name='name' value='%s'%s%s>"
            "<span><b>%s</b><span class='muted'> · %s · %s%s</span></span>"
            "<span class='plan-badge%s'>%s</span></label>"
            % (
                html.escape(item["name"]),
                " required" if available else " disabled",
                checked,
                html.escape(item["name"]),
                price,
                html.escape(item["period"]),
                _plan_monthly(item),
                "" if available else " empty",
                badge,
            )
        )
    pays = []
    for key, label in db.PAY_CHANNELS:
        checked = " checked" if key == channel or (not channel and not pays) else ""
        pays.append(
            "<label class='choice'><input type='radio' name='channel' value='%s' required%s>%s</label>"
            % (key, checked, html.escape(label))
        )
    return (
        "<h1>购买套餐</h1>%s"
        "<p class='muted'>每个套餐同时受额度和有效期限制，先用完或先到期都会停，剩下的额度作废。有效期内额度用完后，可以升级到另一档，新档按自己的额度和期限计算；也可以按个数加购，加购不延长当前到期时间。确认后会显示二维码，用手机扫码并在打开的页面上确认。确认后只增加额度，不会从微信、支付宝或云闪付扣款。</p>"
        "<form class='checkout' method='post' action='/plans'>"
        "<div class='card'><h2>升级或购买</h2>%s</div>"
        "<div class='card'><h2>支付方式</h2>%s<button type='submit' data-busy='生成二维码…'>确认支付</button></div>"
        "</form>"
        "%s"
    ) % (
        note_html,
        "".join(plans) or "<p class='muted'>暂时没有套餐。</p>",
        "".join(pays),
        _topup_form(user),
    )


def _grant_unit_price(name):
    chosen = db.package_by_name(name)
    if chosen is None or int(chosen["credits"]) <= 0 or int(chosen["price_cents"]) <= 0:
        return db.CREDIT_PRICE_CENTS / 100.0
    credits = int(chosen["credits"])
    return db.topup_price_cents(name, credits) / credits / 100.0


def _topup_form(user):
    if user is None:
        return ""
    grants = db.open_grants(user["id"])
    if not grants:
        return (
            "<div class='card' id='topup'><h2>按个数购买</h2>"
            "<p class='muted'>没有未到期的套餐。先在上面购买或升级，有效期内用完额度后，可以按个数加购。</p></div>"
        )
    options = []
    for item in grants:
        options.append(
            "<option value='%d'>%s · 剩余 %d · 至 %s · 每个额度 ¥%.3f</option>"
            % (
                int(item["id"]),
                html.escape(item["name"]),
                int(item["credits_left"]),
                html.escape(item["expires_at"]),
                _grant_unit_price(item["name"]),
            )
        )
    pays = []
    for key, label in db.PAY_CHANNELS:
        checked = " checked" if not pays else ""
        pays.append(
            "<label class='choice'><input type='radio' name='channel' value='%s' required%s>%s</label>"
            % (key, checked, html.escape(label))
        )
    return (
        "<form class='card' id='topup' method='post' action='/plans/topup'>"
        "<h2>按个数购买</h2>"
        "<p class='muted'>加到所选的未到期套餐上，到期时间不变。月套餐、季套餐、年套餐按单价再加 5%，尝鲜版和体验版不加。</p>"
        "<label>加到哪一档</label><select name='grant_id'>%s</select>"
        "<label>个数</label><input name='credits' type='number' min='1' max='1000000' value='100' required>"
        "<h2>支付方式</h2>%s<button type='submit' data-busy='生成二维码…'>确认加购</button></form>"
    ) % ("".join(options), "".join(pays))


@app.get("/plans", response_class=HTMLResponse)
def plans_page(request: Request):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/plans")
    if _is_admin(user):
        return RedirectResponse("/admin")
    return page("购买套餐", plans_body(user=user), user=user)


@app.post("/plans", response_class=HTMLResponse)
async def plans_buy(request: Request):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/plans")
    if _is_admin(user):
        return RedirectResponse("/admin")
    form = await request.form()
    name = str(form.get("name") or "")
    channel = str(form.get("channel") or "")
    chosen = next((item for item in db.packages() if item["name"] == name), None)
    if chosen is not None and chosen["price_cents"] == 0:
        balance, error = db.purchase(user["id"], name, channel)
        if error:
            return page("购买套餐", plans_body(error, name, channel, user, 400), user=user, status_code=400)
        until = db.expires_text(db.now_text(), chosen["amount"], chosen["unit"])
        return page(
            "购买套餐",
            plans_body("已到账，当前余额 %d 额度，有效期至 %s。" % (balance, until), name, channel, user),
            user=user,
        )
    order, error = db.begin_order(user["id"], name, channel)
    if error or order is None:
        return page("购买套餐", plans_body(error or "没有生成订单。", name, channel, user, 400), user=user, status_code=400)
    return RedirectResponse("/plans/pay/%s" % quote(order["token"]), status_code=303)


@app.post("/plans/topup", response_class=HTMLResponse)
async def plans_topup(request: Request):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/plans")
    if _is_admin(user):
        return RedirectResponse("/admin")
    form = await request.form()
    order, error = db.begin_topup(
        user["id"],
        form.get("grant_id"),
        form.get("credits"),
        str(form.get("channel") or ""),
    )
    if error or order is None:
        return page("购买套餐", plans_body(error or "没有生成加购。", user=user, status_code=400), user=user, status_code=400)
    return RedirectResponse("/plans/pay/%s" % quote(order["token"]), status_code=303)


def pay_origin(request):
    """Address a phone on the same network can open. Loopback is rewritten to a LAN address."""
    host = (request.url.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost", "::1"):
        return str(request.base_url).rstrip("/")
    import socket

    ip = ""
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("192.0.2.1", 9))
            ip = probe.getsockname()[0]
        finally:
            probe.close()
    except OSError:
        ip = ""
    if not ip or ip.startswith("127."):
        return str(request.base_url).rstrip("/")
    port = request.url.port
    if port:
        return "http://%s:%s" % (ip, port)
    return "http://%s" % ip


def qr_svg(url):
    import segno

    return segno.make(url, error="m").svg_inline(scale=5, border=2)


def _money(cents):
    return "免费" if int(cents) == 0 else "¥%.2f" % (int(cents) / 100)


def _yuan(cents):
    return "¥%.2f" % (int(cents) / 100)


def _package_editor():
    rows = []
    for item in db.packages():
        price = "免费" if item["price_cents"] == 0 else _yuan(item["price_cents"])
        rows.append(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>"
            "<form class='inline' method='post' action='/admin/packages'>"
            "<input type='hidden' name='name' value='%s'>"
            "<input name='credits' type='number' min='0' max='1000000' value='%d' required>"
            "<button type='submit'>保存</button></form></td></tr>"
            % (
                html.escape(item["name"]),
                price,
                html.escape(item["period"]),
                html.escape(item["name"]),
                int(item["credits"]),
            )
        )
    return "".join(rows)


def _key_accounts(credits):
    """Charged price, Composer cost, and profit, in tenths of a cent."""
    credits = int(credits or 0)
    charged = credits * db.CREDIT_PRICE_TENTHS
    cost = credits * db.CREDIT_COST_TENTHS
    return charged, cost, charged - cost


def _yuan_tenth(tenths):
    return "¥%.2f" % (int(tenths) / 1000)


def _channel_label(channel):
    return dict(db.PAY_CHANNELS).get(channel, channel)


def _order_period(order):
    grant_id = order.get("grant_id") if isinstance(order, dict) else None
    if grant_id:
        grant = db.grant_by_id(grant_id)
        if grant is not None:
            return "至 %s，不延长" % grant["expires_at"]
    item = db.package_by_name(order["name"])
    if item is None:
        return ""
    return item["period"]


def pay_wait_body(order, request):
    if order["status"] == "paid":
        fresh = db.user_by_id(order["user_id"])
        balance = fresh["balance"] if fresh else 0
        return (
            "<h1>支付完成</h1><p>已到账，当前余额 %d 额度。</p>"
            "<p><a href='/account'>返回主页</a> · <a href='/plans'>继续购买</a></p>"
        ) % balance
    if order["status"] != "pending":
        return "<h1>二维码已失效</h1><p class='muted'>请重新选择套餐。</p><p><a href='/plans'>返回购买</a></p>"
    token = order["token"]
    url = "%s/pay/%s" % (pay_origin(request), quote(token))
    body = (
        "<h1>扫码支付</h1>"
        "<div class='card paybox'><p><b>%s</b> · %s · %d 额度 · %s</p>"
        "<p class='muted'>%s</p><div class='qr'>%s</div>"
        "<p>请用手机扫描二维码，在打开的页面上点确认支付。</p>"
        "<p class='muted break'>%s</p>"
        "<p class='muted'>手机需和这台电脑在同一网络。等待确认… 超过 10 分钟需重新下单。</p></div>"
        "<script>setInterval(function(){fetch('/plans/pay/%s/status').then(function(r){return r.json()}).then(function(data){if(data.status&&data.status!=='pending'){location.reload()}}).catch(function(){})},2000)</script>"
    )
    return body % (
        html.escape(order["name"]),
        _money(order["price_cents"]),
        order["credits"],
        html.escape(_order_period(order)),
        html.escape(_channel_label(order["channel"])),
        qr_svg(url),
        html.escape(url),
        html.escape(token),
    )


def phone_pay_page(order, note="", status_code=200):
    if order is None:
        title, body = "支付", "<h1>没有这笔订单</h1><p>请回到电脑上重新下单。</p>"
    elif order["status"] == "paid":
        title, body = "支付完成", "<h1>支付完成</h1><p>%s 的 %d 额度已到账。</p>" % (
            html.escape(order["name"]),
            order["credits"],
        )
    elif order["status"] != "pending":
        title, body = "二维码已失效", "<h1>二维码已失效</h1><p>请回到电脑上重新下单。</p>"
    else:
        title = "确认支付"
        note_html = flash(note, status_code=status_code)
        body = (
            "<h1>%s</h1>%s<p><b>%s</b></p><p>%s · %d 额度 · %s</p>"
            "<form method='post'><button type='submit' data-busy='确认中…'>确认支付</button></form>"
            "<p class='muted'>确认后只增加这台电脑上的额度，不会从微信、支付宝或云闪付扣款。</p>"
        ) % (
            html.escape(_channel_label(order["channel"])),
            note_html,
            _money(order["price_cents"]),
            html.escape(order["name"]),
            order["credits"],
            html.escape(_order_period(order)),
        )
    document = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
body { margin: 0; font: 16px/1.5 "Segoe UI", sans-serif; background: #f4f6f8; color: #1c1f24; }
main { max-width: 420px; margin: 0 auto; padding: 28px 20px 48px; }
h1 { font-size: 22px; margin: 0 0 12px; }
.muted { color: #5c6570; }
.flash { margin: 12px 0; padding: 10px 12px; border-radius: 8px; border: 1px solid transparent; }
.flash.ok { background: #e8f7ee; border-color: #b7e0c4; color: #0f5132; }
.flash.err { background: #fdecee; border-color: #f1c0c5; color: #842029; }
.flash.info { background: #e7f1fb; border-color: #bfd6f6; color: #084298; }
button { width: 100%; margin-top: 16px; background: #0b57d0; color: #fff; border: 0; border-radius: 8px; padding: 12px 14px; font-size: 16px; }
button:disabled { opacity: .72; cursor: wait; }
</style>
<script>
document.addEventListener("submit", function (event) {
  var form = event.target;
  if (!form || form.getAttribute("data-busy") === "1") { event.preventDefault(); return; }
  form.setAttribute("data-busy", "1");
  var btn = form.querySelector("button[type=submit], button:not([type])");
  if (btn) { btn.disabled = true; btn.textContent = btn.getAttribute("data-busy") || "处理中…"; }
});
</script>
</head>
<body><main>__BODY__</main></body>
</html>""".replace("__TITLE__", html.escape(title)).replace("__BODY__", body)
    return HTMLResponse(document, status_code=status_code)


@app.get("/plans/pay/{token}/status")
def plans_pay_status(request: Request, token: str):
    user = current_user(request)
    if user is None:
        return JSONResponse({"ok": False}, status_code=401)
    order = db.order_by_token(token, user["id"])
    if order is None:
        return JSONResponse({"ok": False}, status_code=404)
    fresh = db.user_by_id(user["id"])
    return {"ok": True, "status": order["status"], "balance": fresh["balance"] if fresh else 0}


@app.get("/plans/pay/{token}", response_class=HTMLResponse)
def plans_pay(request: Request, token: str):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/plans/pay/%s" % quote(token))
    if _is_admin(user):
        return RedirectResponse("/admin")
    order = db.order_by_token(token, user["id"])
    if order is None:
        return page("购买套餐", "<h1>没有这笔订单</h1><p><a href='/plans'>返回购买</a></p>", user=user, status_code=404)
    return page("购买套餐", pay_wait_body(order, request), user=user)


@app.get("/pay/{token}", response_class=HTMLResponse)
def pay_scan(token: str):
    return phone_pay_page(db.order_by_token(token))


@app.post("/pay/{token}", response_class=HTMLResponse)
def pay_confirm(token: str):
    order, error = db.settle_order(token)
    if error:
        current = db.order_by_token(token)
        return phone_pay_page(current, error, 400)
    return phone_pay_page(order)


@app.post("/buy")
async def buy(request: Request):
    return RedirectResponse("/plans", status_code=303)


@app.get("/logout")
def logout(request: Request):
    db.drop_session(request.cookies.get("hc_session") or "")
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie("hc_session")
    return response


@app.get("/device", response_class=HTMLResponse)
def device_page(request: Request, code: str = ""):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=%s" % quote("/device?code=" + code, safe=""))
    if not code:
        return page("授权托盘", "<h1>缺少设备码</h1>", user=user)
    return page(
        "授权托盘",
        "<h1>授权这台电脑</h1><p>登录身份：%s</p>"
        "<form method='post' action='/device'><input type='hidden' name='code' value='%s'>"
        "<button type='submit' data-busy='授权中…'>允许托盘使用我的额度</button></form>"
        % (html.escape(db.user_label(user)), html.escape(code)),
        user=user,
    )


@app.post("/device")
async def device_confirm(request: Request):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    form = await request.form()
    code = str(form.get("code") or "").strip()
    ok = db.confirm_device(code, user["id"])
    if ok:
        return RedirectResponse(
            "/account?note=%s" % quote("这台电脑已授权。回到托盘即可使用。"),
            status_code=303,
        )
    return RedirectResponse(
        "/account?note=%s" % quote("授权失败：授权码已失效或不存在，请在托盘里重新点登录后再授权。"),
        status_code=303,
    )


@app.post("/device/latest")
async def device_confirm_latest(request: Request):
    user = current_user(request)
    if user is None:
        return RedirectResponse("/login?next=/account", status_code=303)
    if db.confirm_latest_device(user["id"]):
        return RedirectResponse(
            "/account?note=%s" % quote("这台电脑已授权。回到托盘即可使用。"),
            status_code=303,
        )
    return RedirectResponse(
        "/account?note=%s"
        % quote("没有等到托盘的授权请求。请确认托盘已打开并稍等几秒后重试；若仍失败，先退出托盘再重新打开。"),
        status_code=303,
    )


@app.get("/device/result", response_class=HTMLResponse)
def device_result(ok: int = 0):
    if ok:
        return page(
            "授权托盘",
            "<h1>授权结果</h1>%s<p><a href='/account'>返回主页</a></p>"
            % flash("这台电脑已授权，可以回到托盘图标那里。", "ok"),
        )
    return page(
        "授权托盘",
        "<h1>授权结果</h1>%s<p class='muted'>如果托盘菜单里已经显示用户名，说明刚才已经授权成功。</p>"
        "<p><a href='/account'>返回主页</a></p>"
        % flash("授权失败：这个授权码已经失效，请在托盘里重新点登录。", "err"),
    )


@app.post("/api/device/start")
def device_start():
    device_code, user_code = db.start_device()
    return {"device_code": device_code, "user_code": user_code}


@app.post("/api/device/poll")
async def device_poll(request: Request):
    body = await request.json()
    return db.poll_device(str(body.get("device_code") or ""))


@app.post("/api/v1/reset")
def reset_chat(request: Request):
    user = bearer(request)
    if user is None:
        return JSONResponse({"ok": False, "error": "请先在托盘登录。"}, status_code=401)
    db.reset_agents(user["id"])
    return {"ok": True}


@app.post("/api/v1/service")
async def service_state(request: Request):
    user = bearer(request)
    if user is None:
        return JSONResponse({"ok": False, "error": "请先在托盘登录。"}, status_code=401)
    body = await request.json()
    if body.get("on"):
        db.touch_service(user["id"])
    else:
        db.clear_service(user["id"])
    return {"ok": True}


@app.get("/api/v1/me")
def me(request: Request):
    user = bearer(request)
    if user is None:
        return JSONResponse({"ok": False}, status_code=401)
    username = user["username"] if "username" in user.keys() and user["username"] else ""
    return {
        "ok": True,
        "username": username,
        "email": user["email"] or "",
        "phone": (user["phone"] or "") if "phone" in user.keys() else "",
        "balance": user["balance"],
        "model": user["model"],
    }


@app.get("/api/v1/local/pending")
async def local_pending(request: Request):
    user = bearer(request)
    if user is None:
        return JSONResponse({"ok": False, "error": "请先在托盘登录。"}, status_code=401)
    return {"ok": True, "jobs": local_jobs.pending_for(user["id"])}


@app.post("/api/v1/local/result")
async def local_result(request: Request):
    user = bearer(request)
    if user is None:
        return JSONResponse({"ok": False, "error": "请先在托盘登录。"}, status_code=401)
    body = await request.json()
    job_id = str(body.get("id") or body.get("job_id") or "").strip()
    result = body.get("result")
    if not isinstance(result, dict):
        result = {"ok": False, "error": "结果格式不对"}
    if not job_id:
        return JSONResponse({"ok": False, "error": "缺少任务 id"}, status_code=400)
    if not local_jobs.submit_result(user["id"], job_id, result):
        return JSONResponse({"ok": False, "error": "任务不存在或已过期"}, status_code=404)
    return {"ok": True}


@app.post("/api/v1/chat")
async def chat(request: Request):
    user = bearer(request)
    if user is None:
        return JSONResponse({"ok": False, "error": "请先在托盘登录。"}, status_code=401)
    stored_model = (user["model"] or os.environ.get("CURSOR_MODEL") or "composer-2.5").strip()
    label = cursor_bridge.model_label(stored_model)

    def denied(message, status):
        return JSONResponse(
            {
                "ok": False,
                "error": cursor_bridge.with_model_stamp(message, label),
                "model": label,
            },
            status_code=status,
        )

    if not db.has_credit(user["id"]):
        if db.open_grants(user["id"]):
            message = "额度已用完。有效期还在，可在网页升级套餐，或按个数加购。加购不延长到期时间。"
        else:
            message = "额度不足。请在网页购买套餐。"
        return denied(message, 402)
    body = await request.json()
    prompt = str(body.get("prompt") or "").strip()
    cwd = str(body.get("cwd") or "").strip() or "(未提供工作区)"
    images = body.get("images") or []
    model = cursor_bridge.model_for_sdk(stored_model)
    row = db.agent_row(user["id"], cwd)
    agent_id = ""
    summary = ""
    if row is not None and row["model"] == stored_model:
        agent_id = row["agent_id"]
        summary = row["summary"]
    elif row is not None:
        summary = row["summary"]
    key = db.checkout_key(user["id"])
    if key is not None:
        db.touch_model_use(user["id"])
    if key is None:
        if db.active_key_count() == 0:
            message = "服务器还没有配置 API key。请联系服务商。"
            status = 502
        else:
            message = "当前没有空闲的 API key，请稍后再试。"
            status = 503
        return denied(message, status)
    try:
        result = await asyncio.to_thread(
            cursor_bridge.complete,
            key["secret"],
            model,
            cwd,
            prompt,
            images,
            agent_id,
            summary,
            user["id"],
        )
    except cursor_bridge.BridgeError as exc:
        return denied(str(exc), 502)
    except Exception as exc:
        return denied("模型调用失败：%s" % exc, 502)
    finally:
        db.checkin_key(key["id"])
    answer = result["answer"]
    piece = "用户：%s\n回答：%s" % (prompt[:300], answer[:500])
    combined = ((summary + "\n" + piece).strip())[-1200:]
    db.save_agent(user["id"], cwd, stored_model, result["agent_id"], combined)
    credits = cursor_bridge.credits_for_turn(prompt, answer, result.get("usage"), stored_model)
    taken = db.spend(user["id"], credits, "对话")
    db.note_key_spend(key["id"], taken)
    fresh = db.user_by_id(user["id"])
    return {
        "ok": True,
        "answer": cursor_bridge.with_model_stamp(answer, label),
        "balance": fresh["balance"],
        "model": label,
        "files": result.get("files") or [],
    }


def _is_admin(user):
    if user is None:
        return False
    name = user["username"] if "username" in user.keys() else ""
    return str(name or "") == "admin"


def _admin_token():
    return os.environ.get("HOOK_CURSOR_ADMIN_TOKEN", "").strip()


def _admin_ok(request):
    if _is_admin(current_user(request)):
        return True
    expected = _admin_token()
    given = request.cookies.get("hc_admin", "")
    if not expected or not given:
        return False
    return secrets.compare_digest(given, expected)


def _rows(cells):
    return "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % cell for cell in row) for row in cells)


def pager(path, page, pages, total, param="page", extra=None):
    """Page links for a list. A single page only shows the total."""
    if total <= 0:
        return ""
    if pages <= 1:
        return "<p class='muted'>共 %d 条</p>" % total

    def link(number, label, current=False, disabled=False):
        if disabled:
            return "<span class='off'>%s</span>" % label
        if current:
            return "<span class='current'>%s</span>" % label
        query = [
            "%s=%s" % (quote(str(key)), quote(str(value)))
            for key, value in (extra or {}).items()
            if str(value) not in ("", "1")
        ]
        query.append("%s=%s" % (quote(str(param)), quote(str(number))))
        return "<a href='%s?%s'>%s</a>" % (html.escape(path, quote=True), "&".join(query), label)

    start = max(1, page - 2)
    end = min(pages, start + 4)
    start = max(1, end - 4)
    parts = [link(page - 1, "上一页", disabled=page <= 1)]
    if start > 1:
        parts.append(link(1, "1"))
        if start > 2:
            parts.append("<span class='meta'>…</span>")
    for number in range(start, end + 1):
        parts.append(link(number, str(number), current=number == page))
    if end < pages:
        if end < pages - 1:
            parts.append("<span class='meta'>…</span>")
        parts.append(link(pages, str(pages)))
    parts.append(link(page + 1, "下一页", disabled=page >= pages))
    parts.append("<span class='meta'>共 %d 条</span>" % total)
    return "<nav class='pager'>%s</nav>" % "".join(parts)


def _admin_block(title, header, rows_html, empty, page_no, pages, total, param, extra):
    return (
        "<h2>%s</h2><table>%s%s</table>%s"
        % (
            title,
            header,
            rows_html or empty,
            pager("/admin", page_no, pages, total, param, extra),
        )
    )


@app.post("/admin/packages")
async def admin_packages(request: Request):
    if not _is_admin(current_user(request)):
        return RedirectResponse("/login?next=/admin", status_code=303)
    form = await request.form()
    db.set_package_credits(str(form.get("name") or ""), form.get("credits"))
    return RedirectResponse("/admin#packages", status_code=303)


@app.get("/admin/online")
def admin_online(request: Request):
    if not _is_admin(current_user(request)):
        return JSONResponse({"ok": False}, status_code=401)
    return {"ok": True, "online": db.model_online_count(), "service": db.service_started_count()}


@app.get("/admin", response_class=HTMLResponse)
def admin_home(request: Request):
    user = current_user(request)
    if not _is_admin(user):
        return RedirectResponse("/login?next=/admin")
    report = db.admin_overview()
    login_no = request.query_params.get("login", "1")
    user_no = request.query_params.get("users", "1")
    pay_no = request.query_params.get("pay", "1")
    logins, login_total, login_page, login_pages = db.admin_login_page(login_no)
    people, people_total, people_page, people_pages = db.admin_user_page(user_no)
    payments, pay_total, pay_page, pay_pages = db.admin_payment_page(pay_no)
    kind_name = {"purchase": "充值", "grant": "赠送"}
    kept = {"login": login_page, "users": people_page, "pay": pay_page}
    body = (
        "<h1>统计</h1><p class='muted'>只显示普通用户。每页 20 条。API key 的分配是当前占用，租约 30 分钟后释放。</p>"
        "<div class='stats'>"
        "<div class='card'><div class='muted'>当前在线</div><b id='model-online'>%d</b><div class='muted'>近 5 分钟调用过模型</div></div>"
        "<div class='card'><div class='muted'>服务启动状态</div><b id='service-on'>%d</b><div class='muted'>托盘已启动，含闲着没提问</div></div>"
        "<div class='card'><div class='muted'>用户</div><b>%d</b><div class='muted'>今日注册 %d</div></div>"
        "<div class='card'><div class='muted'>今日登录</div><b>%d</b></div>"
        "<div class='card'><div class='muted'>总充值</div><b>%s</b><div class='muted'>普通用户实付</div></div>"
        "<div class='card'><div class='muted'>花费</div><b>%s</b><div class='muted'>按每额度 ¥0.02</div></div>"
        "<div class='card'><div class='muted'>剩余额度</div><b>%s</b><div class='muted'>按每额度 ¥0.02</div></div>"
        "</div>"
        "<script>setInterval(function(){fetch('/admin/online').then(function(r){return r.json()}).then(function(data){var a=document.getElementById('model-online');var b=document.getElementById('service-on');if(a&&typeof data.online==='number'){a.textContent=String(data.online)}if(b&&typeof data.service==='number'){b.textContent=String(data.service)}}).catch(function(){})},5000);</script>"
        "%s%s%s"
        "<h2 id='packages'>套餐额度</h2>"
        "<p class='muted'>保存后，购买页立刻按这个额度卖。填 0 时，用户看到的套餐右上角是「没有额度」，并且不能购买。</p>"
        "<table><tr><td>套餐</td><td>价格</td><td>期限</td><td>额度</td></tr>%s</table>"
        "<h2>API key</h2><p><a href='/admin/keys'>管理密钥</a></p>"
        "<p class='muted'>这里的花费按每个额度 ¥0.02 估算。模型成本是每个额度 ¥0.016。套餐按标价入账：尝鲜 ¥5 / 230 额度，体验 ¥30 / 1400 额度，月套餐 ¥149 / 7500 额度，季套餐 ¥429 / 22400 额度，年套餐 ¥1589 / 89500 额度。</p>"
        "<table><tr><td>名称</td><td>末四位</td><td>状态</td><td>分配给</td><td>租约到期</td><td>密钥到期</td><td>花费</td><td>实际花费</td><td>盈利</td></tr>%s</table>"
    ) % (
        report["model_online"],
        report["service_started"],
        report["user_count"],
        report["registered_today"],
        report["logins_today"],
        _yuan(report["paid_cents"]),
        _yuan(report["spent_credits"] * db.CREDIT_PRICE_CENTS),
        _yuan(report["balance_total"] * db.CREDIT_PRICE_CENTS),
        _admin_block(
            "登录",
            "<tr><td>时间</td><td>用户</td><td>邮箱</td></tr>",
            _rows(
                [
                    (html.escape(item["created_at"]), html.escape(item["username"] or "—"), html.escape(item["email"] or ""))
                    for item in logins
                ]
            ),
            "<tr><td colspan='3'>还没有登录</td></tr>",
            login_page,
            login_pages,
            login_total,
            "login",
            {"users": kept["users"], "pay": kept["pay"]},
        ),
        _admin_block(
            "注册与余额",
            "<tr><td>注册时间</td><td>用户</td><td>邮箱</td><td>充值</td><td>花费</td><td>剩余额度</td></tr>",
            _rows(
                [
                    (
                        html.escape(item["created_at"]),
                        html.escape((item["username"] or "—") + ("（已注销）" if item.get("cancelled_at") else "")),
                        html.escape(item["email"] or ""),
                        _yuan(item["paid_cents"]),
                        _yuan(item["used_credits"] * db.CREDIT_PRICE_CENTS),
                        "%s<span class='muted'>（%d 额度）</span>" % (
                            _yuan(item["balance"] * db.CREDIT_PRICE_CENTS),
                            item["balance"],
                        ),
                    )
                    for item in people
                ]
            ),
            "<tr><td colspan='6'>还没有用户</td></tr>",
            people_page,
            people_pages,
            people_total,
            "users",
            {"login": kept["login"], "pay": kept["pay"]},
        ),
        _admin_block(
            "充值与赠送",
            "<tr><td>时间</td><td>用户</td><td>类型</td><td>额度</td><td>说明</td></tr>",
            _rows(
                [
                    (
                        html.escape(item["created_at"]),
                        html.escape(item["username"] or "—"),
                        kind_name.get(item["kind"], html.escape(item["kind"])),
                        str(item["credits"]),
                        html.escape(item["note"] or ""),
                    )
                    for item in payments
                ]
            ),
            "<tr><td colspan='5'>还没有充值</td></tr>",
            pay_page,
            pay_pages,
            pay_total,
            "pay",
            {"login": kept["login"], "users": kept["users"]},
        ),
        _package_editor(),
        _rows(
            [
                (
                    html.escape(item["label"]),
                    html.escape(item["tail"]),
                    html.escape(item["state"]),
                    html.escape(item["holder"] or "—"),
                    html.escape(item["lease"] or "—"),
                    html.escape(item["expires"]),
                    _yuan_tenth(_key_accounts(item["spent_credits"])[0]),
                    _yuan_tenth(_key_accounts(item["spent_credits"])[1]),
                    _yuan_tenth(_key_accounts(item["spent_credits"])[2]),
                )
                for item in report["keys"]
            ]
        )
        or "<tr><td>池是空的</td></tr>",
    )
    return page("统计", body, user=user)


@app.get("/admin/keys", response_class=HTMLResponse)
def admin_keys(request: Request):
    if not _admin_ok(request):
        if not _admin_token():
            return RedirectResponse("/login?next=/admin/keys")
        return page(
            "API key",
            "<h1>管理 API key</h1><form method='post' action='/admin/login'>"
            "<label>管理口令</label><input name='token' type='password' required>"
            "<button type='submit'>进入</button></form>",
        )
    rows = []
    for item in db.list_keys():
        state = "使用中" if item["inflight"] else "空闲"
        if item["status"] != "active":
            state = "已停用"
        action = "active" if item["status"] != "active" else "disabled"
        label = "启用" if action == "active" else "停用"
        expires = float(item.get("expires_at") or 0)
        if expires and expires <= time.time():
            state = "已到期"
        expiry = "长期" if expires <= 0 else time.strftime("%Y-%m-%d %H:%M", time.localtime(expires))
        spent = int(item.get("spent_credits") or 0)
        charged, cost, profit = _key_accounts(spent)
        rows.append(
            "<tr><td>%s</td><td>…%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>"
            "<form method='post' action='/admin/keys/status'>"
            "<input type='hidden' name='id' value='%s'><input type='hidden' name='status' value='%s'>"
            "<button type='submit'>%s</button></form></td></tr>"
            % (
                html.escape(item["label"]),
                html.escape(item["tail"]),
                state,
                _yuan_tenth(charged),
                _yuan_tenth(cost),
                _yuan_tenth(profit),
                html.escape(expiry),
                item["id"],
                action,
                label,
            )
        )
    body = (
        "<h1>API key 池</h1><p class='muted'>一把 key 同时只服务一台电脑。当前启用 %d 把。</p>"
        "<p><a href='/admin'>返回统计</a></p>"
        "<table><tr><td>名称</td><td>末四位</td><td>状态</td><td>花费</td><td>实际花费</td><td>盈利</td><td>到期</td><td></td></tr>%s</table>"
        "<form method='post' action='/admin/keys'><label>名称</label><input name='label'>"
        "<label>API key</label><input name='secret' type='password' required>"
        "<label>有效天数，留空表示长期</label><input name='days' inputmode='numeric'>"
        "<button type='submit'>加入池</button></form>"
    ) % (db.active_key_count(), "".join(rows) or "<tr><td>池是空的</td></tr>")
    return page("API key", body, user=current_user(request))


@app.post("/admin/login")
async def admin_login(request: Request):
    expected = _admin_token()
    form = await request.form()
    given = str(form.get("token") or "")
    if not expected or not secrets.compare_digest(given, expected):
        return page("API key", "<h1>口令不对</h1><p><a href='/admin/keys'>重试</a></p>", status_code=403)
    response = RedirectResponse("/admin/keys", status_code=303)
    response.set_cookie("hc_admin", given, httponly=True, samesite="lax")
    return response


@app.post("/admin/keys")
async def admin_add_key(request: Request):
    if not _admin_ok(request):
        return RedirectResponse("/admin/keys", status_code=303)
    form = await request.form()
    days_text = str(form.get("days") or "").strip()
    expires_at = 0
    if days_text:
        try:
            days = int(days_text)
        except ValueError:
            days = 0
        if days < 1:
            return page("API key", "<h1>有效天数要是正整数</h1><p><a href='/admin/keys'>返回</a></p>", status_code=400)
        expires_at = time.time() + days * 86400
    added = db.add_key(str(form.get("secret") or ""), str(form.get("label") or ""), expires_at)
    if added is None:
        return page("API key", "<h1>key 太短，没有加入</h1><p><a href='/admin/keys'>返回</a></p>", status_code=400)
    if added is False:
        return page("API key", "<h1>这把 key 已经在池里</h1><p><a href='/admin/keys'>返回</a></p>")
    return RedirectResponse("/admin/keys", status_code=303)


@app.post("/admin/keys/status")
async def admin_key_status(request: Request):
    if not _admin_ok(request):
        return RedirectResponse("/admin/keys", status_code=303)
    form = await request.form()
    db.set_key_status(form.get("id") or 0, str(form.get("status") or ""))
    return RedirectResponse("/admin/keys", status_code=303)
