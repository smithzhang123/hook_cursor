#!/bin/sh
# Start the local server on this Linux machine. Listens only on 127.0.0.1.
set -eu
ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
PY="${PYTHON:-python3}"
if ! "$PY" -c "import venv" 2>/dev/null; then
  echo "需要 python3 和 venv。Debian/Ubuntu 请先安装 python3-venv。"
  exit 1
fi
if [ ! -x "$ROOT/.venv/bin/python" ]; then
  "$PY" -m venv "$ROOT/.venv"
fi
# shellcheck disable=SC1091
. "$ROOT/.venv/bin/activate"
python -m pip install -r "$ROOT/server/requirements.txt" -r "$ROOT/tray/requirements.txt"
python "$ROOT/linux/install_hook.py"
PORT="${HOOK_CURSOR_PORT:-8787}"
if [ -z "${HOOK_CURSOR_SMTP_HOST:-}" ] && [ ! -f "$ROOT/data/smtp.env" ]; then
  export HOOK_CURSOR_MAIL_DEV=1
  echo "未配置发信邮箱，注册和找回密码的验证码会打印在这个窗口。"
fi
echo "网页 http://127.0.0.1:${PORT}"
echo "有桌面时，另开一个终端运行托盘："
echo "  $ROOT/.venv/bin/python $ROOT/tray/tray_app.py"
exec python -m uvicorn server.app:app --app-dir "$ROOT" --host 127.0.0.1 --port "$PORT"
