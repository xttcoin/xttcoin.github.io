#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Google Autocomplete 长尾关键词采集器。pip install requests"""

import argparse
import csv
import json
import random
import re
import subprocess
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


def load_processed_seeds(path):
    """读取已处理 seed 及其已成功完成的查询，避免重复请求。"""
    p = Path(path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        rows = data.get("processed_seeds", {}) if isinstance(data, dict) else {}
        if not isinstance(rows, dict):
            return {}
        result = {}
        for key, value in rows.items():
            if isinstance(value, dict):
                result[norm(key)] = {
                    "seed": str(value.get("seed") or key),
                    "completed": bool(value.get("completed", False)),
                    "completed_queries": list(value.get("completed_queries", [])),
                }
        return result
    except (OSError, ValueError) as e:
        print(f"警告：历史 seed 文件 {path} 无法读取：{e}；将创建新文件。")
        return {}


def save_processed_seeds(path, processed):
    """原子保存 seed 处理进度；每次成功请求后都会调用。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(processed),
        "processed_seeds": processed,
    }
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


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


def save_csv(path, records):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["keyword", "seed", "collected_at", "source"])
        writer.writeheader()
        writer.writerows({
            "keyword": x.get("keyword", ""),
            "seed": x.get("seed", ""),
            "collected_at": x.get("collected_at", ""),
            "source": x.get("source", "google_autocomplete"),
        } for x in records)


def git_checkpoint(files, branch="master"):
    """将当前检查点提交并推送到 GitHub；要求 Actions checkout 已配置持久化凭据。"""
    subprocess.run(["git", "add", "--", *files], check=True)
    diff = subprocess.run(["git", "diff", "--cached", "--quiet"])
    if diff.returncode == 0:
        print("Git 检查点：没有文件变化，无需提交。")
        return
    if diff.returncode != 1:
        raise RuntimeError("检查暂存区变化失败。")

    subprocess.run(["git", "config", "user.name", "github-actions[bot]"], check=True)
    subprocess.run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], check=True)
    subprocess.run(["git", "commit", "-m", "Update Google suggestions checkpoint"], check=True)
    subprocess.run(["git", "fetch", "origin", branch], check=True)
    subprocess.run(["git", "rebase", f"origin/{branch}"], check=True)
    subprocess.run(["git", "push", "origin", f"HEAD:{branch}"], check=True)
    print("Git 检查点：已成功推送到 GitHub。")


TRENDS_URL = (
    "https://raw.githubusercontent.com/xttcoin/"
    "xttcoin.github.io/refs/heads/master/trends_keywords.json"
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
    ap.add_argument("--processed-seeds", default="google_suggestions_processed_seeds.json",
                    help="已处理 seed 的历史记录，避免重复调用")
    ap.add_argument("--gl", default="US", help="国家代码：US/GB/JP/CN 等")
    ap.add_argument("--hl", default="en", help="语言：en/zh-CN/ja 等")
    ap.add_argument("--alphabet", default="abcdefghijklmnopqrstuvwxyz0123456789")
    ap.add_argument("--question-words", action="store_true",
                    help="额外查询 how/what/best/price 等词组")
    ap.add_argument("--delay", type=float, default=1.0, help="请求间隔秒数")
    ap.add_argument("--timeout", type=int, default=20)
    ap.add_argument("--max-seeds", type=int, default=0, help="最多处理种子数，0=全部")
    ap.add_argument("--commit-every", type=int, default=50, help="每完成多少个 seed 自动提交并 Push，默认 50；0 表示只在结束时提交")
    ap.add_argument("--branch", default="master", help="GitHub 目标分支，默认 master")
    args = ap.parse_args()

    seeds = read_seeds_from_url(TRENDS_URL)
    processed_seeds = load_processed_seeds(args.processed_seeds)
    original_seed_count = len(seeds)
    seeds = [seed for seed in seeds
             if not processed_seeds.get(norm(seed), {}).get("completed", False)]
    if args.max_seeds:
        seeds = seeds[:args.max_seeds]
    if not seeds:
        print(f"没有新 seed。源文件共 {original_seed_count} 个，历史已完成 {len(processed_seeds)} 个。")
        return

    existing = load_old(args.output)
    session = requests.Session()
    added, failed, requests_count = 0, 0, 0
    stamp = datetime.now(timezone.utc).isoformat()
    completed_since_push = 0
    checkpoint_files = [args.output, args.csv, args.processed_seeds]
    modifiers = ["how", "what", "why", "when", "where", "which",
                 "best", "top", "review", "price", "vs", "near me"]

    print(f"源 seed：{original_seed_count}；本次待处理：{len(seeds)}；已完成 seed：{sum(1 for x in processed_seeds.values() if x.get('completed'))}；历史关键词：{len(existing)}")
    for i, seed in enumerate(seeds, 1):
        queries = [seed] + [f"{seed} {c}" for c in args.alphabet]
        if args.question_words:
            queries += [f"{seed} {m}" for m in modifiers]
        queries = list(dict.fromkeys(queries))

        seed_key = norm(seed)
        state = processed_seeds.setdefault(seed_key, {
            "seed": seed,
            "completed": False,
            "completed_queries": [],
        })
        completed_queries = set(state.get("completed_queries", []))
        print(f"\n[{i}/{len(seeds)}] {seed}")

        seed_failed = False
        for j, query in enumerate(queries, 1):
            # 已成功调用过的 query 不再重复请求；失败的 query 下次运行会重试。
            if query in completed_queries:
                print(f"  {j}/{len(queries)} 跳过已完成：{query}")
                continue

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

                # 成功响应后立即记录该 query，防止中途退出后重复调用。
                completed_queries.add(query)
                state["completed_queries"] = sorted(completed_queries)
                print(f"  {j}/{len(queries)} {query}: {len(words)} 条建议，新增 {fresh}")

                rows = sorted(existing.values(), key=lambda x: norm(x.get("keyword", "")))
                save(args.output, rows, args.gl, args.hl)
                save_processed_seeds(args.processed_seeds, processed_seeds)

            except (requests.RequestException, ValueError) as e:
                failed += 1
                seed_failed = True
                print(f"  请求失败：{query}：{e}")

            if args.delay > 0:
                time.sleep(args.delay + random.uniform(0, min(0.3, args.delay)))

        # 只有该 seed 的所有 query 都成功完成，才标记整个 seed 完成。
        if not seed_failed and all(query in completed_queries for query in queries):
            state["completed"] = True
            state["seed"] = seed
            save_processed_seeds(args.processed_seeds, processed_seeds)
            completed_since_push += 1
            print(f"  seed 已保存为完成状态：{seed}")
            if args.commit_every > 0 and completed_since_push >= args.commit_every:
                current_rows = sorted(existing.values(), key=lambda x: norm(x.get("keyword", "")))
                save(args.output, current_rows, args.gl, args.hl)
                save_csv(args.csv, current_rows)
                git_checkpoint(checkpoint_files, args.branch)
                completed_since_push = 0
        else:
            state["completed"] = False
            save_processed_seeds(args.processed_seeds, processed_seeds)
            print(f"  seed 尚未全部完成；下次只重试失败的 query：{seed}")

    rows = sorted(existing.values(), key=lambda x: norm(x.get("keyword", "")))
    save(args.output, rows, args.gl, args.hl)
    save_csv(args.csv, rows)
    # 正常结束时，把不足一个 50-seed 批次的剩余进度也推送。
    git_checkpoint(checkpoint_files, args.branch)

    print("\n完成！")
    print(f"本次新增：{added}；累计去重：{len(rows)}；请求：{requests_count}；失败：{failed}")
    print(f"JSON：{Path(args.output).resolve()}")
    print(f"CSV：{Path(args.csv).resolve()}")
    print(f"Seed 历史：{Path(args.processed_seeds).resolve()}")


if __name__ == "__main__":
    main()
