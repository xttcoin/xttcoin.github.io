import re
import csv
import sys
import html
import json
import subprocess
from pathlib import Path
from nltk.corpus import wordnet
import nltk
import spacy

BASE_DIR = Path(__file__).resolve().parent
ARTICLE_DIR = BASE_DIR / "output"
LEGACY_ARTICLE_FILE = BASE_DIR / "input" / "article.txt"
KEYWORDS_JSON = BASE_DIR / "google_suggestions.json"
KEYWORDS_SHARD_DIR = BASE_DIR / "google_suggestions"
LEGACY_KEYWORDS_FILE = BASE_DIR / "input" / "keywords.txt"
OUTPUT_DIR = BASE_DIR / "output" / "optimized"


def initialize():
    resources = [("corpora/wordnet", "wordnet"), ("corpora/omw-1.4", "omw-1.4")]
    for path, package in resources:
        try:
            nltk.data.find(path)
        except LookupError:
            nltk.download(package, quiet=True)
    try:
        return spacy.load("en_core_web_sm")
    except OSError:
        print("缺少 spaCy 英文模型，请运行：python -m spacy download en_core_web_sm")
        sys.exit(1)


def normalize(text):
    return re.sub(r"\s+", " ", text.lower()).strip()


def contains_keyword(text, keyword):
    pattern = r"(?<![a-zA-Z0-9_])" + re.escape(keyword) + r"(?![a-zA-Z0-9_])"
    return bool(re.search(pattern, text, re.I))


def _clean_keywords(items):
    result, seen = [], set()
    for item in items:
        if not isinstance(item, str):
            continue
        item = item.strip().strip('"').strip("'")
        if not item:
            continue
        key = normalize(item)
        if key and key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _read_keyword_json(path):
    """兼容标准 JSON、JSONL，以及每行一个关键词的文本格式。"""
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return []

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # 兼容一行一个关键词，或逐行 JSON 字符串的文件。
        values = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if isinstance(item, str):
                    values.append(item)
                elif isinstance(item, list):
                    values.extend(item)
            except json.JSONDecodeError:
                values.append(line.strip('"\\\''))
        return values

    if isinstance(data, list):
        return data
    if isinstance(data, str):
        return [data]
    if isinstance(data, dict):
        for key in ("keywords", "suggestions", "items", "data", "results"):
            value = data.get(key)
            if isinstance(value, list):
                return value
            if isinstance(value, dict):
                for nested_key in ("keywords", "suggestions", "items"):
                    if isinstance(value.get(nested_key), list):
                        return value[nested_key]
    return []


def _project_roots():
    """从脚本目录、当前工作目录及其上级目录寻找仓库根目录。"""
    roots = []
    for base in (BASE_DIR, Path.cwd()):
        # 最多检查当前目录及两级上级，避免误扫整个系统磁盘。
        candidate = base
        for _ in range(3):
            if candidate not in roots:
                roots.append(candidate)
            if candidate.parent == candidate:
                break
            candidate = candidate.parent
    return roots


def load_keywords():
    collected = []
    checked = []
    roots = _project_roots()

    # 先按常规路径查找，再递归搜索同名文件，兼容脚本放在子目录的情况。
    candidate_files = []
    for root in roots:
        for candidate in (
            root / "google_suggestions.json",
            root / "google_suggestions",
            root / "input" / "keywords.txt",
        ):
            if candidate.is_file():
                candidate_files.append(candidate)
            elif candidate.is_dir() and candidate.name == "google_suggestions":
                candidate_files.extend(sorted(candidate.glob("*.json")))

    # 有些仓库将 main.py 放在 scripts/ 等子目录，关键词库仍在仓库根目录。
    for root in roots:
        try:
            candidate_files.extend(root.rglob("google_suggestions.json"))
            candidate_files.extend(root.rglob("google_suggestions/*.json"))
        except (PermissionError, OSError):
            pass

    unique_files = []
    seen_paths = set()
    for path in candidate_files:
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved in seen_paths or not path.is_file():
            continue
        # 避免扫描虚拟环境、Git 内部对象等无关目录。
        if any(part in {".git", ".venv", "venv", "node_modules", "__pycache__"} for part in path.parts):
            continue
        seen_paths.add(resolved)
        unique_files.append(path)

    for path in unique_files:
        checked.append(str(path))
        try:
            if path.suffix.lower() == ".txt":
                collected.extend(path.read_text(encoding="utf-8-sig").splitlines())
            else:
                collected.extend(_read_keyword_json(path))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            print(f"警告：关键词文件读取失败：{path}：{exc}")

    keywords = _clean_keywords(collected)
    if not keywords:
        locations = "\n".join(f"  - {x}" for x in checked) if checked else "  - 没有找到任何候选文件"
        raise FileNotFoundError(
            "没有读取到关键词。程序已检查以下位置：\n"
            f"{locations}\n"
            "请确认关键词文件已提交到 GitHub 仓库，并且文件内容是 JSON 数组、"
            "包含 keywords/suggestions/items 数组的 JSON 对象，或每行一个关键词的文本。"
        )
    print(f"关键词来源文件：{len(unique_files)} 个")
    return keywords


def load_articles():
    supported = {".txt", ".md"}
    files = []
    if ARTICLE_DIR.exists():
        files = sorted(p for p in ARTICLE_DIR.rglob("*")
                       if p.is_file() and p.suffix.lower() in supported
                       and OUTPUT_DIR not in p.parents)
    if not files and LEGACY_ARTICLE_FILE.exists():
        files = [LEGACY_ARTICLE_FILE]
    if not files:
        raise FileNotFoundError("output/ 中没有 .txt 或 .md 文章，也没有 input/article.txt")
    articles = []
    for path in files:
        content = path.read_text(encoding="utf-8-sig").strip()
        if content:
            articles.append((path, content))
    return articles


def get_tokens(nlp, text):
    doc = nlp(text)
    return {t.lemma_.lower() for t in doc if t.is_alpha and not t.is_stop}


def get_synonyms(words):
    found = set()
    for word in words:
        for synset in wordnet.synsets(word):
            for lemma in synset.lemmas():
                value = lemma.name().replace("_", " ").lower()
                if len(value) > 2:
                    found.add(value)
    return found


def keyword_features(nlp, keyword):
    words = get_tokens(nlp, keyword)
    return {"words": words, "synonyms": get_synonyms(words)}


def paragraph_score(paragraph, features, nlp):
    p_words = get_tokens(nlp, paragraph)
    words = features["words"]
    if not words:
        return 0.0
    direct = len(words & p_words)
    related = len(features["synonyms"] & p_words)
    score = direct * 3 + related * 0.5
    if len(words) > 1:
        score += (direct / len(words)) * 2
    return score


def split_paragraphs(article):
    return [p.strip() for p in re.split(r"\n\s*\n", article) if p.strip()]


def calculate_target(article, keywords):
    """按文章长度自动确定本篇需要处理的关键词数量。"""
    words = re.findall(r"\b[\w'-]+\b", article)
    count = len(words)
    if count < 150:
        ratio = 0.01
    elif count < 500:
        ratio = 0.018
    elif count < 1200:
        ratio = 0.022
    else:
        ratio = 0.025
    target = max(1, round(count * ratio)) if keywords else 0
    return min(target, len(keywords))


def allocate_keywords(paragraphs, keywords, nlp, target):
    assignments = {i: [] for i in range(len(paragraphs))}
    pending = []
    for keyword in keywords:
        found = next((i for i, p in enumerate(paragraphs) if contains_keyword(p, keyword)), None)
        if found is not None:
            assignments[found].append({"keyword": keyword, "status": "原文已包含"})
        else:
            pending.append(keyword)

    # 已经在原文中的词也计入目标数量；新增词按相关度排序，达到目标即停止。
    existing_count = sum(len(v) for v in assignments.values())
    need = max(0, target - existing_count)
    features = {k: keyword_features(nlp, k) for k in pending}
    ranked = []
    for keyword in pending:
        scores = [paragraph_score(p, features[keyword], nlp) for p in paragraphs]
        ranked.append((keyword, scores))
    ranked.sort(key=lambda x: max(x[1], default=0), reverse=True)

    for keyword, scores in ranked[:need]:
        # 不设置段落容量上限；优先相关度高且当前分配较少的段落。
        best = max(range(len(paragraphs)), key=lambda i: (scores[i] - len(assignments[i]) * 0.25, -len(assignments[i])))
        assignments[best].append({"keyword": keyword, "status": "待融合"})
    return assignments


def build_integration_sentence(keywords):
    if len(keywords) == 1:
        return f"This section also considers {keywords[0]}."
    if len(keywords) == 2:
        joined = f"{keywords[0]} and {keywords[1]}"
    else:
        joined = ", ".join(keywords[:-1]) + f", and {keywords[-1]}"
    return f"Related topics discussed here include {joined}."


def integrate(paragraphs, assignments):
    output, report = [], []
    for index, paragraph in enumerate(paragraphs):
        items = assignments[index]
        existing = [x["keyword"] for x in items if x["status"] == "原文已包含"]
        pending = [x["keyword"] for x in items if x["status"] == "待融合"]
        if pending:
            paragraph = paragraph.rstrip() + " " + build_integration_sentence(pending)
        output.append(paragraph)
        for keyword in existing:
            report.append({"keyword": keyword, "status": "原文已包含", "paragraph": index + 1, "included": True})
        for keyword in pending:
            report.append({"keyword": keyword, "status": "段落内补充", "paragraph": index + 1, "included": contains_keyword(paragraph, keyword)})
    return "\n\n".join(output), report


def save_html(article_text, destination):
    """保存完整、可直接用浏览器打开的 HTML 页面。"""
    paragraphs = [p.strip() for p in article_text.split("\n\n") if p.strip()]
    body = "\n".join(f"    <p>{html.escape(p)}</p>" for p in paragraphs)
    document = f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Optimized Article</title>
  <style>
    body {{ max-width: 860px; margin: 40px auto; padding: 0 22px; color: #222; background: #fff; font: 17px/1.85 Arial, sans-serif; }}
    article {{ overflow-wrap: anywhere; }}
    p {{ margin: 0 0 1.25em; }}
  </style>
</head>
<body>
  <main><article>
{body}
  </article></main>
</body>
</html>
'''
    destination.parent.mkdir(parents=True, exist_ok=True)
    # 立即写入临时文件，再原子替换，避免中途失败留下半份 HTML。
    temp = destination.with_suffix(destination.suffix + ".tmp")
    temp.write_text(document, encoding="utf-8")
    temp.replace(destination)


def save_report(report, report_path):
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["keyword", "status", "paragraph", "included"])
        writer.writeheader()
        writer.writerows(report)



def run_git(args, cwd):
    """执行 Git 命令；失败时返回清晰错误，避免误报已推送。"""
    result = subprocess.run(
        ["git", *args], cwd=str(cwd), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    if result.returncode != 0:
        raise RuntimeError(f"Git 命令失败：git {' '.join(args)}\n{result.stdout.strip()}")
    return result.stdout.strip()


def commit_and_push_outputs(html_path, report_path):
    """每完成一篇文章，就提交并推送该篇 HTML 和关键词报告。"""
    # 定位真正的 Git 仓库根目录，兼容 main.py 放在子目录。
    try:
        repo_root = Path(run_git(["rev-parse", "--show-toplevel"], BASE_DIR)).resolve()
    except RuntimeError as exc:
        raise RuntimeError(
            "文章已保存到本地，但当前目录不是 Git 仓库，无法推送到 GitHub。\n"
            "请在 GitHub Actions checkout 后运行，或在本地仓库目录运行。\n" + str(exc)
        )

    remote = run_git(["remote", "get-url", "origin"], repo_root)
    if not remote:
        raise RuntimeError("文章已保存到本地，但 Git 仓库没有 origin 远程地址，无法推送。")

    # GitHub Actions 与普通本地 Git 均可使用；Actions 需要 checkout 持有写入凭据。
    run_git(["config", "user.name", "github-actions[bot]"], repo_root)
    run_git(["config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], repo_root)

    files = [html_path, report_path]
    relative_files = []
    for file_path in files:
        if file_path.exists():
            relative_files.append(str(file_path.resolve().relative_to(repo_root)))
    if not relative_files:
        print("没有可提交的输出文件。")
        return

    run_git(["add", "--", *relative_files], repo_root)
    # 没有暂存区变更时，不创建空提交。
    diff = subprocess.run(
        ["git", "diff", "--cached", "--quiet"], cwd=str(repo_root)
    )
    if diff.returncode == 0:
        print("Git：输出文件没有变化，无需重复提交。")
        return
    if diff.returncode != 1:
        raise RuntimeError("检查 Git 暂存区状态失败。")

    message = f"Add optimized HTML: {html_path.stem}"
    run_git(["commit", "-m", message], repo_root)
    # HEAD 会推送当前 checkout 的分支，适用于 master/main 等分支名。
    output = run_git(["push", "origin", "HEAD"], repo_root)
    print("GitHub 推送成功：" + (output or "; ".join(relative_files)))

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print("加载 NLP 模型...")
    nlp = initialize()
    print("读取关键词库和文章...")
    keywords = load_keywords()
    articles = load_articles()
    print(f"关键词库数量：{len(keywords)}")
    # 已生成对应 HTML 的文章视为完成；再次运行时自动跳过，避免重复融合。
    pending_articles = []
    skipped = 0
    for source_path, article in articles:
        html_path = OUTPUT_DIR / f"{source_path.stem}.html"
        if html_path.exists():
            skipped += 1
            print(f"跳过已融合文章：{source_path.name}（{html_path.name} 已存在）")
            continue
        pending_articles.append((source_path, article))

    print(f"发现文章：{len(articles)} 篇 | 已融合跳过：{skipped} 篇 | 本次待处理：{len(pending_articles)} 篇")

    for number, (source_path, article) in enumerate(pending_articles, 1):
        print(f"\n[{number}/{len(pending_articles)}] 正在处理：{source_path.name}")
        paragraphs = split_paragraphs(article)
        if not paragraphs:
            print("跳过：文章内容为空")
            continue

        target = calculate_target(article, keywords)
        assignments = allocate_keywords(paragraphs, keywords, nlp, target)
        result, report = integrate(paragraphs, assignments)
        for item in report:
            item["included"] = contains_keyword(result, item["keyword"])

        # 每篇文章融合完成后立即保存 HTML；下一篇失败不会影响已保存的文件。
        html_path = OUTPUT_DIR / f"{source_path.stem}.html"
        report_path = OUTPUT_DIR / f"{source_path.stem}_keyword_report.csv"
        save_html(result, html_path)
        save_report(report, report_path)
        print(f"已保存 HTML：{html_path}")
        # 每篇完成后立即独立提交并推送，后续文章失败也不会丢失已推送成果。
        commit_and_push_outputs(html_path, report_path)

        included = sum(1 for item in report if item["included"])
        inserted = sum(1 for item in report if item["included"] and item["status"] == "段落内补充")
        print(f"计划包含：{target} | 成功包含：{included} | 新增融合：{inserted}")

    print(f"\n全部处理结束。HTML 文件目录：{OUTPUT_DIR}")


if __name__ == "__main__":
    main()
