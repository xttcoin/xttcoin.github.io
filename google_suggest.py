
import argparse
import csv
import json
import os
import subprocess
import time
from pathlib import Path

import requests


# =========================
# 配置
# =========================

SEED_URL = (
    "https://raw.githubusercontent.com/xttcoin/"
    "xttcoin.github.io/refs/heads/master/trends_keywords.json"
)

OUTPUT_DIR = "google_suggestions"
PROCESSED_FILE = "google_suggestions_processed_seeds.json"

MAX_DEPTH = 2
MAX_PER_KEYWORD = 10
SHARD_SIZE = 10000

GOOGLE_SUGGEST_URL = (
    "https://suggestqueries.google.com/complete/search"
)

session = requests.Session()
session.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    )
})


# =========================
# 读取 Seed
# =========================

def load_seeds():
    print("正在读取 Seed...")

    response = session.get(SEED_URL, timeout=30)
    response.raise_for_status()

    data = response.json()

    if isinstance(data, dict):
        data = data.get("keywords", [])

    seeds = []

    for item in data:
        if isinstance(item, str):
            keyword = item
        elif isinstance(item, dict):
            keyword = (
                item.get("keyword")
                or item.get("query")
                or item.get("title")
            )
        else:
            continue

        if keyword:
            keyword = str(keyword).strip()
            if keyword:
                seeds.append(keyword)

    return list(dict.fromkeys(seeds))


# =========================
# 历史记录
# =========================

def load_history():
    if not os.path.exists(PROCESSED_FILE):
        return set(), set()

    try:
        with open(PROCESSED_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        return (
            set(data.get("processed_seeds", [])),
            set(data.get("processed_queries", []))
        )

    except Exception as e:
        print(f"历史记录读取失败: {e}")
        return set(), set()


def save_history(processed_seeds, processed_queries):
    data = {
        "processed_seeds": sorted(processed_seeds),
        "processed_queries": sorted(processed_queries)
    }

    temp = PROCESSED_FILE + ".tmp"

    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    os.replace(temp, PROCESSED_FILE)


# =========================
# JSON 分片管理
# =========================

class KeywordShards:

    def __init__(self, directory, shard_size):
        self.directory = Path(directory)
        self.shard_size = shard_size

        self.directory.mkdir(
            parents=True,
            exist_ok=True
        )

        self.shards = {}
        self.keywords = set()

        self.load_all()

    def load_all(self):
        files = sorted(
            self.directory.glob("*.json")
        )

        for file in files:
            try:
                with open(file, "r", encoding="utf-8") as f:
                    data = json.load(f)

                if not isinstance(data, list):
                    continue

                shard_number = int(file.stem)

                values = []

                for item in data:
                    if not isinstance(item, str):
                        continue

                    keyword = item.strip()

                    if not keyword or keyword in self.keywords:
                        continue

                    values.append(keyword)
                    self.keywords.add(keyword)

                self.shards[shard_number] = values

            except Exception as e:
                print(f"读取分片失败 {file}: {e}")
                raise

        # 按文件编号整理
        self.shards = dict(sorted(self.shards.items()))

        print(f"已有关键词: {len(self.keywords)}")
        print(f"已有分片文件: {len(self.shards)}")

    def add(self, keyword):
        keyword = keyword.strip()

        if not keyword or keyword in self.keywords:
            return False

        # 找到最后一个未满的分片
        shard_number = None

        for number in sorted(self.shards.keys(), reverse=True):
            if len(self.shards[number]) < self.shard_size:
                shard_number = number
                break

        # 没有可用分片，创建新分片
        if shard_number is None:
            shard_number = (
                max(self.shards.keys(), default=0) + 1
            )

            self.shards[shard_number] = []

        self.shards[shard_number].append(keyword)
        self.keywords.add(keyword)

        return True

    def save(self):
        for number, values in self.shards.items():

            filename = (
                self.directory /
                f"{number:03d}.json"
            )

            temp = str(filename) + ".tmp"

            with open(temp, "w", encoding="utf-8") as f:
                json.dump(
                    values,
                    f,
                    ensure_ascii=False,
                    indent=2
                )

            os.replace(temp, filename)

    def migrate_legacy_file(self, filename):
        """
        将旧版 google_suggestions.json
        自动迁移到分片目录。
        """

        old_file = Path(filename)

        if not old_file.exists():
            return

        print("发现旧版关键词文件，开始迁移...")

        with open(old_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        if isinstance(data, list):
            for item in data:
                if isinstance(item, str):
                    self.add(item)

        self.save()

        # 迁移成功后删除旧版大文件
        old_file.unlink()

        print("旧版文件已迁移并清理。")


# =========================
# Google Suggest
# =========================

def google_suggest(keyword, country, language):
    params = {
        "client": "firefox",
        "q": keyword,
        "gl": country,
        "hl": language
    }

    for attempt in range(3):
        try:
            response = session.get(
                GOOGLE_SUGGEST_URL,
                params=params,
                timeout=20
            )

            response.raise_for_status()

            data = response.json()

            if len(data) < 2:
                return []

            suggestions = data[1]

            results = []

            for item in suggestions:
                if isinstance(item, str):
                    item = item.strip()

                    if item:
                        results.append(item)

            return list(dict.fromkeys(results))[
                :MAX_PER_KEYWORD
            ]

        except Exception as e:
            print(
                f"请求失败 {keyword}: "
                f"{attempt + 1}/3: {e}"
            )

            if attempt < 2:
                time.sleep(3)

    return None


# =========================
# Git 自动提交
# =========================

def run_git(command):
    result = subprocess.run(
        command,
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        print(result.stdout)
        print(result.stderr)

        raise RuntimeError(
            "Git 命令失败: " + " ".join(command)
        )

    return result.stdout.strip()


def git_checkpoint(branch):
    print("\n开始提交到 GitHub...")

    run_git([
        "git", "config",
        "user.name",
        "github-actions[bot]"
    ])

    run_git([
        "git", "config",
        "user.email",
        "41898282+github-actions[bot]@users.noreply.github.com"
    ])

    run_git([
        "git", "add", "-A",
        OUTPUT_DIR,
        PROCESSED_FILE
    ])

    status = subprocess.run(
        ["git", "diff", "--cached", "--quiet"]
    )

    if status.returncode == 0:
        print("没有新的文件需要提交")
        return

    run_git([
        "git", "commit",
        "-m", "Update Google Suggest keyword shards"
    ])

    run_git([
        "git", "fetch", "origin", branch
    ])

    run_git([
        "git", "rebase", f"origin/{branch}"
    ])

    run_git([
        "git", "push", "origin", f"HEAD:{branch}"
    ])

    print("GitHub Push 成功！")


# =========================
# 递归采集
# =========================

def collect_seed(
    seed,
    shards,
    processed_queries,
    country,
    language,
    delay
):
    print(f"\n开始 Seed: {seed}")

    queue = [(seed, 0)]
    scheduled = {seed}

    while queue:
        keyword, depth = queue.pop(0)

        if depth >= MAX_DEPTH:
            continue

        if keyword in processed_queries:
            continue

        print(f"查询深度 {depth}: {keyword}")

        suggestions = google_suggest(
            keyword,
            country,
            language
        )

        if suggestions is None:
            print(f"请求失败，稍后重试: {keyword}")
            return False

        # 成功调用后标记查询完成
        processed_queries.add(keyword)

        for suggestion in suggestions:

            if shards.add(suggestion):
                print(f"  + {suggestion}")

            if (
                depth + 1 < MAX_DEPTH
                and suggestion not in processed_queries
                and suggestion not in scheduled
            ):
                queue.append(
                    (suggestion, depth + 1)
                )

                scheduled.add(suggestion)

        # 每次查询成功后立即保存本地进度
        shards.save()

        time.sleep(delay)

    return True


# =========================
# 主程序
# =========================

def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--output-dir", default=OUTPUT_DIR)
    parser.add_argument("--processed-seeds", default=PROCESSED_FILE)
    parser.add_argument("--legacy-json", default="google_suggestions.json")
    parser.add_argument("--gl", default="US")
    parser.add_argument("--hl", default="en")
    parser.add_argument("--delay", type=float, default=1)
    parser.add_argument("--commit-every", type=int, default=50)
    parser.add_argument("--branch", default="master")
    parser.add_argument("--shard-size", type=int, default=SHARD_SIZE)

    args = parser.parse_args()

    if args.shard_size < 1:
        parser.error("--shard-size 必须大于 0")

    if args.commit_every < 0:
        parser.error("--commit-every 不能小于 0")

    global OUTPUT_DIR, PROCESSED_FILE

    OUTPUT_DIR = args.output_dir
    PROCESSED_FILE = args.processed_seeds

    shards = KeywordShards(
        OUTPUT_DIR,
        args.shard_size
    )

    # 兼容并迁移旧版单文件
    shards.migrate_legacy_file(args.legacy_json)

    seeds = load_seeds()

    processed_seeds, processed_queries = load_history()

    print(f"Seed 总数: {len(seeds)}")
    print(f"已完成 Seed: {len(processed_seeds)}")
    print(f"已调用查询: {len(processed_queries)}")

    completed_count = 0

    for index, seed in enumerate(seeds, 1):

        if seed in processed_seeds:
            print(f"[跳过] {seed}")
            continue

        print(f"\nSeed 进度: {index}/{len(seeds)}")

        success = collect_seed(
            seed,
            shards,
            processed_queries,
            args.gl,
            args.hl,
            args.delay
        )

        if not success:
            # 保存当前已经成功取得的关键词和查询记录
            shards.save()
            save_history(
                processed_seeds,
                processed_queries
            )
            continue

        processed_seeds.add(seed)

        shards.save()

        save_history(
            processed_seeds,
            processed_queries
        )

        completed_count += 1

        if (
            args.commit_every > 0
            and completed_count % args.commit_every == 0
        ):
            git_checkpoint(args.branch)

    # 结束时保存剩余进度
    shards.save()

    save_history(
        processed_seeds,
        processed_queries
    )

    git_checkpoint(args.branch)

    print("\n采集完成！")
    print(f"关键词总数: {len(shards.keywords)}")
    print(f"分片文件数: {len(shards.shards)}")
    print(f"已完成 Seed: {len(processed_seeds)}")


if __name__ == "__main__":
    main()
