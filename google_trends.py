
import requests
import xml.etree.ElementTree as ET
import json
from datetime import datetime, timezone

COUNTRIES = ["US", "JP", "GB", "DE", "CA", "AU", "IN"]

def get_text(element, name):
    for child in element.iter():
        if child.tag.endswith(name):
            return child.text
    return None

results = []
seen = set()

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

            key = keyword.strip().lower()

            if key in seen:
                continue

            seen.add(key)

            results.append({
                "keyword": keyword.strip(),
                "country": country,
                "traffic": get_text(item, "approx_traffic"),
                "published": item.findtext("pubDate"),
                "source": "Google Trends RSS"
            })

    except Exception as e:
        print(country, "采集失败:", e)

data = {
    "updated_at": datetime.now(timezone.utc).isoformat(),
    "total": len(results),
    "keywords": results
}

with open("trends_keywords.json", "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print("采集完成:", len(results))
