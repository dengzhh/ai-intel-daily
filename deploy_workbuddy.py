#!/usr/bin/env python3
"""AI 情报站 · 工作台内一键发布到 WorkBuddy 在线站点。

为什么需要这个脚本：
  workbuddy_sites_deploy 这类站点托管工具在上传时会被宿主机安全防护拦截
  （decidedBy=ai，理由「本地目录上传至站点，构成外部数据传输」），
  在 agent 里无论怎么重试都拿不到放行。也就是说 agent 无法直接把目录推上去，
  但用户自己在 WorkBuddy 里点「发布」是允许的。

所以这里改成一个显式的人工点击动作：
  1. 本脚本先跑 publish_build.py，把最新数据整理成纯静态副本
  2. 再检查产物完整性，打印一份发布清单（条数 / 文件 / 大小 / 指纹）
  3. 用户在 WorkBuddy 里对该目录执行发布，覆盖原有链接

【关键：输出目录必须与 WorkBuddy 记录的发布目录一致】
部署历史（~/.workbuddy/cloudstudio-deploy-history/*.json 的 absolutePath）记录的
发布目录是项目的外层 `自建网站/ai-intel-public`，而 GitHub Pages 用的是项目内的
`ai-intel/ai-intel-public`。两者不是同一个目录。

2026-11-01 的故障就是踩了这个坑：定时任务把内层刷成 11-01 新数据，
但 WorkBuddy 的发布读取的是外层，外层仍停在 10-31，于是「任务显示已更新、
页面还是昨天」。发布动作本身成功了（deploy SUCCESS / AVAILABLE），
只是发上去的是旧内容。

因此本脚本显式接管 WORKBUDDY_DIR（外层）的构建，不再依赖内层。
GitHub Pages 仍用内层（deploy_pages.py 负责），两处各建各的，
都源自同一份 data/latest.json，不会串味。

用法:
    python deploy_workbuddy.py               # 构建外层副本 + 打印发布清单
    python deploy_workbuddy.py --keep-days 365
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# GitHub Pages 用的内层发布目录（deploy_pages.py 使用）
PUBLIC_DIR = ROOT / "ai-intel-public"
# WorkBuddy 站点真正读取的外层发布目录（与部署历史 absolutePath 一致）
WORKBUDDY_DIR = ROOT.parent / "ai-intel-public"
# WorkBuddy 首次发布时带上去的额外文件，构建时必须保留，否则会被清掉
WORKBUDDY_KEEP = {"h.yaml", "ba97ba81-64cc-42b3-b30c-9d127fdbbfd1.png", ".wbapp_pGRtrkQMFlYzCsmHu9WfoG.genie"}

# 线上链接（WorkBuddy 站点托管，需带 sharecode）
SITE_URL = "https://ai-intel-daily-55439.app.workbuddy.host/?sharecode=SUEJFSGSPY"


def run_build(keep_days: int) -> None:
    """调用 publish_build.py 生成发布副本（输出到 WorkBuddy 外层目录）。"""
    print("[1/4] 生成发布副本 ...")
    import subprocess

    env = dict(os.environ)
    env["AI_INTEL_PUBLIC_DIR"] = str(WORKBUDDY_DIR)
    proc = subprocess.run(
        [sys.executable, str(ROOT / "publish_build.py"), "--keep-days", str(keep_days)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if proc.returncode != 0:
        sys.stderr.write(f"[失败] publish_build.py 退出码 {proc.returncode}\n{proc.stdout}\n{proc.stderr}\n")
        raise SystemExit(proc.returncode)
    for line in proc.stdout.strip().splitlines():
        print(f"  {line}")


def verify() -> dict:
    """校验产物完整性，返回发布摘要。"""
    print("[2/4] 校验产物 ...")
    index = WORKBUDDY_DIR / "index.html"
    latest = WORKBUDDY_DIR / "data" / "latest.json"
    for path in (index, latest):
        if not path.exists():
            raise SystemExit(f"[失败] 产物缺失：{path}")

    data = json.loads(latest.read_text(encoding="utf-8"))
    news = data.get("news", [])
    github = data.get("github", {})
    counts = {key: len(github.get(key, [])) for key in ("three_day", "weekly", "monthly")}

    history = WORKBUDDY_DIR / "data" / "history" / "index.json"
    hist_count = 0
    if history.exists():
        try:
            hist_count = len(json.loads(history.read_text(encoding="utf-8")).get("days", []))
        except Exception:
            hist_count = 0

    # 与源数据 cross-check：外层副本是否真的对应 data/latest.json
    src = ROOT / "data" / "latest.json"
    src_date = json.loads(src.read_text(encoding="utf-8")).get("date") if src.exists() else None
    pub_date = data.get("date")
    print(f"  日期：{pub_date}  生成时间：{data.get('generated_at_cst')}")
    print(f"  源数据 data/latest.json 日期：{src_date}")
    print(f"  新闻：{len(news)} 条")
    print(f"  GitHub：三日 {counts['three_day']} / 一周 {counts['weekly']} / 一月 {counts['monthly']}")
    print(f"  历史归档：{hist_count} 天")

    if src_date and pub_date != src_date:
        print(f"  [错误] 发布副本日期 {pub_date} ≠ 源数据日期 {src_date}，说明副本没被刷新")
        raise SystemExit(1)
    if len(news) != 12:
        print(f"  [警告] 新闻不是 12 条（实际 {len(news)}），请确认采集是否正常")
    if any(v == 0 for v in counts.values()):
        print("  [警告] 有 GitHub 榜单为空，数据可能不完整")

    return {"date": pub_date, "news": len(news), "github": counts, "history": hist_count}


def fingerprint_report() -> dict:
    """打印文件清单与体积，便于人工确认上传的是最新产物。"""
    print("[3/4] 发布清单 ...")
    files = sorted(p for p in WORKBUDDY_DIR.rglob("*") if p.is_file())
    total = 0
    digests = {}
    for path in files:
        size = path.stat().st_size
        total += size
        rel = path.relative_to(WORKBUDDY_DIR).as_posix()
        if rel.endswith(("styles.css", "app.js")):
            digest = hashlib.md5(path.read_bytes()).hexdigest()[:8]
            digests[rel] = digest
            print(f"  {rel:<28} {size:>7} B  md5:{digest}")
        else:
            print(f"  {rel:<28} {size:>7} B")

    html = (WORKBUDDY_DIR / "index.html").read_text(encoding="utf-8")
    stamped = [seg.split('"')[0] for seg in html.split('?v=')[1:]]
    print(f"  共 {len(files)} 个文件，{total / 1024:.1f} KB")
    print(f"  资源指纹：{'、'.join(stamped) if stamped else '（无，说明未走 publish_build）'}")
    return {"digests": digests, "stamped": stamped}


def check_online(summary: dict) -> None:
    """对比 WorkBuddy 线上数据日期，明确告诉用户还差哪一步。"""
    print("[4/4] 对比 WorkBuddy 线上数据 ...")
    import urllib.request

    url = "https://ai-intel-daily-55439.app.workbuddy.host/data/latest.json?sharecode=SUEJFSGSPY"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            online = json.loads(resp.read().decode("utf-8"))
        online_date = online.get("date")
        print(f"  线上日期：{online_date}  生成时间：{online.get('generated_at_cst')}")
        if online_date == summary["date"]:
            print("  [OK] 线上已是今日数据，无需再发布")
        else:
            print(f"  [待发布] 线上仍是 {online_date}，本地副本已是 {summary['date']}")
            print("           需要在 WorkBuddy 界面点一次发布，外层目录才会生效")
    except Exception as exc:
        print(f"  [跳过] 无法访问线上（{type(exc).__name__}: {exc}）")


def main() -> int:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="构建发布副本并准备发布到 WorkBuddy 在线站点")
    parser.add_argument("--keep-days", type=int, default=365, help="历史归档保留天数，默认 365")
    parser.add_argument("--skip-online", action="store_true", help="跳过线上日期对比")
    args = parser.parse_args()

    run_build(args.keep_days)
    summary = verify()
    fingerprint_report()
    if not args.skip_online:
        check_online(summary)

    print()
    print("=" * 66)
    print("要发布的目录（WorkBuddy 部署读取的就是这一层）")
    print(f"  {WORKBUDDY_DIR}")
    print(f"  数据：{summary['date']} / {summary['news']} 条新闻 / 归档 {summary['history']} 天")
    print(f"  链接：{SITE_URL}（覆盖同一链接，历史分享地址继续有效）")
    print("=" * 66)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
