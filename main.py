
import csv
import re
import sys
from pathlib import Path

try:
    import nltk
    import spacy
    from nltk.corpus import wordnet
except ImportError:
    print("请先安装依赖：pip install nltk spacy")
    sys.exit(1)


BASE_DIR = Path(__file__).resolve().parent
ARTICLE_FILE = BASE_DIR / "input" / "article.txt"
KEYWORDS_FILE = BASE_DIR / "input" / "keywords.txt"
OUTPUT_DIR = BASE_DIR / "output"

OUTPUT_ARTICLE = OUTPUT_DIR / "optimized_article.txt"
OUTPUT_REPORT = OUTPUT_DIR / "keyword_report.csv"


def initialize():
    """下载必要的 NLTK 数据并加载 spaCy。"""
    resources = [
        ("corpora/wordnet", "wordnet"),
        ("corpora/omw-1.4", "omw-1.4"),
        ("tokenizers/punkt", "punkt"),
    ]

    for path, package in resources:
        try:
            nltk.data.find(path)
        except LookupError:
            nltk.download(package, quiet=True)

    try:
        return spacy.load("en_core_web_sm")
    except OSError:
        print(
            "缺少 spaCy 英文模型，请运行：\n"
            "python -m spacy download en_core_web_sm"
        )
        sys.exit(1)


def normalize(text):
    return re.sub(r"\s+", " ", text.lower()).strip()


def contains_keyword(text, keyword):
    """按完整词组匹配，避免把 car 错判为 carpet。"""
    pattern = (
        r"(?<![a-zA-Z0-9_])"
        + re.escape(keyword)
        + r"(?![a-zA-Z0-9_])"
    )
    return re.search(pattern, text, re.IGNORECASE) is not None


def load_keywords():
    if not KEYWORDS_FILE.exists():
        raise FileNotFoundError(f"找不到关键词文件：{KEYWORDS_FILE}")

    keywords = [
        line.strip()
        for line in KEYWORDS_FILE.read_text(
            encoding="utf-8-sig"
        ).splitlines()
        if line.strip()
    ]

    # 去重，但保留原始顺序
    result = []
    seen = set()

    for keyword in keywords:
        key = normalize(keyword)
        if key not in seen:
            seen.add(key)
            result.append(keyword)

    return result


def load_article():
    if not ARTICLE_FILE.exists():
        raise FileNotFoundError(f"找不到文章文件：{ARTICLE_FILE}")

    return ARTICLE_FILE.read_text(encoding="utf-8-sig").strip()


def get_wordnet_lemmas(word):
    """获取 WordNet 中的同义词。"""
    results = set()

    for synset in wordnet.synsets(word):
        for lemma in synset.lemmas():
            candidate = lemma.name().replace("_", " ")
            if candidate.lower() != word.lower():
                results.add(candidate)

    return results


def get_document(nlp, text):
    return nlp(text)


def sentence_score(sentence, keyword, nlp):
    """简单判断关键词与句子的相关程度。"""
    doc = nlp(sentence)
    keyword_doc = nlp(keyword)

    if not doc or not keyword_doc:
        return 0

    sentence_words = {
        token.lemma_.lower()
        for token in doc
        if token.is_alpha
    }

    keyword_words = {
        token.lemma_.lower()
        for token in keyword_doc
        if token.is_alpha
    }

    if not keyword_words:
        return 0

    overlap = len(sentence_words & keyword_words)
    return overlap / len(keyword_words)


def make_addition(keyword):
    """
    生成保守的补充句。
    不虚构具体数据或事实，但也不能保证所有关键词
    在任何上下文中都能自然表达。
    """
    return (
        f"The topic of {keyword} is also relevant "
        f"to this discussion."
    )


def integrate_keyword(article, keyword, nlp):
    """
    尝试将关键词融入文章。
    先检查原文，再尝试词形匹配，最后添加补充句。
    """
    if contains_keyword(article, keyword):
        return article, "原文已包含"

    doc = nlp(article)
    sentences = [sent.text.strip() for sent in doc.sents]

    if not sentences:
        sentences = [article]

    # 找到与关键词最相关的句子
    best_index = -1
    best_score = 0

    for index, sentence in enumerate(sentences):
        score = sentence_score(sentence, keyword, nlp)

        if score > best_score:
            best_score = score
            best_index = index

    # 尝试在相关句子后增加关键词表达
    if best_index >= 0 and best_score > 0:
        sentences[best_index] = (
            sentences[best_index].rstrip()
            + f" This also relates to {keyword}."
        )

        result = " ".join(sentences)

        if contains_keyword(result, keyword):
            return result, "相关句后融合"

    # 无法找到相关句时，添加独立补充句
    result = article.rstrip() + "\n\n" + make_addition(keyword)

    if contains_keyword(result, keyword):
        return result, "新增补充句"

    raise RuntimeError(f"关键词融合失败：{keyword}")


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print("正在加载 spaCy 和 NLTK...")
    nlp = initialize()

    print("正在读取文章和关键词...")
    article = load_article()
    keywords = load_keywords()

    original_article = article
    report = []

    total = len(keywords)

    for index, keyword in enumerate(keywords, start=1):
        print(f"[{index}/{total}] 处理关键词：{keyword}")

        article, status = integrate_keyword(
            article,
            keyword,
            nlp
        )

        report.append({
            "keyword": keyword,
            "status": status,
            "included": contains_keyword(article, keyword)
        })

    # 最终检查
    for item in report:
        item["included"] = contains_keyword(
            article,
            item["keyword"]
        )

    OUTPUT_ARTICLE.write_text(
        article,
        encoding="utf-8"
    )

    with OUTPUT_REPORT.open(
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=["keyword", "status", "included"]
        )
        writer.writeheader()
        writer.writerows(report)

    included = sum(
        1 for item in report if item["included"]
    )

    print("\n处理完成")
    print(f"关键词总数：{total}")
    print(f"成功包含：{included}")
    print(f"未包含：{total - included}")
    print(f"文章输出：{OUTPUT_ARTICLE}")
    print(f"报告输出：{OUTPUT_REPORT}")


if __name__ == "__main__":
    main()
