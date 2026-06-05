"""临时探测脚本：批量验证 NewsNow 聚合 API 收录哪些科技/AI/安全相关平台 id

用法：
    python scripts/_probe_newsnow_ids.py

输出：可用 id 清单（HTTP 200 且 items 非空）+ 每源前 3 条标题样本
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests

API = "https://newsnow.busiyi.world/api/s"

# 候选 id：基于 NewsNow 项目 README 已知列表 + 本次科技转向相关候选
# 参考 https://github.com/ourongxing/newsnow/blob/main/shared/sources.ts
CANDIDATES = [
    # —— 科技/开发者社区 ——
    ("hackernews", "Hacker News"),
    ("github-trending-today", "GitHub Trending"),
    ("solidot", "Solidot"),
    ("v2ex-share", "V2EX 最新分享"),
    ("juejin", "稀土掘金"),
    ("sspai", "少数派"),
    ("ithome", "IT 之家"),
    ("ithome-xijiayi", "IT 之家『喜加一』"),
    ("36kr-quick", "36 氪快讯"),
    ("geekpark", "极客公园"),
    ("smzdm", "什么值得买"),
    ("nodeseek", "NodeSeek"),
    ("hellogithub", "HelloGitHub"),
    ("producthunt", "Product Hunt"),
    # —— AI 资讯类 ——
    ("xueqiu-hotstock", "雪球热门股票"),  # 投资侧参考
    # —— 中文综合（保留对照）——
    ("zhihu", "知乎"),
    ("weibo", "微博"),
    ("baidu", "百度热搜"),
    ("toutiao", "今日头条"),
    ("douyin", "抖音"),
    ("bilibili-hot-search", "Bilibili 热搜"),
    ("wallstreetcn-hot", "华尔街见闻"),
    ("cls-hot", "财联社热门"),
    ("ifeng", "凤凰网"),
    ("thepaper", "澎湃新闻"),
    ("tieba", "贴吧"),
    # —— 财经/科技交叉 ——
    ("jin10", "金十数据"),
    ("gelonghui", "格隆汇"),
    ("xueqiu", "雪球"),
    # —— 一些可能不存在但值得试 ——
    ("producthunt-daily", "Product Hunt Daily"),
    ("github-trending", "GitHub Trending（短）"),
    ("hackernews-best", "HN Best"),
    ("hackernews-ask", "HN Ask"),
    ("kr36", "36 氪"),
  ("zaobao", "联合早报"),
    ("kaopu", "靠谱新闻"),
    ("coolapk", "酷安"),
    ("douban-movie", "豆瓣电影"),
    ("douban-group", "豆瓣小组"),
    ("ghxi", "果核剥壳"),
    ("linuxdo", "Linux Do"),
    ("linuxdo-latest", "Linux Do 最新"),
    ("linuxdo-hot", "Linux Do 热门"),
    ("chongbuluo-latest", "虫部落最新"),
    ("chongbuluo-hot", "虫部落热门"),
    ("v2ex", "V2EX"),
    ("v2ex-hot", "V2EX 热门"),
]


HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
    "Cache-Control": "no-cache",
}


def probe(source_id: str) -> dict[str, Any]:
    url = f"{API}?id={source_id}&latest"
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
    except Exception as e:
        return {"id": source_id, "ok": False, "reason": f"network: {e}", "items": 0}

    if r.status_code != 200:
        return {"id": source_id, "ok": False, "reason": f"HTTP {r.status_code}", "items": 0}

    try:
        data = r.json()
    except Exception as e:
        return {"id": source_id, "ok": False, "reason": f"json: {e}", "items": 0}

    items = data.get("items") or []
    if not items:
        return {"id": source_id, "ok": False, "reason": "empty items", "items": 0, "raw_keys": list(data.keys())}

    samples = [it.get("title", "") for it in items[:3]]
    return {
        "id": source_id,
        "ok": True,
        "items": len(items),
        "samples": samples,
        "updated": data.get("updatedTime") or data.get("updated"),
    }


def main() -> int:
    print(f"[probe] 探测 {len(CANDIDATES)} 个候选平台 id ...\n")
    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(probe, cid): (cid, name) for cid, name in CANDIDATES}
        for fut in as_completed(futs):
            cid, name = futs[fut]
            res = fut.result()
            res["display_name"] = name
            results.append(res)
            mark = "OK " if res["ok"] else "X  "
            extra = f"items={res['items']}" if res["ok"] else res.get("reason", "")
            print(f"  {mark}{cid:30s} ({name})  {extra}")

    ok = [r for r in results if r["ok"]]
    fail = [r for r in results if not r["ok"]]

    print("\n" + "=" * 60)
    print(f"[summary] 可用 {len(ok)} / 失败 {len(fail)} / 总计 {len(results)}")
    print("=" * 60)

    print("\n[OK ID LIST]")
    ok.sort(key=lambda r: -r["items"])
    for r in ok:
        title_preview = r["samples"][0][:50] if r["samples"] else ""
        print(f"  {r['id']:30s} items={r['items']:>3}  样本: {title_preview}")

    print("\n[FAIL ID LIST]")
    for r in fail:
        print(f"  {r['id']:30s} {r['reason']}")

    # 同时保存 JSON 方便后续引用
    out_path = "/tmp/newsnow_probe.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n[saved] 完整结果: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())