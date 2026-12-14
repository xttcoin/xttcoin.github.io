
import requests
import xml.etree.ElementTree as ET
import json
import os
from datetime import datetime, timezone

# 采集国家
COUNTRIES = ["US",  "GB"]

# 数据文件
OUTPUT_FILE = "trends_keywords.json"

def today():
    return datetime.now(timezone.utc).date().isoformat()

def get_text(element, name):
    for child in element.iter():
        if child.tag.endswith(name):
            return child.text
    return None

# 读取历史数据
if os.path.exists(OUTPUT_FILE):
    try:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            old_data = json.load(f)

        if isinstance(old_data, dict):
            keywords = old_data.get("keywords", [])
        else:
            keywords = old_data

        if not isinstance(keywords, list):
            keywords = []

    except (json.JSONDecodeError, OSError):
        print("历史文件读取失败，停止运行以保护原数据")
        raise
else:
    keywords = []

# 建立索引：关键词 + 国家
keyword_index = {}

for item in keywords:
    key = (
        item.get("keyword", "").strip().casefold(),
        item.get("country", "").upper()
    )
    if key[0] and key[1]:
        keyword_index[key] = item

new_count = 0
update_count = 0
failed_countries = []

# 采集 Google Trends RSS
for country in COUNTRIES:

    url = "https://trends.google.com/trending/rss"

    try:
        response = requests.get(
            url,
            params={"geo": country},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=30
        )
        response.raise_for_status()

        root = ET.fromstring(response.content)

        for item in root.findall(".//item"):

            keyword = item.findtext("title")

            if not keyword:
                continue

            keyword = keyword.strip()
            if not keyword:
                continue

            key = (keyword.casefold(), country)

            traffic = get_text(item, "approx_traffic")

            published = item.findtext("pubDate")

            if key in keyword_index:
                # 更新已有关键词
                record = keyword_index[key]
                record["last_seen"] = today()
                record["traffic"] = traffic
                record["published"] = published
                update_count += 1

            else:
                # 保存全新的关键词
                record = {
                    "keyword": keyword,
                    "country": country,
                    "first_seen": today(),
                    "last_seen": today(),
                    "traffic": traffic,
                    "published": published,
                    "source": "Google Trends RSS"
                }

                keywords.append(record)
                keyword_index[key] = record
                new_count += 1

        print(f"{country}: 采集成功")

    except Exception as e:
        failed_countries.append(country)
        print(f"{country}: 采集失败: {e}")

# 按最近发现时间排序
keywords.sort(
    key=lambda x: x.get("last_seen", ""),
    reverse=True
)

# 保存历史数据库
data = {
    "updated_at": datetime.now(timezone.utc).isoformat(),
    "total": len(keywords),
    "new_count": new_count,
    "update_count": update_count,
    "failed_countries": failed_countries,
    "keywords": keywords
}

# 临时文件写入，成功后替换原文件
temp_file = OUTPUT_FILE + ".tmp"

with open(temp_file, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

os.replace(temp_file, OUTPUT_FILE)

print("=" * 40)
print("Google Trends 采集完成")
print("本次新增:", new_count)
print("本次更新:", update_count)
print("历史关键词总数:", len(keywords))
print("失败国家:", failed_countries)
print("保存文件:", OUTPUT_FILE)
