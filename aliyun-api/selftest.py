#!/usr/bin/env python3
"""AI 情报站 API · 本地自测（单进程内启动服务，跑完自动退出，不常驻、不开窗口）。

用法：
    cd aliyun-api && python3 selftest.py

覆盖：健康检查 / CORS 预检白名单 / 注册 / 重复注册 / 弱密码 / 登录 / 错误密码 /
      鉴权 / 收藏增删改查 / 数据隔离与越权删除 / 伪造 token / 限流 / 无堆栈泄露。
用临时数据库和临时密钥，不碰生产 data.db；退出时清理自己创建的临时目录。
"""

from __future__ import annotations

import http.client
import importlib.util
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
TMP = tempfile.mkdtemp(prefix="aiintel-selftest-")

os.environ["AI_INTEL_SECRET"] = "selftest-secret-do-not-use-in-prod"
os.environ["AI_INTEL_DB"] = str(Path(TMP) / "test.db")
os.environ["AI_INTEL_HOST"] = "127.0.0.1"
os.environ["AI_INTEL_PORT"] = "0"
os.environ["AI_INTEL_ALLOWED_ORIGINS"] = "https://evil.example.com"  # 故意加一个，验证白名单可叠加

spec = importlib.util.spec_from_file_location("aiintel_server", HERE / "server.py")
server = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(server)

ORIGIN = "https://ai-intel-daily-55439.app.workbuddy.host"
server.init_db()
httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
PORT = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()

PASS, FAIL = [], []


def call_raw(method, path, origin=None):
    """返回原始头部列表 [(name, value), ...]，专门用于检测重复头。

    call() 用字典压缩头部，重复的 Access-Control-Allow-Origin 会被静默覆盖，
    测不出「nginx 和后端都发 ACAO」这类问题，所以这里单独保留完整列表。
    """
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    headers = {}
    if origin:
        headers["Origin"] = origin
    conn.request(method, quote(path, safe="/?&=%:+.,~_-*@$;()!"), headers=headers)
    res = conn.getresponse()
    res.read()
    pairs = res.getheaders()
    conn.close()
    return res.status, pairs


def acao_count(pairs):
    """数出响应里 Access-Control-Allow-Origin 出现了几次。"""
    return [v for k, v in pairs if k.lower() == "access-control-allow-origin"]


def call(method, path, body=None, origin=None, token=None, raw=None):
    """发起一次请求。

    path 统一做 URL 编码：http.client 要求请求行是纯 ASCII，中文关键词、空格、
    单引号直接拼进去会抛 UnicodeEncodeError 或让服务端报 Bad request syntax。
    raw 不为 None 时把它当原始请求体发送，用于验证「非 JSON 请求体」分支。
    """
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = origin
    if token:
        headers["Authorization"] = "Bearer " + token
    if raw is not None:
        payload = raw.encode("utf-8")
    elif body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    else:
        payload = None
    safe = "/?&=%:+.,~_-*@$;()!"   # 保留 % 避免二次编码；其余交给 quote
    conn.request(method, quote(path, safe=safe), body=payload, headers=headers)
    res = conn.getresponse()
    resp_body = res.read()
    hdr = {k.lower(): v for k, v in res.getheaders()}
    conn.close()
    try:
        data = json.loads(resp_body)
    except (ValueError, UnicodeDecodeError):
        data = {"_raw": resp_body.decode("utf-8", "replace")[:200]}
    return res.status, hdr, data


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  → " + str(detail)[:160]) if detail and not cond else ""))


def main() -> int:
    print(f"自测服务 127.0.0.1:{PORT}  临时库 {os.environ['AI_INTEL_DB']}\n")

    # --- 健康检查 ---
    s, _, d = call("GET", "/api/health")
    check("GET /api/health → 200 且 up", s == 200 and d["data"]["status"] == "up", (s, d))

    # --- CORS 预检 ---
    s, h, _ = call("OPTIONS", "/api/register", origin=ORIGIN)
    check("预检：白名单 Origin → 204 + ACAO", s == 204 and h.get("access-control-allow-origin") == ORIGIN, (s, h))
    check("预检：带 Allow-Methods / Allow-Headers",
          "DELETE" in h.get("access-control-allow-methods", "") and
          "Authorization" in h.get("access-control-allow-headers", ""), h)
    s2, h2, _ = call("OPTIONS", "/api/register", origin="https://not-allowed.example")
    check("预检：非白名单 Origin → 403 且无 ACAO",
          s2 == 403 and not h2.get("access-control-allow-origin"), (s2, h2))
    s3, h3, _ = call("OPTIONS", "/api/register", origin="https://evil.example.com")
    check("预检：环境变量追加的 Origin 生效", s3 == 204, (s3, h3))

    # --- CORS 头不能重复（nginx 若也 add_header，浏览器会拒绝整个响应） ---
    s4, pairs = call_raw("OPTIONS", "/api/register", ORIGIN)
    check("预检：ACAO 恰好 1 个（与 nginx 不叠加）",
          s4 == 204 and acao_count(pairs) == [ORIGIN], (s4, acao_count(pairs)))
    s5, pairs = call_raw("GET", "/api/health", ORIGIN)
    check("业务响应：ACAO 恰好 1 个（无重复头）",
          s5 == 200 and acao_count(pairs) == [ORIGIN], (s5, acao_count(pairs)))
    # 注意：evil.example.com 在第 31 行被环境变量追加进白名单，这里不能用它，
    # 否则测的是「白名单内」而非「白名单外」。改用确实不在白名单的域名。
    s6, pairs = call_raw("GET", "/api/health", "https://not-allowed.example")
    check("业务响应：非白名单不发 ACAO",
          s6 == 200 and acao_count(pairs) == [], (s6, acao_count(pairs)))
    s7, pairs = call_raw("GET", "/api/health", ORIGIN + ".evil.com")
    check("后缀伪装域名不被放行（精确匹配）",
          s7 == 200 and acao_count(pairs) == [], (s7, acao_count(pairs)))

    # --- 注册 ---
    s, _, d = call("POST", "/api/register", {"username": "朝华", "password": "correct-horse-9"}, ORIGIN)
    check("注册中文用户名 → 201 + token + user",
          s == 201 and bool(d.get("data", {}).get("token")) and d["data"]["user"]["username"] == "朝华", (s, d))
    tok = d.get("data", {}).get("token", "")
    check("注册响应不含 salt / pwd_hash",
          "salt" not in json.dumps(d) and "pwd_hash" not in json.dumps(d), d)

    s, _, d = call("POST", "/api/register", {"username": "朝华", "password": "correct-horse-9"}, ORIGIN)
    check("重复用户名 → 409", s == 409 and d.get("error") == "username_taken", (s, d))
    s, _, d = call("POST", "/api/register", {"username": "ab", "password": "123"}, ORIGIN)
    check("弱密码 → 400", s == 400 and d.get("error") == "bad_password", (s, d))
    s, _, d = call("POST", "/api/register", {"username": "<script>", "password": "password9"}, ORIGIN)
    check("非法用户名 → 400", s == 400 and d.get("error") == "bad_username", (s, d))
    s, _, d = call("POST", "/api/register", origin=ORIGIN, raw="not-json{{{")
    check("请求体非 JSON → 400 bad_request 且不崩",
          s == 400 and d.get("error") == "bad_request", (s, d))

    # --- 登录与鉴权 ---
    s, _, d = call("POST", "/api/login", {"username": "朝华", "password": "correct-horse-9"}, ORIGIN)
    check("登录成功 → token", s == 200 and bool(d.get("data", {}).get("token")), (s, d))
    tok = d.get("data", {}).get("token", tok)
    s, _, d = call("POST", "/api/login", {"username": "朝华", "password": "wrong-password"}, ORIGIN)
    check("错误密码 → 401", s == 401 and d.get("error") == "bad_credentials", (s, d))
    s, _, d = call("POST", "/api/login", {"username": "不存在", "password": "whatever9"}, ORIGIN)
    check("不存在的用户 → 同样 401（防枚举）", s == 401 and d.get("error") == "bad_credentials", (s, d))

    s, _, d = call("GET", "/api/me")
    check("/api/me 无 token → 401", s == 401, (s, d))
    s, _, d = call("GET", "/api/me", token=tok)
    check("/api/me 带 token → 200", s == 200 and d["data"]["user"]["username"] == "朝华", (s, d))
    check("/api/me 不泄露密码字段",
          "salt" not in json.dumps(d) and "pwd_hash" not in json.dumps(d), d)
    s, _, d = call("GET", "/api/me", token=tok + "tampered")
    check("伪造 token → 401", s == 401, (s, d))

    # --- 收藏增删改查 ---
    item = {"item_url": "https://example.com/news/agent-swarms", "title": "AI agent swarms 实测",
            "source": "Hacker News", "item_date": "2026-11-10", "kind": "news"}
    s, _, d = call("POST", "/api/bookmarks", item, ORIGIN, tok)
    check("新增收藏 → 201", s == 201 and bool(d.get("data", {}).get("id")), (s, d))
    bid = d.get("data", {}).get("id")
    s, _, d = call("POST", "/api/bookmarks", item, ORIGIN, tok)
    check("重复收藏 → 409", s == 409 and d.get("error") == "duplicate", (s, d))
    s, _, d = call("POST", "/api/bookmarks", {"item_url": "javascript:alert(1)", "title": "x"}, ORIGIN, tok)
    check("非法 URL → 400", s == 400, (s, d))

    s, _, d = call("GET", "/api/bookmarks", token=tok)
    check("收藏列表 → 1 条", s == 200 and d["data"]["count"] == 1, (s, d))
    s, _, d = call("GET", "/api/query?q=agent", token=tok)
    check("按关键词查询 → 命中", s == 200 and d["data"]["count"] == 1, (s, d))
    s, _, d = call("GET", "/api/query?q=不存在的词", token=tok)
    check("中文关键词查询 → 不报错、count 0", s == 200 and d["data"]["count"] == 0, (s, d))
    s, _, d = call("GET", "/api/query?date=2026-11-10", token=tok)
    check("按日期查询 → 命中", s == 200 and d["data"]["count"] == 1, (s, d))
    s, _, d = call("GET", "/api/query?q=' OR 1=1 --", token=tok)
    check("SQL 注入串被当普通关键词（count 0）", s == 200 and d["data"]["count"] == 0, (s, d))

    # --- 数据隔离 / 越权：第二个用户既看不到、也删不掉第一个人的收藏 ---
    # 前面 5 次 /api/register（含失败请求）已把该 IP 的 60 秒配额用满；
    # 这里重置进程内计数做用例隔离，限流能力在后面单独、从零开始验证。
    server._rate.clear()
    s, _, d = call("POST", "/api/register", {"username": "other", "password": "password-9"}, ORIGIN)
    check("第二用户注册成功（越权测试前提）", s == 201, (s, d))
    tok2 = d.get("data", {}).get("token", "")
    s, _, d = call("GET", "/api/bookmarks", token=tok2)
    check("第二用户收藏列表为空（读隔离）", s == 200 and d["data"]["count"] == 0, (s, d))
    s, _, d = call("DELETE", "/api/bookmarks?id=" + str(bid), token=tok2)
    check("越权删除 → deleted:false（不报错、也删不掉）",
          s == 200 and d["data"]["deleted"] is False, (s, d))
    s, _, d = call("DELETE", "/api/bookmarks?id=" + str(bid), token=tok)
    check("本人删除 → deleted:true", s == 200 and d["data"]["deleted"] is True, (s, d))

    # --- 限流：从干净的计数开始独立验证（/api/login 上限 10 次/窗口） ---
    server._rate.clear()
    codes = []
    for i in range(12):
        s, _, _ = call("POST", "/api/login", {"username": "nobody", "password": "bad-pass-9"}, ORIGIN)
        codes.append(s)
    check("限流前 10 次仍是 401（未被误拦）", all(c == 401 for c in codes[:10]), codes[:10])
    check("登录限流：第 11 次起返回 429", codes[10:] == [429, 429], codes)

    # --- 错误不泄露堆栈 ---
    s, _, d = call("GET", "/api/does-not-exist", token=tok)
    check("未知接口 404 且响应为 JSON、无 Traceback",
          s == 404 and "Traceback" not in json.dumps(d), (s, d))

    httpd.shutdown()
    httpd.server_close()
    shutil.rmtree(TMP, ignore_errors=True)   # 只删本脚本刚创建的临时目录
    print(f"\n结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
    if FAIL:
        print("失败项：" + ", ".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
