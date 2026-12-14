"""Reads the outlets' own RSS and Atom feeds listed in config/news.yaml.

Keeps only what a feed publishes for linking: headline, link, time and the outlet's short teaser.
Article text is never fetched or stored.

Check every feed:  python -m radar.sources.feeds --probe
"""
import calendar
import html
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import feedparser
import requests
import yaml

ROOT = Path(__file__).resolve().parents[2]
TAG = re.compile(r"<[^>]+>")
SPACE = re.compile(r"\s+")
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def load_config(path=None):
    return yaml.safe_load(open(path or ROOT / "config" / "news.yaml", encoding="utf-8"))


def clean(text, limit=None):
    text = SPACE.sub(" ", html.unescape(TAG.sub(" ", text or ""))).strip()
    if limit and len(text) > limit:
        cut = text[:limit].rsplit(" ", 1)[0]
        text = cut.rstrip(",;:-") + "…"
    return text


def _when(entry):
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        t = entry.get(key)
        if t:
            try:
                return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)
            except (OverflowError, ValueError):
                pass
    return None


def parse(content, feed, now=None):
    """Turns one feed's bytes into story dicts. Undated stories get the fetch time."""
    now = now or datetime.now(timezone.utc)
    parsed = feedparser.parse(content)
    out = []
    for e in parsed.entries:
        title = clean(e.get("title"))
        link = (e.get("link") or "").strip()
        if not title or not link.startswith("http"):
            continue
        when = _when(e) or now
        if when > now:  # some feeds stamp stories in the future
            when = now
        out.append({
            "title": title,
            "url": link,
            "teaser": clean(e.get("summary") or e.get("description"), 280),
            "time": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source": feed["name"],
            "feed": feed["id"],
            "weight": float(feed.get("weight", 1.0)),
            "desk_hint": feed.get("desk"),
            "lang": feed.get("lang", "en"),
        })
    return out


def _fetch_one(feed, timeout=25):
    t0 = time.time()
    for ua in (None, BROWSER_UA):  # some outlets refuse unknown agents
        try:
            r = requests.get(feed["url"], timeout=timeout,
                             headers={"User-Agent": ua or "GrainRadar/1.0 (+https://github.com/sand4313/grain-hunger-radar)",
                                      "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8"})
        except requests.RequestException as e:
            err = type(e).__name__
            continue
        if r.status_code != 200:
            err = f"HTTP {r.status_code}"
            continue
        items = parse(r.content, feed)
        if items:
            return feed, items, None, time.time() - t0
        err = "no stories in feed"
    return feed, [], err, time.time() - t0


def fetch_all(feeds, workers=12):
    """Fetches every feed in parallel. Returns (stories, status per feed id)."""
    stories, status = [], {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for feed, items, err, secs in pool.map(_fetch_one, feeds):
            status[feed["id"]] = {"ok": not err, "n": len(items), "error": err, "secs": round(secs, 1)}
            stories += items
    return stories, status


def probe():
    cfg = load_config()
    stories, status = fetch_all(cfg["feeds"])
    now = datetime.now(timezone.utc)
    by_feed = {}
    for s in stories:
        by_feed.setdefault(s["feed"], []).append(s)
    ok = 0
    for f in cfg["feeds"]:
        st = status[f["id"]]
        items = sorted(by_feed.get(f["id"], []), key=lambda s: s["time"], reverse=True)
        if st["ok"]:
            ok += 1
            newest = datetime.strptime(items[0]["time"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            age = (now - newest).total_seconds() / 3600
            day = sum(1 for s in items if (now - datetime.strptime(s["time"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() < 86400)
            print(f"OK   {f['id']:<22} {st['n']:>3} stories, {day:>3} in 24h, newest {age:5.1f}h ago | {items[0]['title'][:70]}")
        else:
            print(f"FAIL {f['id']:<22} {st['error']}")
    print(f"{ok}/{len(cfg['feeds'])} feeds working, {len(stories)} stories")
    if cfg.get("gdelt"):
        from radar.http import session
        from radar.sources import news
        try:
            arts = news._one(session(), cfg["gdelt"]["query"], cfg["gdelt"].get("timespan", "1d"))
            doms = {}
            for a in arts:
                doms[a.get("domain", "")] = doms.get(a.get("domain", ""), 0) + 1
            top = sorted(doms.items(), key=lambda kv: -kv[1])[:15]
            print(f"GDELT: {len(arts)} articles; top outlets: {top}")
            for a in arts[:8]:
                print("  ", a.get("domain"), "|", (a.get("title") or "")[:90])
        except RuntimeError as e:
            print(f"GDELT failed: {e}")


if __name__ == "__main__":
    if "--probe" in sys.argv:
        probe()
