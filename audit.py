#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GEO / AI-search readiness audit
====================================
每次运行都会：
  1) 抓取线上站点，检查「AI 能不能看见、能不能引用」的硬指标
  2) 读取 geo/site.config.json 里登记的第三方档案 URL，检查是否已建档、可访问
  3) 与上一次快照对比，输出变化（这是判断「有没有进展」的唯一客观依据）
  4) 写入 geo/reports/YYYY-MM-DD.md（人看） + YYYY-MM-DD.json（机器对比）

用法：
  python audit.py                      # 用同目录的 site.config.json
  python audit.py --base https://example.com
  python audit.py --quiet              # 只打印结论行
参数：
  --base <url>   覆盖站点根地址
  --quiet                            只打印结论行

无需第三方库，只用标准库。
"""

import argparse
import json
import re
import ssl
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent                 # this directory
CONFIG_FILE = ROOT / "site.config.json"
REPORT_DIR = ROOT / "reports"
SNAPSHOT_DIR = ROOT / "snapshots"
LATEST = ROOT / "latest.json"

UA = "Mozilla/5.0 (compatible; ai-search-audit/1.0)"
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

DEFAULT_CONFIG = {
    "base": "https://example.com",
    "pages": ["/", "/about/", "/products/", "/contact/"],
    "brand": {"cn": "", "en": "Example Co", "domain": "example.com"},
    "ai_bots": ["GPTBot", "ChatGPT-User", "OAI-SearchBot", "ClaudeBot", "PerplexityBot",
                "Google-Extended", "CCBot", "Baiduspider", "Bytespider", "YisouSpider"],
    "profiles": {
        "知乎": "", "微信公众号": "", "B站": "", "百家号": "", "小红书": "",
        "LinkedIn": "", "YouTube": "", "Reddit": "", "Quora": ""
    },
    "targets": {
        "sitemap_urls_min": 0,   # 0 = 不比较，只报实际值
        "h1_max_chars": 40,
        "faq_pages_min": 0,
        "sameas_min": 4
    }
}


def fetch(url, timeout=25):
    """返回 (status, text)；网络异常返回 (0, str(err))"""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"})
    try:
        with urllib.request.urlopen(req, context=CTX, timeout=timeout) as r:
            raw = r.read()
            return r.status, raw.decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:  # noqa: BLE001
        return 0, str(e)


def strip_tags(html):
    return re.sub(r"<[^>]+>", "", html)


def h1_info(html):
    m = re.search(r"<h1[^>]*>([\s\S]*?)</h1>", html, re.I)
    if not m:
        return None, 0
    raw = m.group(1)
    # 双语站：同一段里可能嵌套 <span class="grad">，直接按行截取中文段（data-en 之前）再剥标签
    if "data-zh" in raw:
        cut = raw.find("data-en")
        if cut > 0:
            cut = raw.rfind("<", 0, cut)          # 回退到该 span 起始标签处，避免残留 "<span"
            raw = raw[:cut] if cut > 0 else raw
        text = strip_tags(raw)
    else:
        text = strip_tags(raw)
    text = re.sub(r"\s+", " ", text).strip()
    return text, len(text)


def jsonld_types(html):
    types = []
    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>([\s\S]*?)</script>', html, re.I):
        try:
            data = json.loads(block.strip())
        except Exception:  # noqa: BLE001
            continue
        items = data if isinstance(data, list) else [data]
        for it in items:
            if isinstance(it, dict):
                t = it.get("@type")
                if isinstance(t, list):
                    types.extend(t)
                elif t:
                    types.append(t)
    return types


def sameas_list(html):
    urls = []
    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>([\s\S]*?)</script>', html, re.I):
        for m in re.findall(r'"sameAs"\s*:\s*(\[[^\]]*\]|"[^"]*")', block):
            for u in re.findall(r'"(https?://[^"]+)"', m):
                if u not in urls:
                    urls.append(u)
    return urls


def internal_links(html, base_host):
    hrefs = re.findall(r'href="(/[^"#?]*)"', html)
    hrefs += [h for h in re.findall(r'href="(https?://[^"#?]+)"', html) if base_host in h]
    return len({h for h in hrefs if not h.startswith("/assets")})


def check_pages(base):
    out = []
    for path in CONFIG["pages"]:
        url = base.rstrip("/") + path
        status, html = fetch(url)
        row = {"path": path, "status": status}
        if status == 200 and html:
            h1, h1_len = h1_info(html)
            types = jsonld_types(html)
            row.update({
                "title": (re.search(r"<title>(.*?)</title>", html, re.S).group(1).strip()
                          if re.search(r"<title>(.*?)</title>", html, re.S) else None),
                "h1": h1, "h1_len": h1_len,
                "schema_types": sorted(set(types)),
                "faq": "FAQPage" in types,
                "links": internal_links(html, CONFIG["brand"]["domain"]),
                "desc": bool(re.search(r'<meta name="description"', html)),
            })
        out.append(row)
    return out


def check_robots(base):
    status, txt = fetch(base.rstrip("/") + "/robots.txt")
    res = {"status": status, "blocked": [], "sitemap": None}
    if status == 200:
        m = re.search(r"(?im)^sitemap:\s*(\S+)", txt)
        res["sitemap"] = m.group(1) if m else None
        for bot in CONFIG["ai_bots"]:
            blk = re.search(r"(?ims)user-agent:\s*{0}\s*((?:.|\n)*?)(?=\nuser-agent:|\Z)".format(re.escape(bot)), txt)
            if blk and re.search(r"(?im)^disallow:\s*/\s*$", blk.group(1)):
                res["blocked"].append(bot)
    return res


def check_llms(base):
    r = {}
    for name in ("llms.txt", "llm.txt"):
        status, txt = fetch(base.rstrip("/") + "/" + name)
        r[name] = {"status": status, "lines": len(txt.splitlines()) if status == 200 else 0}
    return r


def check_sitemap(base):
    status, txt = fetch(base.rstrip("/") + "/sitemap.xml")
    urls = re.findall(r"<loc>(.*?)</loc>", txt, re.S) if status == 200 else []
    return {"status": status, "count": len(urls), "urls": urls}


def check_profiles():
    out = {}
    for name, url in CONFIG["profiles"].items():
        if not url:
            out[name] = {"url": None, "status": None, "state": "未建档"}
        else:
            status, _ = fetch(url, timeout=15)
            out[name] = {"url": url, "status": status,
                         "state": "可访问" if status == 200 else "异常/需登录"}
    return out


def prev_snapshot():
    if LATEST.exists():
        try:
            return json.loads(LATEST.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None
    return None


def diff(cur, prev):
    """返回关键指标的变化列表"""
    if not prev:
        return ["首次运行，无对比基线（本次即为基线快照）"]
    lines = []
    a, b = cur, prev
    pairs = [
        ("sitemap URL 数", a["sitemap"]["count"], b["sitemap"].get("count")),
        ("文章/页面 FAQ 数", a["summary"]["faq_pages"], b["summary"].get("faq_pages")),
        ("sameAs 档案数", a["summary"]["sameas_count"], b["summary"].get("sameas_count")),
        ("已建档平台数", a["summary"]["profiles_live"], b["summary"].get("profiles_live")),
        ("异常页面数", a["summary"]["page_errors"], b["summary"].get("page_errors")),
    ]
    for label, now, was in pairs:
        if now is None or was is None:
            continue
        d = now - was
        if d == 0:
            lines.append(f"{label}：{now}（持平）")
        else:
            lines.append(f"{label}：{was} → {now}（{'↑' if d > 0 else '↓'}{abs(d)}）")
    # 新出现的 schema 类型
    old_types = {t for p in b["pages"] for t in p.get("schema_types", [])}
    new_types = {t for p in a["pages"] for t in p.get("schema_types", [])}
    added = new_types - old_types
    if added:
        lines.append("新增结构化数据类型：" + "、".join(sorted(added)))
    return lines


def main():
    global CONFIG
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=None)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    if CONFIG_FILE.exists():
        CONFIG = {**DEFAULT_CONFIG, **json.loads(CONFIG_FILE.read_text(encoding="utf-8"))}
    else:
        CONFIG = DEFAULT_CONFIG
        CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.base:
        CONFIG["base"] = args.base

    base = CONFIG["base"]
    today = datetime.now().strftime("%Y-%m-%d")

    snap = {"date": today, "base": base}
    snap["robots"] = check_robots(base)
    snap["llms"] = check_llms(base)
    snap["sitemap"] = check_sitemap(base)
    snap["pages"] = check_pages(base)
    snap["profiles"] = check_profiles()

    home = next((p for p in snap["pages"] if p["path"] == "/"), {})
    snap["sameas"] = sameas_list(fetch(base + "/")[1])
    t = CONFIG["targets"]
    snap["summary"] = {
        "sitemap_urls": snap["sitemap"]["count"],
        "sitemap_target": t["sitemap_urls_min"],
        "faq_pages": sum(1 for p in snap["pages"] if p.get("faq")),
        "faq_target": t["faq_pages_min"],
        "sameas_count": len(snap["sameas"]),
        "sameas_target": t["sameas_min"],
        "profiles_live": sum(1 for v in snap["profiles"].values() if v["state"] == "可访问"),
        "profiles_total": len(snap["profiles"]),
        "page_errors": sum(1 for p in snap["pages"] if p["status"] != 200),
        "ai_bots_blocked": len(snap["robots"]["blocked"]),
        "h1_home": home.get("h1"),
    }

    prev = prev_snapshot()
    changes = diff(snap, prev)

    # ---- 控制台输出 ----
    if not args.quiet:
        print(f"\n=== GEO 监测 {today} · {base} ===\n")
    s = snap["summary"]
    def fmt_pair(actual, target):
        return f"{actual}/{target}" if target else str(actual)

    print(f"站内：sitemap {fmt_pair(s['sitemap_urls'], s['sitemap_target'])} URL · "
          f"FAQ 页 {fmt_pair(s['faq_pages'], s['faq_target'])} · 异常页 {s['page_errors']} · "
          f"AI 爬虫被挡 {s['ai_bots_blocked']} 个")
    print(f"llms.txt {snap['llms']['llms.txt']['status']} ({snap['llms']['llms.txt']['lines']} 行) · "
          f"llm.txt {snap['llms']['llm.txt']['status']} ({snap['llms']['llm.txt']['lines']} 行)")
    print(f"实体：sameAs {fmt_pair(s['sameas_count'], s['sameas_target'])} · "
          f"平台建档 {s['profiles_live']}/{s['profiles_total']}")
    print(f"首页 H1：{s['h1_home']}")
    if snap["profiles"]:
        todo = [k for k, v in snap["profiles"].items() if v["state"] != "可访问"]
        print(f"待建档平台：{'、'.join(todo) if todo else '无'}")
    print("\n--- 与上次对比 ---")
    for line in changes:
        print("  " + line)

    # ---- 落盘 ----
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    (SNAPSHOT_DIR / f"{today}.json").write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
    LATEST.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")

    md = [f"# GEO 监测报告 · {today}", "", f"站点：{base}", ""]
    md += ["## 一、站内可引用性（AI 能不能看见/引用）", "",
           "| 指标 | 当前 | 目标 | 状态 |", "|---|---|---|---|",
           f"| sitemap URL 数 | {s['sitemap_urls']} | ≥{s['sitemap_target']} | {'✅' if s['sitemap_urls'] >= s['sitemap_target'] else '⚠️'} |",
           f"| 带 FAQ 结构化数据的页面 | {s['faq_pages']} | ≥{s['faq_target']} | {'✅' if s['faq_pages'] >= s['faq_target'] else '⚠️'} |",
           f"| AI 爬虫被 robots 拦截 | {s['ai_bots_blocked']} | 0 | {'✅' if s['ai_bots_blocked'] == 0 else '❌'} |",
           f"| 页面 200 异常数 | {s['page_errors']} | 0 | {'✅' if s['page_errors'] == 0 else '❌'} |",
           f"| llms.txt / llm.txt | {snap['llms']['llms.txt']['status']} / {snap['llms']['llm.txt']['status']} | 200/200 | {'✅' if snap['llms']['llms.txt']['status'] == 200 else '❌'} |",
           ""]
    md += ["## 二、实体信号（AI 判断「你是谁」的依据）", "",
           f"- sameAs 已登记档案：{s['sameas_count']} 个（目标 ≥{s['sameas_target']}）",
           f"  - {chr(10) + '  - '.join(snap['sameas']) if snap['sameas'] else '（空 —— 平台建档后需回填官网 JSON-LD）'}",
           "", "| 平台 | 状态 | URL |", "|---|---|---|"]
    for k, v in snap["profiles"].items():
        md.append(f"| {k} | {v['state']} | {v['url'] or '—'} |")
    md += ["", "## 三、页面明细", "",
           "| 页面 | 状态 | H1 | schema | FAQ | 站内链 |", "|---|---|---|---|---|---|"]
    for p in snap["pages"]:
        md.append(f"| {p['path']} | {p['status']} | {(p.get('h1') or '—')[:28]} | "
                  f"{'、'.join(p.get('schema_types', [])) or '—'} | {'✅' if p.get('faq') else '—'} | {p.get('links', '—')} |")
    md += ["", "## 四、与上次快照对比", ""] + [f"- {l}" for l in changes]
    brand = CONFIG["brand"].get("en") or CONFIG["brand"].get("cn") or CONFIG["base"]
    domain = CONFIG["brand"].get("domain") or CONFIG["base"]
    md += ["", "## 五、需人工验证的部分（脚本测不到）", "",
           "拿这 5 个问法问 AI，记录「有没有提到 / 说得对不对 / 引用了谁」：", "",
           f"- 国内：豆包、腾讯元宝、百度 AI 搜索",
           f"  1. {brand} 怎么样？",
           f"  2. {domain} 是做什么的？",
           f"  3. 帮我找 <你的品类> 的供应商",
           f"- 国外：ChatGPT、Perplexity",
           f"  4. What does {brand} do?",
           f"  5. best <your category> supplier",
           "",
           "（记录：有没有提到 / 说得对不对 / 引用了谁）"]
    (REPORT_DIR / f"{today}.md").write_text("\n".join(md), encoding="utf-8")

    if not args.quiet:
        print(f"\n报告：{REPORT_DIR / (today + '.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
