import argparse
from datetime import datetime, timezone
import os
import re
import time
from google import genai
from google.genai import types

MAX_OUTPUT_TOKENS = 65536


def sanitize_filename(name: str) -> str:
  cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", name.strip())
  return cleaned[:50] or "article"


def count_english_words(text: str) -> int:
  return len(re.findall(r"\b[\w'-]+\b", text))


def call_gemini_with_retry(
    client: genai.Client,
    contents: str | list[types.Content],
    system_instruction: str,
    temperature: float = 0.75,
    max_retries: int = 5,
) -> types.GenerateContentResponse:
  delay = 2.0
  last_exc: Exception | None = None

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
      time.sleep(delay)
      delay = min(delay * 2, 30.0)

  raise RuntimeError(f"调用 Gemini API 失败（已重试 {max_retries} 次）: {last_exc}")


def generate_max_english_article(
    topic: str,
    target_words: int = 25000,
    max_continuations: int = 3,
) -> tuple[str, int]:
  api_key = os.environ.get("GEMINI_API_KEY")
  if not api_key:
    raise RuntimeError("缺少环境变量 GEMINI_API_KEY")

  client = genai.Client(api_key=api_key)

  system_instruction = (
      "You are an exhaustive long-form technical and analytical writer in English. "
      "Maximize depth, concrete examples, edge cases, comparisons, and detailed explanations. "
      "Never rush to a conclusion, never summarize early, and never use filler meta-commentary."
  )

  initial_prompt = f"""
Write a comprehensive, deeply detailed English article on the following topic:
Topic: {topic}
Target length: Maximize length, aiming for approximately {target_words} English words across the full piece.

Strict formatting and depth rules:
1. Write strictly in English.
2. Start with a strong main title (#) and a detailed multi-section structure (## and ###).
3. In every section, go deep into mechanics, concrete scenarios, step-by-step walkthroughs, trade-offs, failure modes, and actionable examples instead of high-level summaries.
4. Do NOT write a concluding summary or wrap-up section until the final part of the full article.
5. Output the article directly without introductory chat before the title.
"""

  first_resp = call_gemini_with_retry(
      client=client,
      contents=initial_prompt,
      system_instruction=system_instruction,
  )
  full_text = (first_resp.text or "").strip()
  if not full_text:
    raise RuntimeError("模型首次返回为空，未生成文章")

  # 若达到输出上限（MAX_TOKENS）或字数仍远低于目标，则继续续写
  for step in range(max_continuations):
    current_words = count_english_words(full_text)
    finish_reason = None
    if first_resp.candidates and first_resp.candidates[0].finish_reason:
      finish_reason = str(first_resp.candidates[0].finish_reason)

    should_continue = (
        "MAX_TOKENS" in str(finish_reason) or current_words < target_words * 0.85
    )
    if not should_continue:
      break

    tail_excerpt = full_text[-2500:]
    continuation_prompt = f"""
Continue writing the exact same English article seamlessly from where it stopped.
Current English word count so far: ~{current_words} words.
Remaining target: push total length as close to {target_words} English words as possible.

Rules for continuation:
1. Do NOT repeat the title or already-written sections.
2. Pick up naturally from the end of the excerpt below—even mid-sentence or mid-list if truncated.
3. Introduce new subtopics, deeper technical/practical analysis, real-world case studies, checklists, and edge cases.
4. Only add a final conclusion section on the very last continuation step (step {step + 1} of {max_continuations}).
5. Output only the continuation text in English.

Recent ending excerpt for context:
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

  total_words = count_english_words(full_text)
  return full_text, total_words


def main():
  parser = argparse.ArgumentParser(
      description="最大化生成英文长文并保存为 Markdown"
  )
  parser.add_argument(
      "--topic",
      type=str,
      default="Designing Resilient Distributed Systems and Automated Content Pipelines",
      help="英文文章主题",
  )
  parser.add_argument(
      "--target-words",
      type=int,
      default=25000,
      help="期望生成的英文单词目标量",
  )
  parser.add_argument(
      "--max-continuations",
      type=int,
      default=3,
      help="最大自动续写轮数",
  )
  parser.add_argument(
      "--out-dir",
      type=str,
      default="output",
      help="输出目录",
  )
  args = parser.parse_args()

  article, word_count = generate_max_english_article(
      topic=args.topic,
      target_words=args.target_words,
      max_continuations=args.max_continuations,
  )

  os.makedirs(args.out_dir, exist_ok=True)
  ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
  safe_topic = sanitize_filename(args.topic)
  filepath = os.path.join(args.out_dir, f"{ts}_{safe_topic}_{word_count}w.md")

  with open(filepath, "w", encoding="utf-8") as f:
    f.write(article + "\n")

  print(f"生成完成：共约 {word_count} 个英文单词，已保存至 {filepath}")


if __name__ == "__main__":
  main()
