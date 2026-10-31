#!/usr/bin/env python3
"""AI 情报站 · 工作台内一键发布到 WorkBuddy 在线站点。

为什么需要这个脚本：
  workbuddy_sites_deploy 这类站点托管工具在上传时会被宿主机安全防护拦截
  （decidedBy=ai，理由「本地目录上传至站点，构成外部数据传输」），
  在 agent 里无论怎么重试都拿不到放行。也就是说 agent 无法直接把目录推上去，
  但用户自己在 WorkBuddy 里点「发布」是允许的。

所以这里改成一个显式的人工点击动作：
  1. 本脚本先跑 publish_build.py，把最新数据整理成纯静态副本 ./ai-intel-public/
  2. 再检查产物完整性，打印一份发布清单（条数 / 文件 / 大小 / 指纹）
  3. 用户在 WorkBuddy 里对 ./ai-intel-public/ 执行发布，覆盖原有链接

发布副本目录保持不变（同一目录 = 覆盖同一个线上链接），历史分享地址继续有效。

用法:
    python deploy_workbuddy.py               # 构建 + 打印发布清单
    python deploy_workbuddy.py --keep-days 365
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PUBLIC_DIR = ROOT / "ai-intel-public"

# 线上链接（WorkBuddy 站点托管，需带 sharecode）
SITE_URL = "https://ai-intel-daily-55439.app.workbuddy.host/?sharecode=SUEJFSGSPY"


def run_build(keep_days: int) -> None:
    """调用 publish_build.py 生成发布副本。"""
    print("[1/3] 生成发布副本 ...")
    import subprocess

    proc = subprocess.run(
        [sys.executable, str(ROOT / "publish_build.py"), "--keep-days", str(keep_days)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        sys.stderr.write(f"[失败] publish_build.py 退出码 {proc.returncode}\n{proc.stdout}\n{proc.stderr}\n")
        raise SystemExit(proc.returncode)
    for line in proc.stdout.strip().splitlines():
        print(f"  {line}")


def verify() -> dict:
    """校验产物完整性，返回发布摘要。"""
    print("[2/3] 校验产物 ...")
    index = PUBLIC_DIR / "index.html"
    latest = PUBLIC_DIR / "data" / "latest.json"
    for path in (index, latest):
        if not path.exists():
            raise SystemExit(f"[失败] 产物缺失：{path}")

    data = json.loads(latest.read_text(encoding="utf-8"))
    news = data.get("news", [])
    github = data.get("github", {})
    counts = {key: len(github.get(key, [])) for key in ("three_day", "weekly", "monthly")}

    history = PUBLIC_DIR / "data" / "history" / "index.json"
    hist_count = 0
    if history.exists():
        try:
            hist_count = len(json.loads(history.read_text(encoding="utf-8")).get("days", []))
        except Exception:
            hist_count = 0

    print(f"  日期：{data.get('date')}  生成时间：{data.get('generated_at_cst')}")
    print(f"  新闻：{len(news)} 条")
    print(f"  GitHub：三日 {counts['three_day']} / 一周 {counts['weekly']} / 一月 {counts['monthly']}")
    print(f"  历史归档：{hist_count} 天")

    if len(news) != 12:
        print(f"  [警告] 新闻不是 12 条（实际 {len(news)}），请确认采集是否正常")
    if any(v == 0 for v in counts.values()):
        print("  [警告] 有 GitHub 榜单为空，数据可能不完整")

    return {"date": data.get("date"), "news": len(news), "github": counts, "history": hist_count}


def fingerprint_report() -> None:
    """打印文件清单与体积，便于人工确认上传的是最新产物。"""
    print("[3/3] 发布清单 ...")
    files = sorted(p for p in PUBLIC_DIR.rglob("*") if p.is_file())
    total = 0
    for path in files:
        size = path.stat().st_size
        total += size
        rel = path.relative_to(PUBLIC_DIR).as_posix()
        if rel.endswith(("styles.css", "app.js")):
            digest = hashlib.md5(path.read_bytes()).hexdigest()[:8]
            print(f"  {rel:<28} {size:>7} B  md5:{digest}")
        else:
            print(f"  {rel:<28} {size:>7} B")

    html = (PUBLIC_DIR / "index.html").read_text(encoding="utf-8")
    stamped = [seg.split('"')[0] for seg in html.split('?v=')[1:]]
    print(f"  共 {len(files)} 个文件，{total / 1024:.1f} KB")
    print(f"  资源指纹：{'、'.join(stamped) if stamped else '（无，说明未走 publish_build）'}")


def main() -> int:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="构建发布副本并准备发布到 WorkBuddy 在线站点")
    parser.add_argument("--keep-days", type=int, default=365, help="历史归档保留天数，默认 365")
    args = parser.parse_args()

    run_build(args.keep_days)
    summary = verify()
    fingerprint_report()

    print()
    print("=" * 62)
    print("下一步：在 WorkBuddy 里发布这个目录")
    print(f"  目录：{PUBLIC_DIR}")
    print(f"  链接：{SITE_URL}（发布后覆盖同一链接，历史分享地址继续有效）")
    print(f"  数据：{summary['date']} / {summary['news']} 条新闻 / 归档 {summary['history']} 天")
    print("=" * 62)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
