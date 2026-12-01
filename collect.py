"""feeds.yaml のソースを集めて site/data.json を作る。

GitHub Actions から定期実行される。1つのソースが失敗しても全体は止めない。
"""
from __future__ import annotations

import calendar
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser
import yaml

ROOT = Path(__file__).resolve().parent.parent
FEEDS = ROOT / "feeds.yaml"
OUT = ROOT / "site" / "data.json"
JST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; geo-news/1.0)"


def source_url(src: dict) -> str:
    if "url" in src:
        return src["url"]
    if "google" in src:
        q = urllib.parse.quote(src["google"] + " when:7d")
        return f"https://news.google.com/rss/search?q={q}&hl=ja&gl=JP&ceid=JP:ja"
    if "google_en" in src:
        q = urllib.parse.quote(src["google_en"] + " when:7d")
        return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    raise ValueError(f"ソースの書き方が正しくありません: {src}")


def clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def norm_title(t: str) -> str:
    return re.sub(r"[\s\W_]+", "", t).lower()[:60]


def parse_entry(e, src_name: str, is_google: bool) -> dict | None:
    title = clean(e.get("title", ""))
    link = e.get("link", "")
    if not title or not link:
        return None
    publisher = src_name
    # Googleニュースはタイトル末尾に「 - 媒体名」が付く
    if is_google:
        src_tag = e.get("source")
        if src_tag and getattr(src_tag, "title", None):
            publisher = src_tag.title
        m = re.match(r"^(.*)\s[-–]\s([^-–]+)$", title)
        if m:
            title = m.group(1).strip()
            publisher = publisher if publisher != src_name else m.group(2).strip()
    t = e.get("published_parsed") or e.get("updated_parsed")
    ts = calendar.timegm(t) if t else int(time.time())
    summary = "" if is_google else clean(e.get("summary", ""))[:160]
    return {
        "id": hashlib.md5(link.encode()).hexdigest()[:12],
        "title": title,
        "link": link,
        "source": publisher,
        "ts": ts,
        "summary": summary,
    }


def collect(config: dict) -> dict:
    settings = config.get("settings", {})
    keep_days = int(settings.get("keep_days", 7))
    max_n = int(settings.get("max_per_category", 80))
    cutoff = time.time() - keep_days * 86400

    out_cats, report = [], []
    for cat in config["categories"]:
        items, seen_links, seen_titles = [], set(), set()
        for src in cat.get("sources", []):
            is_google = "google" in src or "google_en" in src
            name = src.get("name") or src.get("google") or src.get("url")
            try:
                url = source_url(src)
                feed = feedparser.parse(url, agent=UA, request_headers={"Accept-Language": "ja,en"})
                if feed.bozo and not feed.entries:
                    raise RuntimeError(str(feed.get("bozo_exception", "読み込み失敗")))
                n = 0
                for e in feed.entries:
                    item = parse_entry(e, name, is_google)
                    if not item or item["ts"] < cutoff:
                        continue
                    nt = norm_title(item["title"])
                    if item["link"] in seen_links or nt in seen_titles:
                        continue
                    seen_links.add(item["link"])
                    seen_titles.add(nt)
                    items.append(item)
                    n += 1
                report.append(f"  OK  [{cat['title']}] {name}: {n}件")
            except Exception as ex:  # 1ソースの失敗で全体を止めない
                report.append(f"  NG  [{cat['title']}] {name}: {ex}")
        items.sort(key=lambda x: x["ts"], reverse=True)
        out_cats.append({
            "id": cat["id"],
            "title": cat["title"],
            "icon": cat.get("icon", ""),
            "items": items[:max_n],
        })
    print("\n".join(report))
    return {
        "updated": datetime.now(JST).strftime("%Y-%m-%d %H:%M"),
        "categories": out_cats,
    }


def main() -> int:
    config = yaml.safe_load(FEEDS.read_text(encoding="utf-8"))
    data = collect(config)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    total = sum(len(c["items"]) for c in data["categories"])
    print(f"合計 {total} 件を書き出しました → {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
