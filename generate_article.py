import argparse
from datetime import datetime, timezone
import os
import re
from google import genai
from google.genai import types


def sanitize_filename(name: str) -> str:
  cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", name.strip())
  return cleaned[:50] or "article"


def generate_article(topic: str, word_target: int = 8000) -> str:
  api_key = os.environ.get("GEMINI_API_KEY")
  if not api_key:
    raise RuntimeError("缺少环境变量 GEMINI_API_KEY")

  client = genai.Client(api_key=api_key)

  prompt = f"""
请围绕以下主题撰写一篇结构清晰、语言自然、信息翔实的文章：
主题：{topic}
目标长度：约 {word_target} 字左右

要求：
1. 包含一个吸引人的标题和清晰的副标题/小节划分。
2. 观点具体，避免空洞套话，适当使用要点或示例提升可读性。
3. 直接输出文章正文，不要附加多余的解释前缀。
"""

  response = client.models.generate_content(
      model="gemini-3.1-flash-lite",
      contents=prompt,
      config=types.GenerateContentConfig(
          system_instruction="你是一位专业的内容创作者，擅长写出条理清晰、实用易读的文章。",
          temperature=0.7,
          max_output_tokens=65536,
      ),
  )

  return (response.text or "").strip()


def main():
  parser = argparse.ArgumentParser(
      description="使用 Gemini 生成文章并保存为 Markdown"
  )
  parser.add_argument(
      "--topic",
      type=str,
      default="如何构建稳定可维护的自动化内容生成工作流",
      help="文章主题",
  )
  parser.add_argument(
      "--words",
      type=int,
      default=8000,
      help="目标字数",
  )
  parser.add_argument(
      "--out-dir",
      type=str,
      default="output",
      help="输出目录",
  )
  args = parser.parse_args()

  article = generate_article(topic=args.topic, word_target=args.words)
  if not article:
    raise RuntimeError("模型返回内容为空，未生成文章")

  os.makedirs(args.out_dir, exist_ok=True)
  ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
  safe_topic = sanitize_filename(args.topic)
  filepath = os.path.join(args.out_dir, f"{ts}_{safe_topic}.md")

  with open(filepath, "w", encoding="utf-8") as f:
    f.write(article + "\n")

  print(f"文章已生成并保存至: {filepath}")


if __name__ == "__main__":
  main()
