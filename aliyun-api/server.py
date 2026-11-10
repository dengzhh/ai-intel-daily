#!/usr/bin/env python3
"""AI 情报站 · 阿里云 API 后端示例（零第三方依赖）。

仅用 Python 标准库实现，可直接 scp 到阿里云 ECS 用 python3 运行。
设计目标：给 WorkBuddy 静态站提供「注册 / 登录 / 查询 / 收藏」四个能力。
静态站本身无法处理写请求，所以注册这类接口必须放在独立的 HTTP 服务上。

=== 架构位置 ===
    浏览器(访问 WorkBuddy https 页面)
      │  fetch https://api.你的域名/api/xxx   ← 由浏览器直连，不经过 WorkBuddy 网关
      ▼
    nginx :443 (TLS 终止 + CORS 头，见 nginx.conf.example)
      │  proxy_pass http://127.0.0.1:8080
      ▼
    本服务 (只监听 127.0.0.1:8080，不直接暴露公网)
      │
      ▼
    SQLite (data.db，单文件，随项目目录走)

=== 快速开始（本地自测） ===
    AI_INTEL_SECRET=dev-only-secret python3 server.py --port 8080
    python3 selftest.py                       # 另一个终端，跑完自动退出

=== 生产部署（阿里云 ECS） ===
    1. 域名解析到 ECS 公网 IP；大陆地域需完成 ICP 备案
    2. 安全组放行 443；用 certbot 或阿里云免费证书签好 HTTPS
    3. 把 nginx.conf.example 拷到 /etc/nginx/conf.d/ 并改域名、证书路径
    4. 用 ai-intel-api.service 托管本服务（systemd）
    5. 在前端 api-client.js 顶部把 API_BASE 改成 https://api.你的域名

=== 环境变量 ===
    AI_INTEL_SECRET           必填（生产）。HMAC 签发 token 的密钥，泄露等于所有人可伪造身份
    AI_INTEL_DB               SQLite 路径，默认 ./data.db
    AI_INTEL_PORT             监听端口，默认 8080
    AI_INTEL_HOST             监听地址，默认 127.0.0.1（切勿直接改 0.0.0.0 裸奔）
    AI_INTEL_ALLOWED_ORIGINS  额外允许的 Origin，逗号分隔；默认已内置 WorkBuddy 站点域名
    AI_INTEL_TOKEN_TTL        token 有效期秒数，默认 7 天

=== 安全说明（重要） ===
    WorkBuddy 的 ?sharecode= 只保护它自己的网关，浏览器发往本服务的请求
    不带 sharecode、也不受它保护。因此鉴权完全由本服务负责：
      - 所有写接口和 /api/me 都要求 Authorization: Bearer <token>
      - token 用 HMAC-SHA256 签名，带过期时间
      - 密码 PBKDF2-HMAC-SHA256 + 每用户独立 salt，绝不存明文
      - 注册/登录按 IP 做滑动窗口限流
      - CORS 严格白名单，非白名单 Origin 不返回 Access-Control-Allow-Origin
      - SQL 全部参数化；请求体有大小上限；错误不回传堆栈
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

# ---------------------------------------------------------------- 配置 ----

DEFAULT_ORIGINS = (
    "https://ai-intel-daily-55439.app.workbuddy.host",
    "https://dengzhh.github.io",          # GitHub Pages 同源通道
)

SECRET = os.environ.get("AI_INTEL_SECRET", "").encode("utf-8")
DB_PATH = os.environ.get("AI_INTEL_DB", "data.db")
PORT = int(os.environ.get("AI_INTEL_PORT", "8080"))
HOST = os.environ.get("AI_INTEL_HOST", "127.0.0.1")
TOKEN_TTL = int(os.environ.get("AI_INTEL_TOKEN_TTL", str(7 * 24 * 3600)))
ALLOWED_ORIGINS = set(DEFAULT_ORIGINS) | {
    o.strip().rstrip("/")
    for o in os.environ.get("AI_INTEL_ALLOWED_ORIGINS", "").split(",")
    if o.strip()
}

MAX_BODY = 16 * 1024          # 请求体上限 16 KB
PBKDF2_ROUNDS = 120_000       # 密码派生轮数
RATE_WINDOW = 60.0            # 限流窗口 60 秒
RATE_LIMITS = {"/api/register": 5, "/api/login": 10}   # 每 IP 每窗口次数

USERNAME_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fa5]{2,32}$")
_rate: dict[str, list[float]] = {}


# ---------------------------------------------------------------- 工具 ----

def b64e(raw: bytes) -> str:
    """URL 安全的 base64，去掉填充。"""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def b64d(text: str) -> bytes:
    """还原 URL 安全 base64，自动补回填充。"""
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def now() -> float:
    return time.time()


def json_bytes(obj: dict) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def hash_password(password: str, salt: bytes) -> str:
    """PBKDF2-HMAC-SHA256 派生，返回 hex。"""
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS).hex()


def make_token(user_id: int, username: str) -> str:
    """签发无状态 token：base64(payload).base64(hmac)。"""
    payload = json_bytes({
        "uid": user_id,
        "sub": username,
        "exp": int(now()) + TOKEN_TTL,
        "nonce": secrets.token_hex(4),
    })
    sig = hmac.new(SECRET, payload, hashlib.sha256).digest()
    return b64e(payload) + "." + b64e(sig)


def verify_token(token: str) -> dict | None:
    """校验签名与过期时间，失败一律返回 None（不区分原因，避免信息泄露）。"""
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        payload = b64d(payload_b64)
        expected = hmac.new(SECRET, payload, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, b64d(sig_b64)):
            return None
        data = json.loads(payload)
        if not isinstance(data, dict) or int(data.get("exp", 0)) < now():
            return None
        return data
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def rate_ok(ip: str, path: str) -> bool:
    """滑动窗口限流；只在注册/登录上启用，避免影响读接口。"""
    limit = RATE_LIMITS.get(path)
    if not limit:
        return True
    bucket = _rate.setdefault(ip + path, [])
    cutoff = now() - RATE_WINDOW
    bucket[:] = [t for t in bucket if t > cutoff]
    if len(bucket) >= limit:
        return False
    bucket.append(now())
    return True


def db() -> sqlite3.Connection:
    """每次请求独立连接；WAL 让读写并发更稳。"""
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    with db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                username   TEXT NOT NULL UNIQUE COLLATE NOCASE,
                salt       TEXT NOT NULL,
                pwd_hash   TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bookmarks (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                kind       TEXT NOT NULL DEFAULT 'news',
                item_url   TEXT NOT NULL,
                title      TEXT NOT NULL,
                source     TEXT,
                item_date  TEXT,
                created_at REAL NOT NULL,
                UNIQUE(user_id, item_url)
            );
            CREATE INDEX IF NOT EXISTS idx_bookmarks_user ON bookmarks(user_id, created_at DESC);
        """)


def public_user(row: sqlite3.Row) -> dict:
    """只回传可公开字段，绝不带 salt / pwd_hash。"""
    return {"id": row["id"], "username": row["username"], "created_at": row["created_at"]}


# ---------------------------------------------------------------- 路由 ----

class Handler(BaseHTTPRequestHandler):
    server_version = "AiIntelAPI/1.0"
    protocol_version = "HTTP/1.1"

    # 静默默认访问日志，避免 systemd 日志被刷屏；错误仍走 log_error
    def log_message(self, fmt: str, *args) -> None:
        pass

    # ---- 响应辅助 ----

    def _cors(self, origin: str | None) -> dict[str, str]:
        """非白名单 Origin 不给任何 CORS 头，浏览器会自行拦截。"""
        if not origin or origin.rstrip("/") not in ALLOWED_ORIGINS:
            return {}
        return {
            "Access-Control-Allow-Origin": origin.rstrip("/"),
            "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, Authorization",
            "Access-Control-Max-Age": "600",
            "Vary": "Origin",
        }

    def _send(self, status: int, obj: dict, origin: str | None = None,
              extra: dict[str, str] | None = None) -> None:
        body = json_bytes(obj)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in self._cors(origin).items():
            self.send_header(k, v)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _ok(self, data: dict, origin: str | None = None, status: int = 200) -> None:
        self._send(status, {"ok": True, "data": data}, origin)

    def _fail(self, status: int, code: str, message: str,
              origin: str | None = None) -> None:
        self._send(status, {"ok": False, "error": code, "message": message}, origin)

    def _origin(self) -> str | None:
        return self.headers.get("Origin")

    def _body(self) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if length <= 0 or length > MAX_BODY:
            return None
        raw = self.rfile.read(length)
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return obj if isinstance(obj, dict) else None

    def _auth(self) -> dict | None:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return None
        return verify_token(header[7:].strip())

    # ---- CORS 预检 ----

    def do_OPTIONS(self) -> None:
        origin = self._origin()
        headers = self._cors(origin)
        self.send_response(204 if headers else 403)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---- 读接口 ----

    def do_GET(self) -> None:
        origin = self._origin()
        parsed = urlparse(self.path)
        path, query = parsed.path.rstrip("/") or "/", parse_qs(parsed.query)

        if path == "/api/health":
            self._ok({"status": "up", "time": now(), "origins": sorted(ALLOWED_ORIGINS)}, origin)
            return

        auth = self._auth()
        if auth is None:
            self._fail(401, "unauthorized", "需要 Bearer token", origin)
            return

        if path == "/api/me":
            with db() as conn:
                row = conn.execute("SELECT * FROM users WHERE id=?", (auth["uid"],)).fetchone()
            if row is None:
                self._fail(401, "unauthorized", "用户不存在", origin)
            else:
                self._ok({"user": public_user(row)}, origin)
            return

        if path == "/api/bookmarks":
            limit = min(max(int(query.get("limit", ["50"])[0]), 1), 200)
            with db() as conn:
                rows = conn.execute(
                    "SELECT id,kind,item_url,title,source,item_date,created_at "
                    "FROM bookmarks WHERE user_id=? ORDER BY created_at DESC LIMIT ?",
                    (auth["uid"], limit),
                ).fetchall()
            self._ok({"items": [dict(r) for r in rows], "count": len(rows)}, origin)
            return

        if path == "/api/query":
            """按关键词/日期检索自己收藏的情报，演示「查询信息」。"""
            keyword = (query.get("q", [""])[0] or "").strip()[:64]
            date = (query.get("date", [""])[0] or "").strip()[:10]
            sql = ("SELECT id,kind,item_url,title,source,item_date,created_at "
                   "FROM bookmarks WHERE user_id=?")
            params: list = [auth["uid"]]
            if keyword:
                sql += " AND (title LIKE ? OR source LIKE ?)"
                params += ["%" + keyword + "%", "%" + keyword + "%"]
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
                sql += " AND item_date=?"
                params.append(date)
            sql += " ORDER BY created_at DESC LIMIT 100"
            with db() as conn:
                rows = conn.execute(sql, params).fetchall()
            self._ok({"items": [dict(r) for r in rows], "count": len(rows),
                      "q": keyword, "date": date}, origin)
            return

        self._fail(404, "not_found", "接口不存在", origin)

    # ---- 写接口 ----

    def do_POST(self) -> None:
        origin = self._origin()
        path = (urlparse(self.path).path.rstrip("/") or "/")
        body = self._body()
        if body is None:
            self._fail(400, "bad_request", "请求体必须是 JSON 且不超过 16 KB", origin)
            return
        if not rate_ok(self.client_address[0], path):
            self._fail(429, "rate_limited", "操作过于频繁，请稍后再试", origin)
            return

        if path == "/api/register":
            username = str(body.get("username", "")).strip()
            password = str(body.get("password", ""))
            if not USERNAME_RE.fullmatch(username):
                self._fail(400, "bad_username", "用户名需 2-32 位中英文/数字/下划线/连字符", origin)
                return
            if len(password) < 8 or len(password) > 128:
                self._fail(400, "bad_password", "密码长度需在 8-128 之间", origin)
                return
            salt = secrets.token_bytes(16)
            try:
                with db() as conn:
                    cur = conn.execute(
                        "INSERT INTO users(username,salt,pwd_hash,created_at) VALUES(?,?,?,?)",
                        (username, salt.hex(), hash_password(password, salt), now()),
                    )
                    uid = cur.lastrowid
            except sqlite3.IntegrityError:
                self._fail(409, "username_taken", "用户名已被注册", origin)
                return
            self._ok({"user": {"id": uid, "username": username},
                      "token": make_token(uid, username)}, origin, 201)
            return

        if path == "/api/login":
            username = str(body.get("username", "")).strip()
            password = str(body.get("password", ""))
            with db() as conn:
                row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
            # 用户不存在时也做一次派生，减少用户名枚举的时间差
            salt = bytes.fromhex(row["salt"]) if row else b"\x00" * 16
            candidate = hash_password(password, salt)
            if row is None or not hmac.compare_digest(candidate, row["pwd_hash"]):
                self._fail(401, "bad_credentials", "用户名或密码错误", origin)
                return
            self._ok({"user": public_user(row),
                      "token": make_token(row["id"], row["username"])}, origin)
            return

        auth = self._auth()
        if auth is None:
            self._fail(401, "unauthorized", "需要 Bearer token", origin)
            return

        if path == "/api/bookmarks":
            url = str(body.get("item_url", "")).strip()[:512]
            title = str(body.get("title", "")).strip()[:300]
            if not url.startswith(("http://", "https://")) or not title:
                self._fail(400, "bad_request", "需要合法的 item_url 和 title", origin)
                return
            kind = str(body.get("kind", "news"))[:16]
            source = str(body.get("source", ""))[:64]
            date = str(body.get("item_date", ""))[:10]
            try:
                with db() as conn:
                    cur = conn.execute(
                        "INSERT INTO bookmarks(user_id,kind,item_url,title,source,item_date,created_at) "
                        "VALUES(?,?,?,?,?,?,?)",
                        (auth["uid"], kind, url, title, source, date, now()),
                    )
                    bid = cur.lastrowid
            except sqlite3.IntegrityError:
                self._fail(409, "duplicate", "该条目已收藏", origin)
                return
            self._ok({"id": bid}, origin, 201)
            return

        self._fail(404, "not_found", "接口不存在", origin)

    def do_DELETE(self) -> None:
        origin = self._origin()
        path = (urlparse(self.path).path.rstrip("/") or "/")
        auth = self._auth()
        if auth is None:
            self._fail(401, "unauthorized", "需要 Bearer token", origin)
            return
        if path != "/api/bookmarks":
            self._fail(404, "not_found", "接口不存在", origin)
            return
        try:
            bid = int(parse_qs(urlparse(self.path).query).get("id", [""])[0])
        except ValueError:
            self._fail(400, "bad_request", "需要整数 id", origin)
            return
        with db() as conn:
            cur = conn.execute("DELETE FROM bookmarks WHERE id=? AND user_id=?",
                               (bid, auth["uid"]))
        self._ok({"deleted": cur.rowcount > 0}, origin)


def main() -> int:
    global SECRET, PORT
    parser = argparse.ArgumentParser(description="AI 情报站 API 后端")
    parser.add_argument("--port", type=int, default=PORT, help="监听端口，默认 8080")
    args = parser.parse_args()
    PORT = args.port

    if not SECRET:
        if os.environ.get("AI_INTEL_ALLOW_INSECURE") == "1":
            SECRET = secrets.token_bytes(32)
            print("[WARN] 未设置 AI_INTEL_SECRET，已生成临时密钥；重启后所有 token 失效（仅限本地自测）",
                  file=sys.stderr)
        else:
            print("启动失败：必须设置环境变量 AI_INTEL_SECRET（HMAC 签名密钥）。\n"
                  "  export AI_INTEL_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(32))')\n"
                  "本地自测可加 AI_INTEL_ALLOW_INSECURE=1 跳过。", file=sys.stderr)
            return 2

    init_db()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"AI 情报站 API 已启动：http://{HOST}:{PORT}  DB={DB_PATH}", flush=True)
    print(f"允许 Origin：{', '.join(sorted(ALLOWED_ORIGINS))}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
