import argparse
import os
import re
import sys
from pathlib import Path
from google import genai
from google.genai import types


def parse_keywords(raw_text: str) -> list[str]:
    """支持换行、中英文逗号、顿号或分号分隔关键词。"""
    parts = re.split(r"[\n,，、;；]+", raw_text)
    result: list[str] = []
    seen: set[str] = set()
    for item in parts:
        kw = item.strip()
        if kw and kw not in seen:
            seen.add(kw)
            result.append(kw)
    return result


def weave_keywords(
    article: str,
    keywords: list[str],
    model: str = "gemini-3.1-flash-lite",
    temperature: float = 0.6,
) -> str:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("缺少环境变量 GEMINI_API_KEY")

    if not article.strip():
        raise ValueError("文章文件内容为空")
    if not keywords:
        raise ValueError("关键词文件内容为空")

    system_instruction = (
        "你是一位资深中文编辑。你的任务是将给定的关键词自然融入用户提供的文章中。\n"
        "要求：\n"
        "1. 语境贴合：根据段落语义顺理成章地带出关键词，禁止生硬拼凑、强行转折或机械堆砌。\n"
        "2. 保留原意与结构：尽量保留原文的核心观点、语气和段落结构，仅做必要的润色与衔接。\n"
        "3. 完整覆盖：确保每个目标关键词都至少自然出现一次；若原词已存在且自然，可保留或微调。\n"
        "4. 纯净输出：直接输出修改后的完整文章，不要添加解释、前缀或总结。"
    )

    prompt = (
        f"【待融入关键词】\n{', '.join(keywords)}\n\n"
        f"【原文章】\n{article}"
    )

    with genai.Client(api_key=api_key) as client:
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=temperature,
            ),
        )

    if not response.text:
        raise RuntimeError("模型未返回有效文本")

    return response.text.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="在 GitHub Actions 中融合文章 txt 与关键词 txt")
    parser.add_argument("-a", "--article", required=True, type=Path, help="文章 txt 路径")
    parser.add_argument("-k", "--keywords", required=True, type=Path, help="关键词 txt 路径")
    parser.add_argument("-o", "--output", required=True, type=Path, help="输出 txt 路径")
    parser.add_argument("-m", "--model", default="gemini-3.8-flash", help="Gemini 模型")
    parser.add_argument("--temperature", type=float, default=0.6, help="采样温度")
    args = parser.parse_args()

    try:
        article_text = args.article.read_text(encoding="utf-8")
        keywords_list = parse_keywords(args.keywords.read_text(encoding="utf-8"))
        merged_text = weave_keywords(
            article=article_text,
            keywords=keywords_list,
            model=args.model,
            temperature=args.temperature,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(merged_text, encoding="utf-8")
    except Exception as exc:
        print(f"处理失败：{exc}", file=sys.stderr)
        sys.exit(1)

    print(f"已生成结果文件：{args.output}")


if __name__ == "__main__":
    main()
