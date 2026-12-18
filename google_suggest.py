#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Google Autocomplete 长尾关键词采集器。pip install requests"""

import argparse
import csv
import json
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

API = "https://suggestqueries.google.com/complete/search"


def norm(s):
    return re.sub(r"\s+", " ", str(s)).strip().casefold()


def read_seeds(path):
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"找不到 {path}。请创建文件，每行写一个种子关键词。")
    result, seen = [], set()
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and norm(s) not in seen:
            result.append(s)
            seen.add(norm(s))
    return result


def load_old(path):
    p = Path(path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        rows = data.get("keywords", []) if isinstance(data, dict) else data
    except (OSError, ValueError):
        print(f"警告：旧文件 {path} 无法读取，将创建新文件。")
        return {}
    old = {}
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, str):
                word, record = row.strip(), {"keyword": row.strip(), "seed": ""}
            elif isinstance(row, dict):
                word = str(row.get("keyword", "")).strip()
                record = row
            else:
                continue
            if word:
                old.setdefault(norm(word), record)
    return old


def suggest(session, query, hl, gl, timeout):
    r = session.get(
        API,
        params={"client": "firefox", "q": query, "hl": hl, "gl": gl},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=timeout,
    )
    r.raise_for_status()
    data = r.json()
    if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
        return [x.strip() for x in data[1] if isinstance(x, str) and x.strip()]
    return []


def save(path, records, gl, hl):
    payload = {
        "source": "Google Autocomplete",
        "country": gl,
        "language": hl,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(records),
        "keywords": records,
    }
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)

TRENDS_URL = (
    "https://raw.githubusercontent.com/xttcoin/"
    "xttcoin.github.io/refs/heads/master/trends_keywords1.json"
)


def read_seeds_from_url(url):
    response = requests.get(
        url,
        timeout=30,
        headers={"User-Agent": "Mozilla/5.0"}
    )
    response.raise_for_status()

    data = response.json()

    # 兼容 {"keywords": [...]} 和直接的数组格式
    rows = data.get("keywords", []) if isinstance(data, dict) else data

    seeds = []
    seen = set()

    for item in rows:
        if isinstance(item, str):
            word = item.strip()
        elif isinstance(item, dict):
            word = str(
                item.get("keyword")
                or item.get("query")
                or item.get("title")
                or ""
            ).strip()
        else:
            continue

        key = norm(word)

        if word and key not in seen:
            seen.add(key)
            seeds.append(word)

    return seeds

def main():
    ap = argparse.ArgumentParser(description="采集 Google 自动补全长尾关键词")
    ap.add_argument("--input", default="seeds.txt", help="每行一个种子关键词")
    ap.add_argument("--output", default="google_suggestions.json")
    ap.add_argument("--csv", default="google_suggestions.csv")
    ap.add_argument("--gl", default="US", help="国家代码：US/GB/JP/CN 等")
    ap.add_argument("--hl", default="en", help="语言：en/zh-CN/ja 等")
    ap.add_argument("--alphabet", default="abcdefghijklmnopqrstuvwxyz0123456789")
    ap.add_argument("--question-words", action="store_true",
                    help="额外查询 how/what/best/price 等词组")
    ap.add_argument("--delay", type=float, default=1.0, help="请求间隔秒数")
    ap.add_argument("--timeout", type=int, default=20)
    ap.add_argument("--max-seeds", type=int, default=0, help="最多处理种子数，0=全部")
    args = ap.parse_args()

    seeds = read_seeds_from_url(TRENDS_URL)
    if args.max_seeds:
        seeds = seeds[:args.max_seeds]
    if not seeds:
        print("没有种子关键词。")
        return

    existing = load_old(args.output)
    session = requests.Session()
    added, failed, requests_count = 0, 0, 0
    stamp = datetime.now(timezone.utc).isoformat()
    modifiers = ["how", "what", "why", "when", "where", "which",
                 "best", "top", "review", "price", "vs", "near me"]

    print(f"种子数：{len(seeds)}；历史关键词：{len(existing)}")
    for i, seed in enumerate(seeds, 1):
        queries = [seed] + [f"{seed} {c}" for c in args.alphabet]
        if args.question_words:
            queries += [f"{seed} {m}" for m in modifiers]
        queries = list(dict.fromkeys(queries))
        print(f"\n[{i}/{len(seeds)}] {seed}")

        for j, query in enumerate(queries, 1):
            requests_count += 1
            try:
                words = suggest(session, query, args.hl, args.gl, args.timeout)
                fresh = 0
                for word in words:
                    key = norm(word)
                    if key and key not in existing:
                        existing[key] = {
                            "keyword": word,
                            "seed": seed,
                            "collected_at": stamp,
                            "source": "google_autocomplete",
                        }
                        added += 1
                        fresh += 1
                print(f"  {j}/{len(queries)} {query}: {len(words)} 条建议，新增 {fresh}")
            except (requests.RequestException, ValueError) as e:
                failed += 1
                print(f"  请求失败：{query}：{e}")
            if args.delay > 0:
                time.sleep(args.delay + random.uniform(0, min(0.3, args.delay)))

        rows = sorted(existing.values(), key=lambda x: norm(x.get("keyword", "")))
        save(args.output, rows, args.gl, args.hl)

    rows = sorted(existing.values(), key=lambda x: norm(x.get("keyword", "")))
    save(args.output, rows, args.gl, args.hl)
    with open(args.csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["keyword", "seed", "collected_at", "source"])
        writer.writeheader()
        writer.writerows({
            "keyword": x.get("keyword", ""),
            "seed": x.get("seed", ""),
            "collected_at": x.get("collected_at", ""),
            "source": x.get("source", "google_autocomplete"),
        } for x in rows)

    print("\n完成！")
    print(f"本次新增：{added}；累计去重：{len(rows)}；请求：{requests_count}；失败：{failed}")
    print(f"JSON：{Path(args.output).resolve()}")
    print(f"CSV：{Path(args.csv).resolve()}")


if __name__ == "__main__":
    main()
