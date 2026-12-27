from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import quote
import xml.etree.ElementTree as ET

# 自动识别 GitHub Actions 或本地运行时的仓库根目录
ROOT = Path(__file__).resolve().parent

# 网站域名：如使用自定义域名，请修改这里
BASE_URL = "https://xttcoin.github.io"

HTML_DIR = ROOT / "output" / "optimized"
SITEMAP_FILE = ROOT / "sitemap.xml"

NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
ET.register_namespace("", NS)

urlset = ET.Element(f"{{{NS}}}urlset")

if HTML_DIR.exists():
    html_files = sorted(HTML_DIR.rglob("*.html"))
else:
    html_files = []

for file in html_files:
    # ROOT 与 file 都是绝对路径，因此 relative_to 不会发生路径类型错误
    relative_path = file.resolve().relative_to(ROOT).as_posix()
    encoded_path = quote(relative_path, safe="/-_.~")
    url = f"{BASE_URL.rstrip('/')}/{encoded_path}"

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
