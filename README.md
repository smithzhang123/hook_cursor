# AI大模型助手

本机三块：Cursor 钩子、托盘、本地云端。云端保存对话并调用 Cursor，托盘退出后钩子立即放行。

## 启动

```bat
set CURSOR_API_KEY=你的密钥
set HOOK_CURSOR_ADMIN_TOKEN=管理口令
D:\software\python\python.exe -m pip install -r server\requirements.txt -r tray\requirements.txt
D:\software\python\python.exe -m uvicorn server.app:app --app-dir D:\project\hook_cursor --host 0.0.0.0 --port 8787
```

云端可以放在另一台机器上。每台电脑的托盘在 `%USERPROFILE%\.hook_cursor\config.json` 里把 `server` 写成这台云端的地址，例如 `http://192.168.1.10:8787`。地址不是本机时，托盘不会再启动一份本地服务。

API key 放在云端的池里，不放到托盘上。启动时 `CURSOR_API_KEY` 和逗号分隔的 `CURSOR_API_KEYS` 会自动入池。之后在 `/admin/keys` 用管理口令添加。一把 key 同时只服务一台电脑；池里有几把空闲 key，就有几台电脑能同时提问。key 都在忙时，后来的请求会马上返回“当前没有空闲的 API key”，不会占住钩子的等待时间。

另开一个终端：

```bat
D:\project\hook_cursor\tray\AI-model-assistant.exe
```

用 Cursor 打开 `D:\project\hook_cursor` 后，钩子才会接到这个项目。网页在 http://127.0.0.1:8787 。注册时填写用户名、邮箱、验证码和密码，完成后用用户名和密码登录。忘记密码会把新密码发到注册邮箱，登录后可以在账户页再改。托盘右键可以登录、看余额、新对话、退出。授权托盘仍使用设备码，邮件不会发到托盘。

发信使用 SMTP，不需要短信签名和运营商报备。云服务器请用 465 端口。未配置下面三项时，登录页会提示还没有配置发信邮箱。

```bat
set HOOK_CURSOR_SMTP_HOST=smtp.qq.com
set HOOK_CURSOR_SMTP_PORT=465
set HOOK_CURSOR_SMTP_USER=发信邮箱
set HOOK_CURSOR_SMTP_PASSWORD=邮箱授权码
```

QQ 邮箱在 mail.qq.com 的「设置 → 账号」里开启 SMTP，生成的授权码填到 `HOOK_CURSOR_SMTP_PASSWORD`，不要填 QQ 密码。腾讯企业邮把主机改成 `smtp.exmail.qq.com`。这四行也可以写在 `data/smtp.env`，云端启动时会读取，这个文件不要提交。本机调试可以设置 `HOOK_CURSOR_MAIL_DEV=1`，这种模式下不会真正发信，验证码只打印在云端进程的输出里。

购买套餐在本地是模拟支付，不会产生真实扣款。
