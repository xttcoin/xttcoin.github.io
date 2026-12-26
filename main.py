
import re
import csv
import json
import sys
from pathlib import Path

import nltk
import spacy
from nltk.corpus import wordnet


# =========================
# 路径配置
# =========================

BASE_DIR = Path(__file__).resolve().parent

# 关键词：GitHub 仓库根目录
KEYWORDS_FILE = BASE_DIR / "google_suggestions.json"

# 原始文章：output 目录
ARTICLE_DIR = BASE_DIR / "output"

# 优化后的文章和报告
RESULT_DIR = ARTICLE_DIR / "optimized"

# 每个段落最多分配多少个新关键词
MAX_KEYWORDS_PER_PARAGRAPH = 4

# 支持的文章格式
ARTICLE_EXTENSIONS = {".txt", ".md"}


# =========================
# 初始化
# =========================

def initialize():
    resources = [
        ("corpora/wordnet", "wordnet"),
        ("corpora/omw-1.4", "omw-1.4"),
    ]

    for path, package in resources:
        try:
            nltk.data.find(path)
        except LookupError:
            nltk.download(package, quiet=True)

    try:
        return spacy.load("en_core_web_sm")
    except OSError:
        print("请先安装 spaCy 英文模型：")
        print("python -m spacy download en_core_web_sm")
        sys.exit(1)


# =========================
# 文本处理
# =========================

def normalize(text):
    return re.sub(r"\s+", " ", text.lower()).strip()


def contains_keyword(text, keyword):
    pattern = (
        r"(?<![a-zA-Z0-9_])"
        + re.escape(keyword)
        + r"(?![a-zA-Z0-9_])"
    )

    return bool(re.search(pattern, text, re.I))


# =========================
# 读取 JSON 关键词
# =========================

def load_keywords():
    if not KEYWORDS_FILE.exists():
        raise FileNotFoundError(
            f"找不到关键词文件：{KEYWORDS_FILE}"
        )

    with KEYWORDS_FILE.open(
        "r",
        encoding="utf-8-sig"
    ) as f:
        data = json.load(f)

    # 兼容 {"keywords": [...]} 格式
    if isinstance(data, dict):
        data = data.get("keywords", [])

    if not isinstance(data, list):
        raise ValueError(
            "google_suggestions.json 必须是关键词数组"
        )

    result = []
    seen = set()

    for item in data:
        if not isinstance(item, str):
            continue

        item = item.strip()

        if not item:
            continue

        key = normalize(item)

        if key not in seen:
            seen.add(key)
            result.append(item)

    print(f"读取关键词数量：{len(result)}")

    return result


# =========================
# 读取 output 目录中的文章
# =========================

def load_articles():
    if not ARTICLE_DIR.exists():
        raise FileNotFoundError(
            f"找不到文章目录：{ARTICLE_DIR}"
        )

    articles = []

    for file in sorted(ARTICLE_DIR.iterdir()):

        if not file.is_file():
            continue

        if file.suffix.lower() not in ARTICLE_EXTENSIONS:
            continue

        # 避免把以前生成的优化文章再次当作原文
        if file.stem.lower().startswith("optimized_"):
            continue

        content = file.read_text(
            encoding="utf-8-sig"
        ).strip()

        if not content:
            print(f"跳过空文章：{file.name}")
            continue

        articles.append({
            "path": file,
            "content": content
        })

    if not articles:
        raise ValueError(
            f"{ARTICLE_DIR} 中没有找到 .txt 或 .md 文章"
        )

    print(f"找到文章数量：{len(articles)}")

    return articles


# =========================
# NLP 词汇分析
# =========================

def get_tokens(nlp, text):
    doc = nlp(text)

    return {
        token.lemma_.lower()
        for token in doc
        if token.is_alpha and not token.is_stop
    }


def get_synonyms(words):
    result = set()

    for word in words:
        for synset in wordnet.synsets(word):
            for lemma in synset.lemmas():
                synonym = (
                    lemma.name()
                    .replace("_", " ")
                    .lower()
                )

                if len(synonym) > 2:
                    result.add(synonym)

    return result


def keyword_features(nlp, keyword):
    words = get_tokens(nlp, keyword)
    synonyms = get_synonyms(words)

    return {
        "words": words,
        "synonyms": synonyms
    }


# =========================
# 段落相关度计算
# =========================

def paragraph_score(paragraph, features, nlp):
    paragraph_words = get_tokens(nlp, paragraph)

    keyword_words = features["words"]
    synonyms = features["synonyms"]

    if not keyword_words:
        return 0.0

    direct = len(keyword_words & paragraph_words)
    related = len(synonyms & paragraph_words)

    score = direct * 3 + related * 0.5

    if len(keyword_words) > 1:
        coverage = direct / len(keyword_words)
        score += coverage * 2

    return score


# =========================
# 拆分文章段落
# =========================

def split_paragraphs(article):
    return [
        p.strip()
        for p in re.split(r"\n\s*\n", article)
        if p.strip()
    ]


# =========================
# 分配关键词
# =========================

def allocate_keywords(paragraphs, keywords, nlp):

    assignments = {
        i: []
        for i in range(len(paragraphs))
    }

    features_map = {
        keyword: keyword_features(nlp, keyword)
        for keyword in keywords
    }

    pending = []

    # 优先识别原文已经包含的关键词
    for keyword in keywords:
        found = False

        for i, paragraph in enumerate(paragraphs):
            if contains_keyword(paragraph, keyword):

                assignments[i].append({
                    "keyword": keyword,
                    "status": "原文已包含"
                })

                found = True
                break

        if not found:
            pending.append(keyword)

    # 计算每个关键词与段落的相关度
    ranked = []

    for keyword in pending:

        features = features_map[keyword]

        scores = [
            paragraph_score(p, features, nlp)
            for p in paragraphs
        ]

        ranked.append((keyword, scores))

    ranked.sort(
        key=lambda x: max(x[1], default=0),
        reverse=True
    )

    # 分配到最相关的段落
    for keyword, scores in ranked:

        candidates = []

        for i, score in enumerate(scores):
            if len(assignments[i]) >= MAX_KEYWORDS_PER_PARAGRAPH:
                continue

            candidates.append((i, score))

        if not candidates:
            candidates = [
                (i, scores[i])
                for i in range(len(paragraphs))
            ]

        best_index = max(
            candidates,
            key=lambda x: (
                x[1] - len(assignments[x[0]]) * 0.8,
                -len(assignments[x[0]])
            )
        )[0]

        assignments[best_index].append({
            "keyword": keyword,
            "status": "待融合"
        })

    return assignments


# =========================
# 构建关键词融合句
# =========================

def build_integration_sentence(keywords):

    if not keywords:
        return ""

    if len(keywords) == 1:
        return (
            f"Related considerations include "
            f"{keywords[0]}."
        )

    if len(keywords) == 2:
        joined = f"{keywords[0]} and {keywords[1]}"

    else:
        joined = (
            ", ".join(keywords[:-1])
            + f", and {keywords[-1]}"
        )

    return f"Related considerations include {joined}."


# =========================
# 融合关键词
# =========================

def integrate(paragraphs, assignments):

    result = []
    report = []

    for index, paragraph in enumerate(paragraphs):

        items = assignments[index]

        existing = [
            item["keyword"]
            for item in items
            if item["status"] == "原文已包含"
        ]

        pending = [
            item["keyword"]
            for item in items
            if item["status"] == "待融合"
        ]

        if pending:
            addition = build_integration_sentence(
                pending
            )

            paragraph = (
                paragraph.rstrip()
                + " "
                + addition
            )

        result.append(paragraph)

        for keyword in existing:
            report.append({
                "keyword": keyword,
                "status": "原文已包含",
                "paragraph": index + 1,
                "included": True
            })

        for keyword in pending:
            report.append({
                "keyword": keyword,
                "status": "段落内融合",
                "paragraph": index + 1,
                "included": contains_keyword(
                    paragraph,
                    keyword
                )
            })

    return "\n\n".join(result), report


# =========================
# 处理单篇文章
# =========================

def process_article(article_info, keywords, nlp):

    article_path = article_info["path"]
    article = article_info["content"]

    print("\n" + "=" * 50)
    print(f"正在处理：{article_path.name}")

    paragraphs = split_paragraphs(article)

    if not paragraphs:
        print("文章没有有效段落，跳过")
        return

    print(f"段落数量：{len(paragraphs)}")
    print(f"关键词数量：{len(keywords)}")

    assignments = allocate_keywords(
        paragraphs,
        keywords,
        nlp
    )

    result, report = integrate(
        paragraphs,
        assignments
    )

    # 最终检查
    for item in report:
        item["included"] = contains_keyword(
            result,
            item["keyword"]
        )

    RESULT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    # 每篇文章独立生成文件
    output_article = (
        RESULT_DIR /
        f"{article_path.stem}_optimized.txt"
    )

    output_report = (
        RESULT_DIR /
        f"{article_path.stem}_keyword_report.csv"
    )

    output_article.write_text(
        result,
        encoding="utf-8"
    )

    with output_report.open(
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=[
                "keyword",
                "status",
                "paragraph",
                "included"
            ]
        )

        writer.writeheader()
        writer.writerows(report)

    included = sum(
        1 for item in report
        if item["included"]
    )

    print("\n处理完成")
    print(f"关键词总数：{len(keywords)}")
    print(f"成功包含：{included}")
    print(f"未包含：{len(keywords) - included}")

    print(f"优化文章：{output_article}")
    print(f"关键词报告：{output_report}")


# =========================
# 主程序
# =========================

def main():

    print("初始化 NLP...")
    nlp = initialize()

    print("\n读取 Google Suggest 关键词...")
    keywords = load_keywords()

    print("\n读取 output 目录文章...")
    articles = load_articles()

    print("\n开始批量处理文章...")

    for index, article in enumerate(articles, 1):

        print(
            f"\n文章进度：{index}/{len(articles)}"
        )

        process_article(
            article,
            keywords,
            nlp
        )

    print("\n" + "=" * 50)
    print("全部文章处理完成！")
    print(f"处理文章数：{len(articles)}")
    print(f"关键词数量：{len(keywords)}")
    print(f"结果目录：{RESULT_DIR}")


if __name__ == "__main__":
    main()
