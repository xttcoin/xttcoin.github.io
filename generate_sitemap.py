from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import quote
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
BASE_URL = "https://xttcoin.github.io"

HTML_DIR = ROOT / "output" / "optimized"
SITEMAP_FILE = ROOT / "sitemap.xml"

NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
ET.register_namespace("", NS)

urlset = ET.Element(f"{{{NS}}}urlset")

html_files = sorted(HTML_DIR.rglob("*.html")) if HTML_DIR.is_dir() else []

for file in html_files:
    # 只相对于 HTML_DIR 计算，不与仓库根目录比较，避免相对/绝对路径冲突
    relative_path = file.relative_to(HTML_DIR).as_posix()
    site_path = f"output/optimized/{relative_path}"
    encoded_path = quote(site_path, safe="/-_.~")
    url = f"{BASE_URL.rstrip('/')}/{encoded_path}"

    lastmod = datetime.fromtimestamp(
        file.stat().st_mtime,
        tz=timezone.utc
    ).date().isoformat()

    entry = ET.SubElement(urlset, f"{{{NS}}}url")
    ET.SubElement(entry, f"{{{NS}}}loc").text = url
    ET.SubElement(entry, f"{{{NS}}}lastmod").text = lastmod

tree = ET.ElementTree(urlset)
ET.indent(tree, space="  ")
tree.write(SITEMAP_FILE, encoding="utf-8", xml_declaration=True)

print(f"HTML 文件数量：{len(html_files)}")
print(f"Sitemap 已生成：{SITEMAP_FILE}")
