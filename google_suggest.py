#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Google Autocomplete 长尾关键词采集器。pip install requests"""

import argparse
import csv
import json
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

API = "https://suggestqueries.google.com/complete/search"


def norm(s):
    return re.sub(r"\s+", " ", str(s)).strip().casefold()


def read_seeds(path):
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"找不到 {path}。请创建文件，每行写一个种子关键词。")
    result, seen = [], set()
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and norm(s) not in seen:
            result.append(s)
            seen.add(norm(s))
    return result


def load_old(path):
    p = Path(path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        rows = data.get("keywords", []) if isinstance(data, dict) else data
    except (OSError, ValueError):
        print(f"警告：旧文件 {path} 无法读取，将创建新文件。")
        return {}
    old = {}
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, str):
