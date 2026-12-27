
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import quote
import xml.etree.ElementTree as ET

# GitHub Pages 默认域名
BASE_URL = "https://xttcoin.github.io"

# HTML 文件所在目录
HTML_DIR = Path("output/optimized")

# sitemap 保存到仓库根目录
SITEMAP_FILE = Path("sitemap.xml")

NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
ET.register_namespace("", NS)

urlset = ET.Element(f"{{{NS}}}urlset")

html_files = sorted(HTML_DIR.rglob("*.html"))

for file in html_files:
    relative_path = file.relative_to(Path(".")).as_posix()
    encoded_path = quote(relative_path, safe="/-_.~")

    url = f"{BASE_URL}/{encoded_path}"

    lastmod = datetime.fromtimestamp(
        file.stat().st_mtime,
        tz=timezone.utc
    ).date().isoformat()

    item = ET.SubElement(urlset, f"{{{NS}}}url")
    ET.SubElement(item, f"{{{NS}}}loc").text = url
    ET.SubElement(item, f"{{{NS}}}lastmod").text = lastmod

tree = ET.ElementTree(urlset)
ET.indent(tree, space="  ")
tree.write(SITEMAP_FILE, encoding="utf-8", xml_declaration=True)

print(f"HTML 文件数量：{len(html_files)}")
print(f"Sitemap 已生成：{SITEMAP_FILE}")
