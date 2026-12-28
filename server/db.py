# -*- coding: utf-8 -*-
import calendar
import hashlib
import os
import re
import secrets
import sqlite3
import time

# One credit of usage costs ¥0.016. Listed add-on price is ¥0.02, which is a 20% profit.
CREDIT_PRICE_CENTS = 2
CREDIT_PRICE_TENTHS = CREDIT_PRICE_CENTS * 10
CREDIT_COST_TENTHS = 16
# name, price_cents, credits, length, unit. Prices are whole yuan. Credits are the figures set for each plan.
PACKAGES = (
    ("尝鲜版", 500, 230, 1, "day"),
    ("体验版", 3000, 1400, 10, "day"),
    ("月套餐", 14900, 7500, 1, "month"),
    ("季套餐", 42900, 22400, 3, "month"),
    ("年套餐", 158900, 89500, 1, "year"),
)


def data_dir():
    base = os.environ.get("HOOK_CURSOR_DATA")
    if not base:
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    os.makedirs(base, exist_ok=True)
    return base


def connect():
    path = os.path.join(data_dir(), "hook_cursor.db")
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init():
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                balance INTEGER NOT NULL DEFAULT 0,
                model TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS device_codes (
                device_code TEXT PRIMARY KEY,
                user_code TEXT UNIQUE NOT NULL,
                user_id INTEGER,
                status TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agents (
                user_id INTEGER NOT NULL,
                cwd TEXT NOT NULL,
                model TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (user_id, cwd)
            );
            CREATE TABLE IF NOT EXISTS ledger (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                credits INTEGER NOT NULL,
                note TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY,
                secret TEXT UNIQUE NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                inflight INTEGER NOT NULL DEFAULT 0,
                checked_out_at REAL NOT NULL DEFAULT 0,
                last_used REAL NOT NULL DEFAULT 0
            );
            """
        )
        conn.execute("PRAGMA journal_mode=WAL")
        columns = [row[1] for row in conn.execute("PRAGMA table_info(users)")]
        if "phone" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN phone TEXT")
        if "username" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN username TEXT")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_phone ON users(phone)")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_username ON users(username)")
        if "cancelled_at" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN cancelled_at TEXT")
        if "former_username" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN former_username TEXT")
        if "former_email" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN former_email TEXT")
        if "last_model_at" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN last_model_at REAL NOT NULL DEFAULT 0")
        if "last_service_at" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN last_service_at REAL NOT NULL DEFAULT 0")
        key_columns = [row[1] for row in conn.execute("PRAGMA table_info(api_keys)")]
        if "expires_at" not in key_columns:
            conn.execute("ALTER TABLE api_keys ADD COLUMN expires_at REAL NOT NULL DEFAULT 0")
        if "holder_id" not in key_columns:
            conn.execute("ALTER TABLE api_keys ADD COLUMN holder_id INTEGER NOT NULL DEFAULT 0")
        if "spent_credits" not in key_columns:
            conn.execute("ALTER TABLE api_keys ADD COLUMN spent_credits INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sms_codes (
                id INTEGER PRIMARY KEY,
                phone TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                ip TEXT NOT NULL DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                used_at REAL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                price_cents INTEGER NOT NULL,
                credits INTEGER NOT NULL,
                channel TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                paid_at TEXT,
                token TEXT
            )
            """
        )
        order_columns = [row[1] for row in conn.execute("PRAGMA table_info(orders)")]
        if "token" not in order_columns:
            conn.execute("ALTER TABLE orders ADD COLUMN token TEXT")
        if "grant_id" not in order_columns:
            conn.execute("ALTER TABLE orders ADD COLUMN grant_id INTEGER")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS orders_token ON orders(token)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS grants (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                credits_left INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS grants_user ON grants(user_id, expires_at)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS email_codes (
                id INTEGER PRIMARY KEY,
                email TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                ip TEXT NOT NULL DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                used_at REAL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS package_settings (
                name TEXT PRIMARY KEY,
                credits INTEGER NOT NULL
            )
            """
        )
    release_all_keys()
    seed_keys_from_env()
    ensure_admin()


def period_label(amount, unit):
    amount = int(amount)
    if unit == "day":
        return "%d 天" % amount
    if unit == "month":
        return "%d 个月" % amount
    if unit == "year":
        return "%d 年" % amount
    return ""


def packages():
    overrides = {}
    with connect() as conn:
        for row in conn.execute("SELECT name, credits FROM package_settings"):
            overrides[row["name"]] = int(row["credits"])
    rows = []
    for name, price, credits, amount, unit in PACKAGES:
        rows.append(
            {
                "name": name,
                "price_cents": int(price),
                "credits": overrides.get(name, int(credits)),
                "amount": int(amount),
                "unit": unit,
                "period": period_label(amount, unit),
            }
        )
    return rows


def set_package_credits(name, credits):
    """Store the quota a package grants. Zero is allowed and means the plan has no quota."""
    known = {item[0] for item in PACKAGES}
    if name not in known:
        return False
    try:
        credits = int(credits)
    except (TypeError, ValueError):
        return False
    if credits < 0 or credits > 1000000:
        return False
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO package_settings (name, credits) VALUES (?, ?)
            ON CONFLICT(name) DO UPDATE SET credits = excluded.credits
            """,
            (name, credits),
        )
    return True


def grant_by_id(grant_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT id, user_id, name, credits_left, expires_at FROM grants WHERE id = ?",
            (grant_id,),
        ).fetchone()
    return dict(row) if row is not None else None


def package_by_name(name):
    for item in packages():
        if item["name"] == name:
            return item
    return None


def topup_price_cents(package_name, credits):
    """Extra credits use the plan's unit price. Month, quarter, and year add 5%."""
    credits = int(credits)
    chosen = package_by_name(package_name)
    if chosen is None or int(chosen["credits"]) <= 0 or int(chosen["price_cents"]) <= 0:
        return credits * CREDIT_PRICE_CENTS
    pack = int(chosen["credits"])
    price = int(chosen["price_cents"])
    if package_name not in ("尝鲜版", "体验版"):
        price *= 105
        pack *= 100
    return (credits * price + pack // 2) // pack


def _shift_months(stamp, months):
    year = stamp.tm_year + (stamp.tm_mon - 1 + months) // 12
    month = (stamp.tm_mon - 1 + months) % 12 + 1
    day = min(stamp.tm_mday, calendar.monthrange(year, month)[1])
    return time.mktime((year, month, day, stamp.tm_hour, stamp.tm_min, stamp.tm_sec, 0, 0, -1))


def expires_text(start_text, amount, unit):
    stamp = time.strptime(start_text, "%Y-%m-%d %H:%M:%S")
    if unit == "day":
        when = time.mktime(stamp) + int(amount) * 86400
    elif unit == "month":
        when = _shift_months(stamp, int(amount))
    elif unit == "year":
        when = _shift_months(stamp, int(amount) * 12)
    else:
        when = time.mktime(stamp)
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when))


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), 120000)
    return salt + ":" + digest.hex()


def verify_password(password, stored):
    if not stored or ":" not in str(stored):
        return False
    salt, _digest = str(stored).split(":", 1)
    return secrets.compare_digest(hash_password(password, salt), stored)


def now_text():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def create_user(email, password):
    email = email.strip().lower()
    with connect() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO users (email, password_hash, balance, model, created_at) VALUES (?, ?, 50, '', ?)",
                (email, hash_password(password), now_text()),
            )
        except sqlite3.IntegrityError:
            return None
        user_id = cur.lastrowid
        conn.execute(
            "INSERT INTO ledger (user_id, kind, credits, note, created_at) VALUES (?, 'grant', 50, '注册赠送', ?)",
            (user_id, now_text()),
        )
        return user_id


def user_by_email(email):
    with connect() as conn:
        return conn.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()


def normalize_phone(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if digits.startswith("86") and len(digits) == 13:
        digits = digits[2:]
    if re.fullmatch(r"1[3-9]\d{9}", digits):
        return digits
    return ""


def _sms_pepper():
    path = os.path.join(data_dir(), "sms_pepper")
    if not os.path.exists(path):
        with open(path, "w", encoding="ascii") as handle:
            handle.write(secrets.token_hex(32))
    with open(path, "r", encoding="ascii") as handle:
        return handle.read().strip()


def _sms_hash(phone, code):
    material = "%s:%s:%s" % (_sms_pepper(), phone, code)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def issue_sms(phone, ip):
    """Store a one-time code. The plaintext code is only returned to the sender."""
    phone = normalize_phone(phone)
    if not phone:
        return {"code": "", "id": None, "error": "请输入中国大陆手机号。"}
    now = time.time()
    ip = str(ip or "")[:64]
    with connect() as conn:
        last = conn.execute(
            "SELECT created_at FROM sms_codes WHERE phone = ? ORDER BY id DESC LIMIT 1",
            (phone,),
        ).fetchone()
        if last is not None and now - float(last["created_at"]) < 60:
            return {"code": "", "id": None, "error": "请稍后再获取验证码。"}
        day = conn.execute(
            "SELECT COUNT(*) AS n FROM sms_codes WHERE phone = ? AND created_at > ?",
            (phone, now - 86400),
        ).fetchone()["n"]
        if day >= 10:
            return {"code": "", "id": None, "error": "今天的验证码次数已用完。"}
        if ip:
            recent = conn.execute(
                "SELECT COUNT(*) AS n FROM sms_codes WHERE ip = ? AND created_at > ?",
                (ip, now - 3600),
            ).fetchone()["n"]
            if recent >= 20:
                return {"code": "", "id": None, "error": "发送太频繁，请稍后再试。"}
        code = "%06d" % secrets.randbelow(1000000)
        conn.execute(
            """
            INSERT INTO sms_codes (phone, code_hash, ip, attempts, created_at, expires_at, used_at)
            VALUES (?, ?, ?, 0, ?, ?, NULL)
            """,
            (phone, _sms_hash(phone, code), ip, now, now + 300),
        )
        code_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
    return {"code": code, "id": code_id, "error": ""}


def drop_sms(code_id):
    if not code_id:
        return
    with connect() as conn:
        conn.execute("DELETE FROM sms_codes WHERE id = ? AND used_at IS NULL", (int(code_id),))


def consume_sms(phone, code):
    phone = normalize_phone(phone)
    code = str(code or "").strip()
    if not phone or not re.fullmatch(r"\d{6}", code):
        return False
    now = time.time()
    digest = _sms_hash(phone, code)
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT id, code_hash, attempts FROM sms_codes
            WHERE phone = ? AND used_at IS NULL AND expires_at >= ?
            ORDER BY id DESC LIMIT 1
            """,
            (phone, now),
        ).fetchone()
        if row is None or int(row["attempts"]) >= 5:
            conn.execute("COMMIT")
            return False
        if not secrets.compare_digest(row["code_hash"], digest):
            attempts = int(row["attempts"]) + 1
            if attempts >= 5:
                conn.execute(
                    "UPDATE sms_codes SET attempts = ?, used_at = ? WHERE id = ?",
                    (attempts, now, row["id"]),
                )
            else:
                conn.execute(
                    "UPDATE sms_codes SET attempts = ? WHERE id = ?",
                    (attempts, row["id"]),
                )
            conn.execute("COMMIT")
            return False
        cur = conn.execute(
            "UPDATE sms_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
            (now, row["id"]),
        )
        conn.execute("COMMIT")
        return cur.rowcount == 1
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def normalize_username(value):
    text = str(value or "").strip().lower()
    if re.fullmatch(r"[a-z0-9_\u4e00-\u9fff]{2,32}", text):
        return text
    return ""


def reserved_username(username):
    return normalize_username(username) == "admin"


def ensure_admin():
    """Keep the admin account. A custom password is applied only when the env var is set."""
    configured = os.environ.get("HOOK_CURSOR_ADMIN_PASSWORD", "").strip()
    password = configured or "admin"
    with connect() as conn:
        row = conn.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()
        if row is None:
            conn.execute(
                """
                INSERT INTO users (email, password_hash, balance, model, created_at, username)
                VALUES ('admin@hook.local', ?, 0, '', ?, 'admin')
                """,
                (hash_password(password), now_text()),
            )
        elif configured:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(configured), row["id"]),
            )


def password_ok(password):
    return 8 <= len(str(password or "")) <= 128


def make_password():
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(10))


def normalize_email(value):
    text = str(value or "").strip().lower()
    if len(text) > 120 or ".." in text:
        return ""
    if re.fullmatch(r"[a-z0-9._%+\-]+@[a-z0-9](?:[a-z0-9\-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9\-]*[a-z0-9])?)+", text):
        return text
    return ""


def _email_hash(email, code):
    material = "%s:%s:%s" % (_sms_pepper(), email, code)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def issue_mail(email, ip):
    """Store a one-time email code. The plaintext code is only returned to the sender."""
    email = normalize_email(email)
    if not email:
        return {"code": "", "id": None, "error": "请输入邮箱。"}
    now = time.time()
    ip = str(ip or "")[:64]
    with connect() as conn:
        last = conn.execute(
            "SELECT created_at FROM email_codes WHERE email = ? ORDER BY id DESC LIMIT 1",
            (email,),
        ).fetchone()
        if last is not None and now - float(last["created_at"]) < 60:
            return {"code": "", "id": None, "error": "请稍后再获取验证码。"}
        day = conn.execute(
            "SELECT COUNT(*) AS n FROM email_codes WHERE email = ? AND created_at > ?",
            (email, now - 86400),
        ).fetchone()["n"]
        if day >= 10:
            return {"code": "", "id": None, "error": "今天的验证码次数已用完。"}
        if ip:
            recent = conn.execute(
                "SELECT COUNT(*) AS n FROM email_codes WHERE ip = ? AND created_at > ?",
                (ip, now - 3600),
            ).fetchone()["n"]
            if recent >= 20:
                return {"code": "", "id": None, "error": "发送太频繁，请稍后再试。"}
        code = "%06d" % secrets.randbelow(1000000)
        conn.execute(
            """
            INSERT INTO email_codes (email, code_hash, ip, attempts, created_at, expires_at, used_at)
            VALUES (?, ?, ?, 0, ?, ?, NULL)
            """,
            (email, _email_hash(email, code), ip, now, now + 300),
        )
        code_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
    return {"code": code, "id": code_id, "error": ""}


def drop_mail(code_id):
    if not code_id:
        return
    with connect() as conn:
        conn.execute("DELETE FROM email_codes WHERE id = ? AND used_at IS NULL", (int(code_id),))


def finish_mail(code_id):
    if not code_id:
        return
    with connect() as conn:
        conn.execute(
            "UPDATE email_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
            (time.time(), int(code_id)),
        )


def consume_mail(email, code):
    email = normalize_email(email)
    code = str(code or "").strip()
    if not email or not re.fullmatch(r"\d{6}", code):
        return False
    now = time.time()
    digest = _email_hash(email, code)
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT id, code_hash, attempts FROM email_codes
            WHERE email = ? AND used_at IS NULL AND expires_at >= ?
            ORDER BY id DESC LIMIT 1
            """,
            (email, now),
        ).fetchone()
        if row is None or int(row["attempts"]) >= 5:
            conn.execute("COMMIT")
            return False
        if not secrets.compare_digest(row["code_hash"], digest):
            attempts = int(row["attempts"]) + 1
            if attempts >= 5:
                conn.execute(
                    "UPDATE email_codes SET attempts = ?, used_at = ? WHERE id = ?",
                    (attempts, now, row["id"]),
                )
            else:
                conn.execute(
                    "UPDATE email_codes SET attempts = ? WHERE id = ?",
                    (attempts, row["id"]),
                )
            conn.execute("COMMIT")
            return False
        cur = conn.execute(
            "UPDATE email_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
            (now, row["id"]),
        )
        conn.execute("COMMIT")
        return cur.rowcount == 1
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def login_email(email):
    """Return the user id, creating the account on first successful login."""
    email = normalize_email(email)
    if not email:
        return None
    with connect() as conn:
        row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if row is not None:
            return row["id"]
        try:
            cur = conn.execute(
                """
                INSERT INTO users (email, password_hash, balance, model, created_at)
                VALUES (?, '', 50, '', ?)
                """,
                (email, now_text()),
            )
        except sqlite3.IntegrityError:
            row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            return row["id"] if row else None
        user_id = cur.lastrowid
        conn.execute(
            "INSERT INTO ledger (user_id, kind, credits, note, created_at) VALUES (?, 'grant', 50, '首次登录赠送', ?)",
            (user_id, now_text()),
        )
        return user_id


def login_phone(phone):
    """Return the user id, creating the account on first successful login."""
    phone = normalize_phone(phone)
    if not phone:
        return None
    with connect() as conn:
        row = conn.execute("SELECT id FROM users WHERE phone = ?", (phone,)).fetchone()
        if row is not None:
            return row["id"]
        try:
            cur = conn.execute(
                """
                INSERT INTO users (email, password_hash, balance, model, created_at, phone)
                VALUES (?, '', 50, '', ?, ?)
                """,
                (phone, now_text(), phone),
            )
        except sqlite3.IntegrityError:
            row = conn.execute("SELECT id FROM users WHERE phone = ?", (phone,)).fetchone()
            return row["id"] if row else None
        user_id = cur.lastrowid
        conn.execute(
            "INSERT INTO ledger (user_id, kind, credits, note, created_at) VALUES (?, 'grant', 50, '首次登录赠送', ?)",
            (user_id, now_text()),
        )
        return user_id


def user_by_username(username):
    username = normalize_username(username)
    if not username:
        return None
    with connect() as conn:
        return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def user_by_account(value):
    row = user_by_username(value)
    if row is not None:
        return row
    email = normalize_email(value)
    if not email:
        return None
    return user_by_email(email)


def register_user(username, email, password):
    """Create an account. Returns (user_id, error)."""
    username = normalize_username(username)
    email = normalize_email(email)
    if username == "admin":
        return None, "这个用户名不可用。"
    if not username:
        return None, "用户名用 2 到 32 位中文、字母、数字或下划线。"
    if not email:
        return None, "请输入邮箱。"
    if not password_ok(password):
        return None, "密码至少 8 位。"
    with connect() as conn:
        if conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone():
            return None, "这个用户名已经有人用了。"
        if conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
            return None, "这个邮箱已经注册过了。"
        try:
            cur = conn.execute(
                """
                INSERT INTO users (email, password_hash, balance, model, created_at, username)
                VALUES (?, ?, 50, '', ?, ?)
                """,
                (email, hash_password(password), now_text(), username),
            )
        except sqlite3.IntegrityError:
            return None, "这个用户名或邮箱已经注册过了。"
        user_id = cur.lastrowid
        conn.execute(
            "INSERT INTO ledger (user_id, kind, credits, note, created_at) VALUES (?, 'grant', 50, '注册赠送', ?)",
            (user_id, now_text()),
        )
        return user_id, ""


def authenticate(username, password):
    user = user_by_username(username)
    if user is None or not verify_password(password, user["password_hash"]):
        return None
    if "cancelled_at" in user.keys() and user["cancelled_at"]:
        return None
    return user["id"]


def drop_session(token):
    if not token:
        return
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def cancel_account(user_id):
    """Mark the account cancelled and free its username and email. Rows stay."""
    with connect() as conn:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            return "没有这个用户。"
        if str(user["username"] or "") == "admin":
            return "这个账号不能注销。"
        if user["cancelled_at"]:
            return "这个账号已经注销。"
        now = now_text()
        updated = conn.execute(
            """
            UPDATE users
            SET cancelled_at = ?, former_username = ?, former_email = ?,
                username = NULL, email = ?, phone = NULL, password_hash = ?
            WHERE id = ? AND cancelled_at IS NULL
            """,
            (
                now,
                user["username"] or "",
                user["email"] or "",
                "cancelled-%d@invalid.hook" % user["id"],
                "cancelled",
                user_id,
            ),
        )
        if updated.rowcount != 1:
            return "这个账号已经注销。"
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.execute(
            "INSERT INTO ledger (user_id, kind, credits, note, created_at) VALUES (?, 'cancel', 0, ?, ?)",
            (user_id, "注销 %s %s" % (user["username"] or "", user["email"] or ""), now),
        )
    return ""


def set_password(user_id, password):
    if not password_ok(password):
        return False
    with connect() as conn:
        cur = conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(password), user_id),
        )
        return cur.rowcount == 1


def change_password(user_id, old_password, new_password):
    user = user_by_id(user_id)
    if user is None or not verify_password(old_password, user["password_hash"]):
        return "当前密码不对。"
    if not password_ok(new_password):
        return "新密码至少 8 位。"
    if not set_password(user_id, new_password):
        return "密码没有修改。"
    return ""


def user_label(user):
    if user is None:
        return ""
    username = user["username"] if "username" in user.keys() else ""
    if username:
        return username
    phone = user["phone"] if "phone" in user.keys() else ""
    return phone or user["email"] or ""


def user_by_id(user_id):
    with connect() as conn:
        _expire_grants(conn, user_id)
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def open_session(user_id):
    token = secrets.token_urlsafe(32)
    with connect() as conn:
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
            (token, user_id, now_text()),
        )
    return token


def user_by_token(token):
    if not token:
        return None
    with connect() as conn:
        row = conn.execute(
            """
            SELECT users.* FROM sessions
            JOIN users ON users.id = sessions.user_id
            WHERE sessions.token = ?
            """,
            (token,),
        ).fetchone()
        if row is not None:
            if row["cancelled_at"]:
                return None
            _expire_grants(conn, row["id"])
            row = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
            if row is not None and row["cancelled_at"]:
                return None
    return row


def start_device():
    device_code = secrets.token_urlsafe(24)
    user_code = secrets.token_hex(4)
    with connect() as conn:
        conn.execute("DELETE FROM device_codes WHERE created_at < ?", (time.time() - 600,))
        conn.execute(
            "INSERT INTO device_codes (device_code, user_code, status, created_at) VALUES (?, ?, 'pending', ?)",
            (device_code, user_code, time.time()),
        )
    return device_code, user_code


def confirm_device(user_code, user_id):
    if not user_code:
        return False
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM device_codes WHERE user_code = ?",
            (user_code,),
        ).fetchone()
        if row is None or time.time() - float(row["created_at"]) > 600:
            return False
        if row["status"] == "approved" and row["user_id"] == user_id:
            return True
        if row["status"] != "pending":
            return False
        conn.execute(
            "UPDATE device_codes SET status = 'approved', user_id = ? WHERE user_code = ? AND status = 'pending'",
            (user_id, user_code),
        )
    return True


def confirm_latest_device(user_id):
    """Approve the newest tray waiting on this server. Used by the account-page button."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM device_codes WHERE status = 'pending' AND created_at > ? ORDER BY created_at DESC LIMIT 1",
            (time.time() - 600,),
        ).fetchone()
        if row is None:
            return False
        conn.execute(
            "UPDATE device_codes SET status = 'approved', user_id = ? WHERE user_code = ? AND status = 'pending'",
            (user_id, row["user_code"]),
        )
    return True


def poll_device(device_code):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM device_codes WHERE device_code = ?",
            (device_code,),
        ).fetchone()
        if row is None or time.time() - row["created_at"] > 600:
            return {"status": "expired"}
        if row["status"] != "approved" or not row["user_id"]:
            return {"status": "pending"}
        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
            (token, row["user_id"], now_text()),
        )
        conn.execute("DELETE FROM device_codes WHERE device_code = ?", (device_code,))
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?",
            (row["user_id"],),
        ).fetchone()
    username = user["username"] if "username" in user.keys() and user["username"] else ""
    return {
        "status": "approved",
        "token": token,
        "username": username,
        "email": user["email"] or "",
        "phone": user["phone"] or "",
        "balance": user["balance"],
    }


def set_model(user_id, model):
    with connect() as conn:
        conn.execute("UPDATE users SET model = ? WHERE id = ?", (model.strip(), user_id))
        conn.execute("DELETE FROM agents WHERE user_id = ?", (user_id,))


def reset_agents(user_id):
    with connect() as conn:
        conn.execute("DELETE FROM agents WHERE user_id = ?", (user_id,))


def agent_row(user_id, cwd):
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM agents WHERE user_id = ? AND cwd = ?",
            (user_id, cwd),
        ).fetchone()


def save_agent(user_id, cwd, model, agent_id, summary):
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO agents (user_id, cwd, model, agent_id, summary)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id, cwd) DO UPDATE SET
                model = excluded.model,
                agent_id = excluded.agent_id,
                summary = excluded.summary
            """,
            (user_id, cwd, model, agent_id, summary),
        )


PAY_CHANNELS = (
    ("wechat", "微信支付"),
    ("alipay", "支付宝"),
    ("unionpay", "云闪付"),
)


_ORDER_SECONDS = 10 * 60


def _chosen_package(name, channel):
    chosen = None
    for item in packages():
        if item["name"] == name:
            chosen = item
            break
    if chosen is None:
        return None, "", "没有这个套餐。"
    if int(chosen["credits"]) < 1:
        return None, "", "这个套餐没有额度。"
    labels = dict(PAY_CHANNELS)
    if chosen["price_cents"] == 0:
        return chosen, "免费领取", ""
    if channel not in labels:
        return None, "", "请选择支付方式。"
    return chosen, labels[channel], ""


def _expire_grants(conn, user_id):
    """Drop leftover credits whose package time has ended."""
    now = now_text()
    rows = conn.execute(
        """
        SELECT id, credits_left FROM grants
        WHERE user_id = ? AND credits_left > 0 AND expires_at <= ?
        """,
        (user_id, now),
    ).fetchall()
    dropped = sum(int(row["credits_left"]) for row in rows)
    if not dropped:
        return 0
    conn.execute(
        "UPDATE grants SET credits_left = 0 WHERE user_id = ? AND credits_left > 0 AND expires_at <= ?",
        (user_id, now),
    )
    conn.execute(
        "UPDATE users SET balance = CASE WHEN balance > ? THEN balance - ? ELSE 0 END WHERE id = ?",
        (dropped, dropped, user_id),
    )
    conn.execute(
        "INSERT INTO ledger (user_id, kind, credits, note, created_at) VALUES (?, 'expire', ?, '套餐到期', ?)",
        (user_id, -dropped, now),
    )
    return dropped


def _grant_rows(conn, user_id, remaining_only):
    _expire_grants(conn, user_id)
    where = "AND credits_left > 0" if remaining_only else ""
    rows = conn.execute(
        """
        SELECT id, name, credits_left, expires_at FROM grants
        WHERE user_id = ? AND expires_at > ? %s
        ORDER BY expires_at, id
        """
        % where,
        (user_id, now_text()),
    ).fetchall()
    return [dict(row) for row in rows]


def active_grants(user_id):
    with connect() as conn:
        return _grant_rows(conn, user_id, True)


def open_grants(user_id):
    """Packages whose time has not ended, including ones whose credits are already used up."""
    with connect() as conn:
        return _grant_rows(conn, user_id, False)


def _credit_order(conn, row, label, now):
    _expire_grants(conn, row["user_id"])
    chosen = package_by_name(row["name"])
    expires = ""
    if chosen is not None:
        expires = expires_text(now, chosen["amount"], chosen["unit"])
        conn.execute(
            """
            INSERT INTO grants (user_id, name, credits_left, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (row["user_id"], row["name"], row["credits"], expires, now),
        )
    note = "%s %s" % (label, row["name"])
    if expires:
        note += "，至 %s" % expires
    conn.execute(
        "UPDATE users SET balance = balance + ? WHERE id = ?",
        (row["credits"], row["user_id"]),
    )
    conn.execute(
        "INSERT INTO ledger (user_id, kind, credits, note, created_at) VALUES (?, 'purchase', ?, ?, ?)",
        (row["user_id"], row["credits"], note, now),
    )
    return conn.execute("SELECT balance FROM users WHERE id = ?", (row["user_id"],)).fetchone()["balance"]


def _order_expired(row):
    if row["status"] != "pending":
        return False
    try:
        created = time.mktime(time.strptime(row["created_at"], "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return True
    return time.time() - created > _ORDER_SECONDS


def purchase(user_id, name, channel):
    """Add a free package immediately. Paid packages use begin_order and settle_order."""
    chosen, label, error = _chosen_package(name, channel)
    if error or chosen is None:
        return None, error or "没有这个套餐。"
    if chosen["price_cents"] != 0:
        return None, "请使用扫码支付。"
    now = now_text()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO orders (user_id, name, price_cents, credits, channel, status, created_at, paid_at)
            VALUES (?, ?, ?, ?, 'free', 'paid', ?, ?)
            """,
            (user_id, chosen["name"], chosen["price_cents"], chosen["credits"], now, now),
        )
        row = {"user_id": user_id, "credits": chosen["credits"], "name": chosen["name"]}
        balance = _credit_order(conn, row, label, now)
    return balance, ""


def begin_order(user_id, name, channel):
    """Open a pending order. The phone page settles it after the QR is scanned."""
    chosen, label, error = _chosen_package(name, channel)
    if error or chosen is None:
        return None, error or "没有这个套餐。"
    if chosen["price_cents"] == 0:
        return None, "免费套餐不用扫码。"
    token = secrets.token_urlsafe(18)
    now = now_text()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO orders (user_id, name, price_cents, credits, channel, status, created_at, paid_at, token)
            VALUES (?, ?, ?, ?, ?, 'pending', ?, NULL, ?)
            """,
            (user_id, chosen["name"], chosen["price_cents"], chosen["credits"], channel, now, token),
        )
    return {
        "token": token,
        "name": chosen["name"],
        "price_cents": chosen["price_cents"],
        "credits": chosen["credits"],
        "channel": channel,
        "label": label,
        "period": chosen["period"],
        "status": "pending",
    }, ""


def begin_topup(user_id, grant_id, credits, channel):
    """Add credits to an unexpired package. The expiry stays the same."""
    labels = dict(PAY_CHANNELS)
    if channel not in labels:
        return None, "请选择支付方式。"
    try:
        credits = int(credits)
        grant_id = int(grant_id)
    except (TypeError, ValueError):
        return None, "请填写要购买的额度个数。"
    if credits < 1 or credits > 1000000:
        return None, "个数要在 1 到 1000000 之间。"
    token = secrets.token_urlsafe(18)
    now = now_text()
    with connect() as conn:
        _expire_grants(conn, user_id)
        grant = conn.execute(
            "SELECT id, name, expires_at FROM grants WHERE id = ? AND user_id = ? AND expires_at > ?",
            (grant_id, user_id, now),
        ).fetchone()
        if grant is None:
            return None, "没有未到期的套餐，请先升级或购买套餐。"
        price = topup_price_cents(grant["name"], credits)
        conn.execute(
            """
            INSERT INTO orders (
                user_id, name, price_cents, credits, channel, status, created_at, paid_at, token, grant_id
            ) VALUES (?, '加购', ?, ?, ?, 'pending', ?, NULL, ?, ?)
            """,
            (user_id, price, credits, channel, now, token, grant["id"]),
        )
        expires_at = grant["expires_at"]
        saved_id = grant["id"]
    return {
        "token": token,
        "name": "加购",
        "price_cents": price,
        "credits": credits,
        "channel": channel,
        "label": labels[channel],
        "period": "至 %s，不延长" % expires_at,
        "grant_id": saved_id,
        "status": "pending",
    }, ""


def _mark_expired(conn, row):
    if row["status"] == "pending" and _order_expired(row):
        conn.execute(
            "UPDATE orders SET status = 'expired' WHERE id = ? AND status = 'pending'",
            (row["id"],),
        )
        data = dict(row)
        data["status"] = "expired"
        return data
    return dict(row)


def order_by_token(token, user_id=None):
    if not token:
        return None
    with connect() as conn:
        row = conn.execute("SELECT * FROM orders WHERE token = ?", (token,)).fetchone()
        if row is None:
            return None
        if user_id is not None and int(row["user_id"]) != int(user_id):
            return None
        return _mark_expired(conn, row)


def settle_order(token):
    """Mark a pending order paid and add credits. Repeating a paid order does not add again."""
    if not token:
        return None, "没有这笔订单。"
    labels = dict(PAY_CHANNELS)
    with connect() as conn:
        row = conn.execute("SELECT * FROM orders WHERE token = ?", (token,)).fetchone()
        if row is None:
            return None, "没有这笔订单。"
        if row["status"] == "paid":
            balance = conn.execute("SELECT balance FROM users WHERE id = ?", (row["user_id"],)).fetchone()["balance"]
            data = dict(row)
            data["balance"] = balance
            return data, ""
        if row["status"] != "pending" or _order_expired(row):
            _mark_expired(conn, row)
            return None, "二维码已过期，请重新下单。"
        now = now_text()
        label = labels.get(row["channel"], row["channel"])
        grant_id = row["grant_id"] if "grant_id" in row.keys() else None
        grant = None
        if grant_id:
            grant = conn.execute(
                "SELECT id, expires_at FROM grants WHERE id = ? AND user_id = ?",
                (grant_id, row["user_id"]),
            ).fetchone()
            if grant is None or grant["expires_at"] <= now:
                conn.execute(
                    "UPDATE orders SET status = 'expired' WHERE id = ? AND status = 'pending'",
                    (row["id"],),
                )
                return None, "套餐已到期，加购没有到账。"
        updated = conn.execute(
            "UPDATE orders SET status = 'paid', paid_at = ? WHERE id = ? AND status = 'pending'",
            (now, row["id"]),
        )
        if updated.rowcount != 1:
            return None, "这笔订单已经处理过。"
        if grant is not None:
            conn.execute(
                "UPDATE grants SET credits_left = credits_left + ? WHERE id = ?",
                (row["credits"], grant["id"]),
            )
            conn.execute(
                "UPDATE users SET balance = balance + ? WHERE id = ?",
                (row["credits"], row["user_id"]),
            )
            conn.execute(
                "INSERT INTO ledger (user_id, kind, credits, note, created_at) VALUES (?, 'purchase', ?, ?, ?)",
                (row["user_id"], row["credits"], "%s 加购 %d，至 %s" % (label, row["credits"], grant["expires_at"]), now),
            )
            balance = conn.execute("SELECT balance FROM users WHERE id = ?", (row["user_id"],)).fetchone()["balance"]
        else:
            balance = _credit_order(conn, row, label, now)
        data = dict(row)
        data["status"] = "paid"
        data["paid_at"] = now
        data["balance"] = balance
        return data, ""


def ledger_page(user_id, page, page_size=20):
    """One page of a user's ledger, newest first. Returns items, total, page, pages."""
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 1
    page = max(1, page)
    page_size = max(1, int(page_size or 20))
    with connect() as conn:
        total = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM ledger WHERE user_id = ?",
                (user_id,),
            ).fetchone()["n"]
        )
        pages = max(1, (total + page_size - 1) // page_size) if total else 1
        if page > pages:
            page = pages
        rows = conn.execute(
            """
            SELECT kind, credits, note, created_at FROM ledger
            WHERE user_id = ? ORDER BY id DESC LIMIT ? OFFSET ?
            """,
            (user_id, page_size, (page - 1) * page_size),
        ).fetchall()
    return [dict(row) for row in rows], total, page, pages


def spend(user_id, credits, note):
    credits = max(1, int(credits))
    with connect() as conn:
        _expire_grants(conn, user_id)
        row = conn.execute("SELECT balance FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None or row["balance"] < 1:
            return 0
        taken = min(credits, row["balance"])
        left = taken
        grants = conn.execute(
            """
            SELECT id, credits_left FROM grants
            WHERE user_id = ? AND credits_left > 0
            ORDER BY expires_at, id
            """,
            (user_id,),
        ).fetchall()
        for grant in grants:
            if left <= 0:
                break
            use = min(int(grant["credits_left"]), left)
            conn.execute(
                "UPDATE grants SET credits_left = credits_left - ? WHERE id = ?",
                (use, grant["id"]),
            )
            left -= use
        conn.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (taken, user_id))
        conn.execute(
            "INSERT INTO ledger (user_id, kind, credits, note, created_at) VALUES (?, 'usage', ?, ?, ?)",
            (user_id, -taken, note, now_text()),
        )
        return taken


def note_key_spend(key_id, credits):
    """Add the credits this key just served. Earlier chats were not tagged to a key."""
    credits = int(credits or 0)
    if credits <= 0 or not key_id:
        return
    with connect() as conn:
        conn.execute(
            "UPDATE api_keys SET spent_credits = COALESCE(spent_credits, 0) + ? WHERE id = ?",
            (credits, int(key_id)),
        )


def has_credit(user_id):
    user = user_by_id(user_id)
    return user is not None and user["balance"] >= 1


_KEY_LEASE_SECONDS = 30 * 60
_MODEL_ONLINE_SECONDS = 5 * 60
_SERVICE_ONLINE_SECONDS = 30


def add_key(secret, label, expires_at=0):
    secret = str(secret or "").strip()
    label = str(label or "").strip() or "未命名"
    if len(secret) < 8:
        return None
    with connect() as conn:
        try:
            conn.execute(
                """
                INSERT INTO api_keys (secret, label, status, inflight, checked_out_at, last_used, expires_at, holder_id)
                VALUES (?, ?, 'active', 0, 0, 0, ?, 0)
                """,
                (secret, label, float(expires_at or 0)),
            )
        except sqlite3.IntegrityError:
            return False
    return True


def seed_keys_from_env():
    found = []
    single = os.environ.get("CURSOR_API_KEY", "")
    if single.strip():
        found.append(single.strip())
    extra = os.environ.get("CURSOR_API_KEYS", "")
    for part in extra.replace(";", "\n").replace(",", "\n").splitlines():
        if part.strip():
            found.append(part.strip())
    for secret in found:
        add_key(secret, "环境变量")


def release_all_keys():
    with connect() as conn:
        conn.execute(
            "UPDATE api_keys SET inflight = 0, checked_out_at = 0, holder_id = 0 WHERE inflight = 1"
        )


def active_key_count():
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM api_keys WHERE status = 'active'"
        ).fetchone()
    return int(row["n"])


def list_keys():
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, secret, label, status, inflight, last_used, expires_at, holder_id, spent_credits
            FROM api_keys ORDER BY id
            """
        ).fetchall()
    items = []
    for row in rows:
        secret = row["secret"]
        tail = secret[-4:] if len(secret) >= 4 else "****"
        items.append(
            {
                "id": row["id"],
                "label": row["label"],
                "status": row["status"],
                "inflight": row["inflight"],
                "last_used": row["last_used"],
                "expires_at": row["expires_at"],
                "holder_id": row["holder_id"],
                "spent_credits": int(row["spent_credits"] or 0),
                "tail": tail,
            }
        )
    return items


def set_key_status(key_id, status):
    if status not in ("active", "disabled"):
        return False
    with connect() as conn:
        cur = conn.execute("UPDATE api_keys SET status = ? WHERE id = ?", (status, int(key_id)))
    return cur.rowcount == 1


def touch_model_use(user_id):
    """Remember that this account just called the model."""
    with connect() as conn:
        conn.execute(
            "UPDATE users SET last_model_at = ? WHERE id = ?",
            (time.time(), user_id),
        )


def model_online_count():
    """Users who called the model in the last few minutes. Web login does not count."""
    with connect() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS n FROM users
            WHERE last_model_at >= ?
              AND cancelled_at IS NULL
              AND COALESCE(username, former_username, '') != 'admin'
            """,
            (time.time() - _MODEL_ONLINE_SECONDS,),
        ).fetchone()
    return int(row["n"])


def touch_service(user_id):
    """Tray reported that its service is started, even if nobody is asking."""
    with connect() as conn:
        conn.execute(
            "UPDATE users SET last_service_at = ? WHERE id = ?",
            (time.time(), user_id),
        )


def clear_service(user_id):
    with connect() as conn:
        conn.execute("UPDATE users SET last_service_at = 0 WHERE id = ?", (user_id,))


def service_started_count():
    """Users whose tray service is started. Idle trays count. Web login does not."""
    with connect() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS n FROM users
            WHERE last_service_at >= ?
              AND cancelled_at IS NULL
              AND COALESCE(username, former_username, '') != 'admin'
            """,
            (time.time() - _SERVICE_ONLINE_SECONDS,),
        ).fetchone()
    return int(row["n"])


def checkout_key(user_id=0):
    """Take one free key. None means the pool is empty or every key is busy."""
    now = time.time()
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            UPDATE api_keys
            SET inflight = 0, checked_out_at = 0, holder_id = 0
            WHERE inflight = 1 AND checked_out_at < ?
            """,
            (now - _KEY_LEASE_SECONDS,),
        )
        row = conn.execute(
            """
            SELECT id, secret FROM api_keys
            WHERE status = 'active' AND inflight = 0 AND (expires_at = 0 OR expires_at > ?)
            ORDER BY last_used, id
            LIMIT 1
            """,
            (now,),
        ).fetchone()
        if row is None:
            conn.execute("COMMIT")
            return None
        cur = conn.execute(
            """
            UPDATE api_keys
            SET inflight = 1, checked_out_at = ?, last_used = ?, holder_id = ?
            WHERE id = ? AND inflight = 0
            """,
            (now, now, int(user_id or 0), row["id"]),
        )
        conn.execute("COMMIT")
        if cur.rowcount != 1:
            return None
        return {"id": row["id"], "secret": row["secret"]}
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def peek_key_secret():
    """Return one active key without taking it out of the pool."""
    with connect() as conn:
        row = conn.execute(
            """
            SELECT secret FROM api_keys
            WHERE status = 'active' AND (expires_at = 0 OR expires_at > ?)
            ORDER BY id LIMIT 1
            """,
            (time.time(),),
        ).fetchone()
    if row is None:
        return ""
    return row["secret"]


def checkin_key(key_id):
    if not key_id:
        return
    with connect() as conn:
        conn.execute(
            "UPDATE api_keys SET inflight = 0, checked_out_at = 0, holder_id = 0 WHERE id = ?",
            (int(key_id),),
        )


def _clock(value):
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return "—"
    if number <= 0:
        return "—"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(number))


def _page_bounds(page, total, page_size=20):
    try:
        number = int(page)
    except (TypeError, ValueError):
        number = 1
    number = max(1, number)
    size = max(1, int(page_size or 20))
    pages = max(1, (total + size - 1) // size) if total else 1
    if number > pages:
        number = pages
    return number, pages, (number - 1) * size, size


def admin_login_page(page, page_size=20):
    """One page of sign-ins, newest first."""
    with connect() as conn:
        total = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM sessions JOIN users ON users.id = sessions.user_id"
            ).fetchone()["n"]
        )
        number, pages, offset, size = _page_bounds(page, total, page_size)
        rows = conn.execute(
            """
            SELECT sessions.created_at, COALESCE(users.username, '') AS username, users.email
            FROM sessions JOIN users ON users.id = sessions.user_id
            ORDER BY sessions.rowid DESC LIMIT ? OFFSET ?
            """,
            (size, offset),
        ).fetchall()
    return [dict(row) for row in rows], total, number, pages


def admin_user_page(page, page_size=20):
    """One page of accounts and balances, newest first. Admin is omitted."""
    with connect() as conn:
        total = int(
            conn.execute(
                """
                SELECT COUNT(*) AS n FROM users
                WHERE COALESCE(username, former_username, '') != 'admin'
                """
            ).fetchone()["n"]
        )
        number, pages, offset, size = _page_bounds(page, total, page_size)
        rows = conn.execute(
            """
            SELECT COALESCE(username, former_username, '') AS username,
                   CASE WHEN cancelled_at IS NOT NULL THEN COALESCE(former_email, email, '') ELSE COALESCE(email, '') END AS email,
                   balance, created_at, cancelled_at,
                   COALESCE((
                       SELECT SUM(price_cents) FROM orders
                       WHERE orders.user_id = users.id AND orders.status = 'paid'
                   ), 0) AS paid_cents,
                   COALESCE((
                       SELECT SUM(-credits) FROM ledger
                       WHERE ledger.user_id = users.id AND ledger.kind = 'usage'
                   ), 0) AS used_credits
            FROM users
            WHERE COALESCE(username, former_username, '') != 'admin'
            ORDER BY id DESC LIMIT ? OFFSET ?
            """,
            (size, offset),
        ).fetchall()
    return [dict(row) for row in rows], total, number, pages


def admin_payment_page(page, page_size=20):
    """One page of purchases and grants, newest first."""
    with connect() as conn:
        total = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM ledger WHERE kind IN ('purchase', 'grant')"
            ).fetchone()["n"]
        )
        number, pages, offset, size = _page_bounds(page, total, page_size)
        rows = conn.execute(
            """
            SELECT ledger.created_at, ledger.kind, ledger.credits, ledger.note,
                   COALESCE(users.username, users.former_username, '') AS username
            FROM ledger JOIN users ON users.id = ledger.user_id
            WHERE ledger.kind IN ('purchase', 'grant')
            ORDER BY ledger.id DESC LIMIT ? OFFSET ?
            """,
            (size, offset),
        ).fetchall()
    return [dict(row) for row in rows], total, number, pages


def admin_overview():
    """Signup, balance, recharge totals, and key assignment for the admin page."""
    with connect() as conn:
        due = conn.execute(
            "SELECT DISTINCT user_id FROM grants WHERE credits_left > 0 AND expires_at <= ?",
            (now_text(),),
        ).fetchall()
        for row in due:
            _expire_grants(conn, row["user_id"])
    today = time.strftime("%Y-%m-%d")
    now = time.time()
    with connect() as conn:
        totals = conn.execute(
            """
            SELECT COUNT(*) AS n, COALESCE(SUM(balance), 0) AS balance
            FROM users
            WHERE COALESCE(username, former_username, '') != 'admin'
            """
        ).fetchone()
        keys = conn.execute(
            """
            SELECT api_keys.label, api_keys.secret, api_keys.status, api_keys.inflight,
                   api_keys.checked_out_at, api_keys.expires_at, api_keys.spent_credits,
                   COALESCE(users.username, '') AS holder
            FROM api_keys
            LEFT JOIN users ON users.id = api_keys.holder_id AND api_keys.holder_id != 0
            ORDER BY api_keys.id
            """
        ).fetchall()
        registered_today = conn.execute(
            """
            SELECT COUNT(*) AS n FROM users
            WHERE created_at >= ? AND COALESCE(username, '') != 'admin'
            """,
            (today,),
        ).fetchone()["n"]
        logins_today = conn.execute(
            "SELECT COUNT(*) AS n FROM sessions WHERE created_at >= ?",
            (today,),
        ).fetchone()["n"]
        paid = conn.execute(
            """
            SELECT COALESCE(SUM(orders.price_cents), 0) AS n
            FROM orders JOIN users ON users.id = orders.user_id
            WHERE orders.status = 'paid'
              AND COALESCE(users.username, users.former_username, '') != 'admin'
            """
        ).fetchone()["n"]
        spent = conn.execute(
            """
            SELECT COALESCE(SUM(-ledger.credits), 0) AS n
            FROM ledger JOIN users ON users.id = ledger.user_id
            WHERE ledger.kind = 'usage'
              AND COALESCE(users.username, users.former_username, '') != 'admin'
            """
        ).fetchone()["n"]
    key_rows = []
    for row in keys:
        expires_at = float(row["expires_at"] or 0)
        busy = int(row["inflight"] or 0) == 1
        if row["status"] != "active":
            state = "已停用"
        elif expires_at and expires_at <= now:
            state = "已到期"
        elif busy:
            state = "使用中"
        else:
            state = "空闲"
        secret = row["secret"] or ""
        key_rows.append(
            {
                "label": row["label"],
                "tail": secret[-4:] if len(secret) >= 4 else "****",
                "state": state,
                "holder": row["holder"] if busy and row["holder"] else "",
                "lease": _clock(float(row["checked_out_at"] or 0) + _KEY_LEASE_SECONDS) if busy else "",
                "expires": "长期" if expires_at <= 0 else _clock(expires_at),
                "spent_credits": int(row["spent_credits"] or 0),
            }
        )
    return {
        "user_count": int(totals["n"]),
        "registered_today": int(registered_today),
        "logins_today": int(logins_today),
        "balance_total": int(totals["balance"]),
        "paid_cents": int(paid),
        "spent_credits": int(spent),
        "model_online": model_online_count(),
        "service_started": service_started_count(),
        "keys": key_rows,
    }
