"total": len(processed),
        "processed_seeds": processed,
    }
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def suggest(session, query, hl, gl, timeout):
    r = session.get(
        API,
        params={"client": "firefox", "q": query, "hl": hl, "gl": gl},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=timeout,
    )
    r.raise_for_status()
    data = r.json()
    if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
        return [x.strip() for x in data[1] if isinstance(x, str) and x.strip()]
    return []


def save(path, records, gl, hl):
    payload = {
        "source": "Google Autocomplete",
        "country": gl,
        "language": hl,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(records),
        "keywords": records,
    }
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)

TRENDS_URL = (
    "https://raw.githubusercontent.com/xttcoin/"
    "xttcoin.github.io/refs/heads/master/trends_keywords1.json"
)


def read_seeds_from_url(url):
    response = requests.get(
        url,
        timeout=30,
        headers={"User-Agent": "Mozilla/5.0"}
    )
    response.raise_for_status()

    data = response.json()

    # 兼容 {"keywords": [...]} 和直接的数组格式
    rows = data.get("keywords", []) if isinstance(data, dict) else data

    seeds = []
    seen = set()
