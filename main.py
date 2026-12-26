import csv
import json
import re
from pathlib import Path
from collections import defaultdict

BASE_DIR = Path(__file__).resolve().parent

# 关键词来源：支持根目录 google_suggestions.json，
# 也支持 google_suggestions/001.json、002.json 等分片文件。
KEYWORDS_FILE = BASE_DIR / "google_suggestions.json"
KEYWORDS_DIR = BASE_DIR / "google_suggestions"

# 文章来源：扫描 output/ 下的 txt、md、html 文件；
# 自动跳过 output/optimized/，避免重复处理生成结果。
ARTICLE_DIR = BASE_DIR / "output"
OPTIMIZED_DIR = ARTICLE_DIR / "optimized"
REPORT_FILE = OPTIMIZED_DIR / "keyword_report.csv"

SUPPORTED_SUFFIXES = {".txt", ".md"}


def normalize(text):
    return re.sub(r"\s+", " ", str(text).lower()).strip()


def keyword_pattern(keyword):
    # 英文关键词按完整词边界匹配，避免把 cat 错认成 education 中的 cat。
    escaped = re.escape(keyword.strip())
    return re.compile(r"(?<![a-zA-Z0-9_])" + escaped + r"(?![a-zA-Z0-9_])", re.I)


def contains_keyword(text, keyword):
    return bool(keyword_pattern(keyword).search(text))


def extract_keywords(data):
    """兼容 JSON 数组、{'keywords': [...]}、{'suggestions': [...]} 等格式。"""
    if isinstance(data, list):
        values = data
    elif isinstance(data, dict):
        values = []
        for key in ("keywords", "suggestions", "data", "items"):
            if isinstance(data.get(key), list):
                values = data[key]
                break
        if not values:
            # 兼容 {"keyword": "..."} 形式
            if isinstance(data.get("keyword"), str):
                values = [data["keyword"]]
    else:
        values = []

    result = []
    for item in values:
        if isinstance(item, str):
            value = item.strip()
        elif isinstance(item, dict):
            value = str(item.get("keyword") or item.get("query") or "").strip()
        else:
            continue

        if value and len(value) <= 120:
            result.append(value)
    return result


def load_keywords():
    files = []
    if KEYWORDS_FILE.exists():
        files.append(KEYWORDS_FILE)
    if KEYWORDS_DIR.exists():
        files.extend(sorted(KEYWORDS_DIR.glob("*.json")))

    if not files:
        raise FileNotFoundError(
            "没有找到关键词文件。请放置 google_suggestions.json，"
            "或将 001.json、002.json 等分片放入 google_suggestions/ 目录。"
        )

    result = []
    seen = set()
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            values = extract_keywords(data)
        except Exception as exc:
            print(f"警告：读取关键词文件失败，已跳过 {path.name}：{exc}")
            continue

        for value in values:
            key = normalize(value)
            if key and key not in seen:
                seen.add(key)
                result.append(value)

    if not result:
        raise ValueError("关键词文件已找到，但没有读取到有效关键词。")
    return result


def load_articles():
    if not ARTICLE_DIR.exists():
        raise FileNotFoundError(f"文章目录不存在：{ARTICLE_DIR}")

    articles = []
    for path in sorted(ARTICLE_DIR.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        try:
            path.relative_to(OPTIMIZED_DIR)
            continue
        except ValueError:
            pass

        content = path.read_text(encoding="utf-8-sig").strip()
        if content:
            articles.append((path, content))

    if not articles:
        raise ValueError(
            f"在 {ARTICLE_DIR} 中没有找到非空的 txt 或 md 文章。"
        )
    return articles


def split_paragraphs(article):
    return [p.strip() for p in re.split(r"\n\s*\n", article) if p.strip()]


def words(text):
    return re.findall(r"[a-zA-Z0-9]+(?:['’-][a-zA-Z0-9]+)*", text.lower())


def auto_keyword_target(article, keyword_count):
    """
    根据文章长度自动计算目标数量。
    这是目标数量，不是每段固定数量；关键词库不足时以实际可用数量为上限。
    """
    word_count = len(words(article))

    if word_count < 150:
        target = 1
    elif word_count < 400:
        target = 2
    elif word_count < 800:
        target = 4
    elif word_count < 1500:
        target = 7
    else:
        target = min(30, max(8, word_count // 150))

    return min(target, keyword_count)


def keyword_score(paragraph, keyword):
    """简单、稳定的相关度排序；相关度只决定优先级，不再作为过滤门槛。"""
    p = set(words(paragraph))
    k = words(keyword)
    if not k:
        return 0.0

    if contains_keyword(paragraph, keyword):
        return 1000.0

    overlap = sum(1 for token in set(k) if token in p)
    coverage = overlap / max(1, len(set(k)))
    phrase_bonus = 2.0 if len(k) > 1 and all(token in p for token in k) else 0.0
    return coverage * 10 + phrase_bonus


def choose_keywords(article, keywords, target):
    already = [kw for kw in keywords if contains_keyword(article, kw)]
    already_norm = {normalize(kw) for kw in already}

    remaining_needed = max(0, target - len(already))
    candidates = [kw for kw in keywords if normalize(kw) not in already_norm]

    # 相关度高的优先；没有相关度的词也会进入候选队列，确保强制达到目标数量。
    candidates.sort(
        key=lambda kw: max(
            (keyword_score(p, kw) for p in split_paragraphs(article)),
            default=0.0
        ),
        reverse=True
    )
    selected = already + candidates[:remaining_needed]
    return selected, already_norm


def best_paragraph_index(paragraphs, keyword, loads):
    scores = [keyword_score(p, keyword) for p in paragraphs]
    # 相关度优先；相同相关度时分配给当前关键词较少的段落。
    return max(
        range(len(paragraphs)),
        key=lambda i: (scores[i] - loads[i] * 0.7, -loads[i])
    )


def make_addition(keyword):
    # 使用明确、语法完整的补充句；关键词保持原样，方便最终精确核验。
    return f"This section also discusses {keyword}."


def integrate_article(article, keywords):
    paragraphs = split_paragraphs(article)
    if not paragraphs:
        return article, [], 0

    target = auto_keyword_target(article, len(keywords))
    selected, already_norm = choose_keywords(article, keywords, target)

    assignments = defaultdict(list)
    loads = [0] * len(paragraphs)

    new_keywords = [
        kw for kw in selected
        if normalize(kw) not in already_norm
    ]

    for keyword in new_keywords:
        index = best_paragraph_index(paragraphs, keyword, loads)
        assignments[index].append(keyword)
        loads[index] += 1

    output_paragraphs = []
    for index, paragraph in enumerate(paragraphs):
        additions = assignments.get(index, [])
        if additions:
            # 分句插入在对应段落内部，不把关键词统一堆到全文末尾。
            paragraph = paragraph.rstrip() + " " + " ".join(
                make_addition(kw) for kw in additions
            )
        output_paragraphs.append(paragraph)

    result = "\n\n".join(output_paragraphs)

    # 最终核验：仅将确实出现在最终文章中的关键词计为成功。
    report = []
    for keyword in selected:
        included = contains_keyword(result, keyword)
        if normalize(keyword) in already_norm:
            status = "原文已包含"
        elif included:
            status = "强制插入成功"
        else:
            status = "插入失败"
        report.append({
            "keyword": keyword,
            "status": status,
            "included": included
        })

    success_count = sum(1 for row in report if row["included"])
    return result, report, success_count


def main():
    OPTIMIZED_DIR.mkdir(parents=True, exist_ok=True)

    print("正在读取关键词库……")
    keywords = load_keywords()
    print(f"读取到去重关键词：{len(keywords)}")

    print("正在扫描文章……")
    articles = load_articles()
    print(f"找到文章：{len(articles)} 篇")

    all_report = []
    total_target = 0
    total_success = 0

    for source_path, article in articles:
        target = auto_keyword_target(article, len(keywords))
        result, report, success = integrate_article(article, keywords)

        relative = source_path.relative_to(ARTICLE_DIR)
        output_path = OPTIMIZED_DIR / relative
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(result + "\n", encoding="utf-8")

        total_target += target
        total_success += success

        for row in report:
            all_report.append({
                "article": str(relative),
                **row
            })

        print(
            f"\n文章：{relative}\n"
            f"计划包含：{target} | 成功包含：{success} | "
            f"未包含：{max(0, target - success)}"
        )
        print(f"输出：{output_path}")

    with REPORT_FILE.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["article", "keyword", "status", "included"]
        )
        writer.writeheader()
        writer.writerows(all_report)

    print("\n========== 全部处理完成 ==========")
    print(f"文章数量：{len(articles)}")
    print(f"计划包含关键词总数：{total_target}")
    print(f"成功包含：{total_success}")
    print(f"未包含：{max(0, total_target - total_success)}")
    print(f"详细报告：{REPORT_FILE}")


if __name__ == "__main__":
    main()
