
import re
import csv
import sys
from pathlib import Path
from collections import Counter

import nltk
import spacy
from nltk.corpus import wordnet


BASE_DIR = Path(__file__).resolve().parent

ARTICLE_FILE = BASE_DIR / "input" / "article.txt"
KEYWORDS_FILE = BASE_DIR / "input" / "keywords.txt"
OUTPUT_DIR = BASE_DIR / "output"

OUTPUT_ARTICLE = OUTPUT_DIR / "optimized_article.txt"
OUTPUT_REPORT = OUTPUT_DIR / "keyword_report.csv"

# 每个段落最多分配多少个新关键词
MAX_KEYWORDS_PER_PARAGRAPH = 4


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
        print("请先运行：")
        print("python -m spacy download en_core_web_sm")
        sys.exit(1)


def normalize(text):
    return re.sub(r"\s+", " ", text.lower()).strip()


def contains_keyword(text, keyword):
    pattern = (
        r"(?<![a-zA-Z0-9_])"
        + re.escape(keyword)
        + r"(?![a-zA-Z0-9_])"
    )
    return bool(re.search(pattern, text, re.I))


def load_keywords():
    if not KEYWORDS_FILE.exists():
        raise FileNotFoundError(KEYWORDS_FILE)

    keywords = KEYWORDS_FILE.read_text(
        encoding="utf-8-sig"
    ).splitlines()

    result = []
    seen = set()

    for item in keywords:
        item = item.strip()

        if not item:
            continue

        key = normalize(item)

        if key not in seen:
            seen.add(key)
            result.append(item)

    return result


def load_article():
    if not ARTICLE_FILE.exists():
        raise FileNotFoundError(ARTICLE_FILE)

    return ARTICLE_FILE.read_text(
        encoding="utf-8-sig"
    ).strip()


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
                synonym = lemma.name().replace("_", " ").lower()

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


def paragraph_score(paragraph, features, nlp):
    paragraph_words = get_tokens(nlp, paragraph)

    keyword_words = features["words"]
    synonyms = features["synonyms"]

    if not keyword_words:
        return 0.0

    direct = len(keyword_words & paragraph_words)
    related = len(synonyms & paragraph_words)

    # 直接词汇匹配权重高于同义词匹配
    score = direct * 3 + related * 0.5

    # 关键词多个组成词都匹配时给予额外权重
    if len(keyword_words) > 1:
        coverage = direct / len(keyword_words)
        score += coverage * 2

    return score


def split_paragraphs(article):
    return [
        p.strip()
        for p in re.split(r"\n\s*\n", article)
        if p.strip()
    ]


def allocate_keywords(paragraphs, keywords, nlp):
    """
    将关键词分配给最相关的段落。
    同时考虑段落关键词数量，避免全部集中在一个段落。
    """

    assignments = {
        i: []
        for i in range(len(paragraphs))
    }

    features_map = {
        keyword: keyword_features(nlp, keyword)
        for keyword in keywords
    }

    # 优先处理已有关键词的情况
    pending = []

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

    # 先分配与文章最相关的关键词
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

    for keyword, scores in ranked:
        candidates = []

        for i, score in enumerate(scores):
            if len(assignments[i]) >= MAX_KEYWORDS_PER_PARAGRAPH:
                continue

            candidates.append((i, score))

        if not candidates:
            # 所有段落达到容量上限时，选择当前负载最低的段落
            candidates = [
                (i, scores[i])
                for i in range(len(paragraphs))
            ]

        # 综合相关度和当前段落负载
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


def build_integration_sentence(keywords):
    """
    将同一段落的关键词合并成一条补充表达。
    不对原文事实作未经证实的断言。
    """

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
            # 在对应主题段落内部补充，而不是追加到全文末尾
            addition = build_integration_sentence(pending)
            paragraph = paragraph.rstrip() + " " + addition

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
                    paragraph, keyword
                )
            })

    return "\n\n".join(result), report


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print("加载 NLP 模型...")
    nlp = initialize()

    print("读取文章和关键词...")
    article = load_article()
    keywords = load_keywords()

    paragraphs = split_paragraphs(article)

    if not paragraphs:
        raise ValueError("文章内容为空")

    print(f"文章段落数：{len(paragraphs)}")
    print(f"关键词数量：{len(keywords)}")

    print("正在分析段落与关键词的相关度...")
    assignments = allocate_keywords(
        paragraphs,
        keywords,
        nlp
    )

    print("正在融合关键词...")
    result, report = integrate(
        paragraphs,
        assignments
    )

    # 最终完整性检查
    for item in report:
        item["included"] = contains_keyword(
            result,
            item["keyword"]
        )

    OUTPUT_ARTICLE.write_text(
        result,
        encoding="utf-8"
    )

    with OUTPUT_REPORT.open(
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

    print("\n========== 处理完成 ==========")
    print(f"关键词总数：{len(keywords)}")
    print(f"成功包含：{included}")
    print(f"未包含：{len(keywords) - included}")

    print("\n段落关键词分布：")

    for index, items in assignments.items():
        names = [
            item["keyword"]
            for item in items
        ]

        print(
            f"第 {index + 1} 段："
            + (", ".join(names) if names else "无新增关键词")
        )

    print("\n输出文件：")
    print(OUTPUT_ARTICLE)
    print(OUTPUT_REPORT)


if __name__ == "__main__":
    main()
