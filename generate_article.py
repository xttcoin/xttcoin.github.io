import argparse
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from google import genai
from google.genai import types

MAX_OUTPUT_TOKENS = 65536

DEFAULT_KEYWORDS_URL = (
    "https://raw.githubusercontent.com/xttcoin/"
    "xttcoin.github.io/master/trends_keywords.json"
)


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", name.strip())
    return cleaned[:80] or "article"


def count_english_words(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text))


def load_keyword_records(local_file: str, remote_url: str) -> list[dict]:
    """优先读取仓库内的 JSON；文件不存在时再读取 GitHub raw URL。"""
    data = None
    path = Path(local_file)

    if path.exists():
        print(f"读取本地关键词文件：{path}")
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        print(f"本地文件不存在，从 GitHub 下载：{remote_url}")
        response = requests.get(
            remote_url,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()

    # 兼容 {"keywords": [...]} 和直接 [...] 两种 JSON 格式
    if isinstance(data, dict):
        records = data.get("keywords", [])
    elif isinstance(data, list):
        records = data
    else:
        raise ValueError("trends_keywords.json 格式不正确：必须是 JSON 对象或数组")

    if not isinstance(records, list):
        raise ValueError("JSON 中的 keywords 字段必须是数组")

    normalized = []
    for item in records:
        if isinstance(item, str):
            keyword = item.strip()
            country = ""
            traffic = ""
        elif isinstance(item, dict):
            keyword = str(item.get("keyword", "")).strip()
            country = str(item.get("country", "")).strip()
            traffic = str(item.get("traffic", "") or "").strip()
        else:
            continue

        if keyword:
            normalized.append({
                "keyword": keyword,
                "country": country,
                "traffic": traffic,
            })

    if not normalized:
        raise ValueError("关键词文件中没有找到可用关键词")

    return normalized


def load_used_keywords(history_file: str) -> set[str]:
    path = Path(history_file)
    if not path.exists():
        return set()

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {str(x).casefold() for x in data}
        if isinstance(data, dict):
            return {str(x).casefold() for x in data.get("used", [])}
    except (json.JSONDecodeError, OSError):
        raise RuntimeError(f"关键词历史文件无法读取：{history_file}")

    return set()


def save_used_keywords(history_file: str, used: set[str]) -> None:
    path = Path(history_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(used),
        "used": sorted(used),
    }
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp_path.replace(path)


def select_keyword(records: list[dict], used: set[str]) -> dict:
    available = [
        item for item in records
        if f'{item["country"]}|{item["keyword"]}'.casefold() not in used
    ]

    if not available:
        raise RuntimeError(
            "所有关键词都已经使用过。请更新 trends_keywords.json，"
            "或检查 used_keywords.json。"
        )

    # 优先从近期采集的关键词中随机选择，避免总是使用列表第一条
    selected = random.choice(available)
    return selected


def call_gemini_with_retry(
    client: genai.Client,
    contents: str,
    system_instruction: str,
    temperature: float = 0.8,
    max_retries: int = 5,
) -> types.GenerateContentResponse:
    delay = 2.0
    last_exc = None

    for attempt in range(max_retries):
        try:
            return client.models.generate_content(
                model="gemini-3.1-flash-lite",
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=temperature,
                    max_output_tokens=MAX_OUTPUT_TOKENS,
                ),
            )
        except Exception as exc:
            last_exc = exc
            if attempt == max_retries - 1:
                break
            print(f"Gemini 调用失败，第 {attempt + 1} 次重试：{exc}")
            time.sleep(delay)
            delay = min(delay * 2, 30.0)

    raise RuntimeError(f"调用 Gemini API 失败（已重试 {max_retries} 次）: {last_exc}")


def get_existing_titles(out_dir: str, limit: int = 80) -> list[str]:
    """读取已生成 Markdown 的标题，尽量避免重复选题。"""
    folder = Path(out_dir)
    if not folder.exists():
        return []

    files = sorted(
        folder.glob("*.md"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    titles = []
    for file in files[:limit]:
        try:
            content = file.read_text(encoding="utf-8", errors="ignore")
            match = re.search(r"(?m)^#\s+(.+)$", content)
            if match:
                titles.append(match.group(1).strip())
        except OSError:
            continue

    return titles


def generate_topic(
    client: genai.Client,
    keyword_record: dict,
    existing_titles: list[str],
) -> str:
    keyword = keyword_record["keyword"]
    country = keyword_record.get("country") or "Not specified"
    traffic = keyword_record.get("traffic") or "Not specified"

    system_instruction = (
        "You are an expert English-language editorial strategist. "
        "Turn a search keyword into one specific, useful, researchable article topic. "
        "Avoid generic SEO titles, keyword stuffing, fabricated claims, and clickbait."
    )

    previous = "\n".join(f"- {title}" for title in existing_titles) or "None"

    prompt = f"""
Create ONE original English article topic based on this search keyword.

KEYWORD: {keyword}
COUNTRY: {country}
TRENDING SEARCH TRAFFIC: {traffic}

Previously generated article titles (avoid repeating their subject and angle):
{previous}

Instructions:
1. First infer the likely search intent behind the keyword.
2. Choose one specific angle that can provide real value to readers.
3. Do not merely turn the keyword into a generic title.
4. Avoid angles already covered by the previous titles.
5. Make the topic focused enough for one substantial article.
6. Do not invent current facts, statistics, events, or predictions.
7. If the keyword is ambiguous, choose the most plausible interpretation
   and make the topic clear.
8. Return only the final topic in English, preferably as one clear article title.
9. Do not include explanations, numbering, quotation marks, or Markdown fences.
"""

    response = call_gemini_with_retry(
        client=client,
        contents=prompt,
        system_instruction=system_instruction,
        temperature=0.9,
    )

    topic = (response.text or "").strip()
    topic = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", topic).strip()
    topic = topic.strip('"\'“”‘’')

    if not topic:
        raise RuntimeError("Gemini 没有生成有效的文章话题")

    return topic


def generate_max_english_article(
    client: genai.Client,
    topic: str,
    target_words: int = 25000,
    max_continuations: int = 3,
) -> tuple[str, int]:
    system_instruction = (
        "You are an exhaustive long-form technical and analytical writer in English. "
        "Write original, useful, evidence-aware content. "
        "Maximize depth, concrete examples, edge cases, comparisons, and detailed explanations. "
        "Never rush to a conclusion, never summarize early, and never use filler meta-commentary. "
        "Do not invent statistics, quotations, sources, or events."
    )

    initial_prompt = f"""
Write a comprehensive, deeply detailed English article on the following topic:

Topic: {topic}

Target length: Aim for approximately {target_words} English words across the full piece.

Strict formatting and depth rules:
1. Write strictly in English.
2. Start with a strong main title (#) and a detailed multi-section structure (## and ###).
3. Address the topic directly and satisfy the likely reader intent.
4. In every section, provide concrete explanations, examples, comparisons,
   practical scenarios, trade-offs, and limitations.
5. Avoid repeating the same ideas in different words.
6. Distinguish verified facts from estimates, interpretations, and uncertainty.
7. Do not invent data, quotations, sources, or claims about current events.
8. Do NOT write a concluding summary or wrap-up section until the final part.
9. Output the article directly without introductory chat before the title.
"""

    first_resp = call_gemini_with_retry(
        client=client,
        contents=initial_prompt,
        system_instruction=system_instruction,
    )

    full_text = (first_resp.text or "").strip()
    if not full_text:
        raise RuntimeError("模型首次返回为空，未生成文章")

    for step in range(max_continuations):
        current_words = count_english_words(full_text)
        finish_reason = None

        if first_resp.candidates and first_resp.candidates[0].finish_reason:
            finish_reason = str(first_resp.candidates[0].finish_reason)

        should_continue = (
            "MAX_TOKENS" in str(finish_reason)
            or current_words < target_words * 0.85
        )

        if not should_continue:
            break

        tail_excerpt = full_text[-2500:]
        continuation_prompt = f"""
Continue writing the exact same English article seamlessly from where it stopped.

Current English word count so far: approximately {current_words}.
Remaining target: push total length as close to {target_words} words as possible.

Rules:
1. Do NOT repeat the title or already-written sections.
2. Pick up naturally from the end of the excerpt below.
3. Introduce genuinely new subtopics, deeper analysis, practical examples,
   edge cases, and useful explanations.
4. Avoid padding and repetition.
5. Only add a final conclusion section on the very last continuation step
   (step {step + 1} of {max_continuations}).
6. Output only the continuation text in English.

Recent ending excerpt:
---
{tail_excerpt}
---
"""

        cont_resp = call_gemini_with_retry(
            client=client,
            contents=continuation_prompt,
            system_instruction=system_instruction,
        )
        cont_text = (cont_resp.text or "").strip()
        if not cont_text:
            break

        joiner = "\n\n" if full_text.endswith((".", "!", "?", '"', "'", "\n")) else " "
        full_text = f"{full_text}{joiner}{cont_text}"
        first_resp = cont_resp

    return full_text, count_english_words(full_text)


def main():
    parser = argparse.ArgumentParser(
        description="从 Google Trends JSON 自动选关键词、策划话题并生成英文文章"
    )
    parser.add_argument("--topic", type=str, default=None,
                        help="手动指定话题；指定后跳过关键词读取和话题策划")
    parser.add_argument("--keywords-file", default="trends_keywords.json",
                        help="本地关键词 JSON 文件")
    parser.add_argument("--keywords-url", default=DEFAULT_KEYWORDS_URL,
                        help="本地文件不存在时使用的 GitHub Raw URL")
    parser.add_argument("--history-file", default="used_keywords.json",
                        help="已使用关键词记录文件")
    parser.add_argument("--target-words", type=int, default=25000,
                        help="英文单词目标量")
    parser.add_argument("--max-continuations", type=int, default=3,
                        help="最大自动续写轮数")
    parser.add_argument("--out-dir", default="output",
                        help="文章输出目录")
    args = parser.parse_args()

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("缺少环境变量 GEMINI_API_KEY")

    client = genai.Client(api_key=api_key)

    selected_record = None
    used = load_used_keywords(args.history_file)

    if args.topic:
        topic = args.topic.strip()
        print(f"使用手动指定话题：{topic}")
    else:
        records = load_keyword_records(args.keywords_file, args.keywords_url)
        selected_record = select_keyword(records, used)

        print("本次选择关键词：", selected_record["keyword"])
        print("国家：", selected_record.get("country") or "未指定")
        print("热度：", selected_record.get("traffic") or "未指定")

        existing_titles = get_existing_titles(args.out_dir)
        topic = generate_topic(client, selected_record, existing_titles)
        print("Gemini 生成的话题：", topic)

    article, word_count = generate_max_english_article(
        client=client,
        topic=topic,
        target_words=args.target_words,
        max_continuations=args.max_continuations,
    )

    os.makedirs(args.out_dir, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    safe_topic = sanitize_filename(topic)
    filepath = os.path.join(
        args.out_dir,
        f"{timestamp}_{safe_topic}_{word_count}w.md",
    )

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(article.rstrip() + "\n")

    # 文章成功写入后才标记关键词已使用，避免失败时丢失关键词
    if selected_record:
        used_key = (
            f'{selected_record.get("country", "")}|'
            f'{selected_record["keyword"]}'
        ).casefold()
        used.add(used_key)
        save_used_keywords(args.history_file, used)

    print("=" * 50)
    print("生成完成")
    print("关键词：", selected_record["keyword"] if selected_record else "手动指定")
    print("话题：", topic)
    print("英文单词数：", word_count)
    print("文章保存位置：", filepath)
    print("已使用关键词记录：", args.history_file)


if __name__ == "__main__":
    main()
