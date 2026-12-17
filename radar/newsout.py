"""Publishes the news edition: the Today page, an email-ready brief, and (when set up) a Telegram post."""
import html
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
SITE_URL = "https://sand4313.github.io/grain-hunger-radar/"
SUBSCRIBE = "https://s-newsletter-769f65.beehiiv.com/subscribe"
ISO = "%Y-%m-%dT%H:%M:%SZ"
e = html.escape


def _when(iso):
    return datetime.strptime(iso, ISO)


def _long_date(d):
    return f"{d:%A} {d.day} {d:%B %Y}"


def _sources(r, limit=2):
    names = r["sources"][:limit]
    more = r["n_sources"] - len(names)
    s = ", ".join(names)
    return f"{s} and {more} more" if more > 0 else s


def _head(r):
    return r.get("ai_headline") or r["headline"]


def render_markdown(ed, cfg, latest=None):
    names = {k: v["name"] for k, v in cfg["desks"].items()}
    byid = {r["id"]: r for r in ed["ranked"]}
    d = datetime.strptime(ed["date"], "%Y-%m-%d")
    out = [f"# Grain Radar Daily: {_long_date(d)}", ""]
    if ed.get("lead"):
        out += [" ".join(ed["lead"]), ""]
    out += ["## Top stories", ""]
    for i in ed["top"]:
        r = byid.get(i)
        if not r:
            continue
        out.append(f"**{_head(r)}**  ")
        if r.get("what"):
            out.append(r["what"] + "  ")
        if r.get("why"):
            out.append(f"*Why it matters:* {r['why']}  ")
        out += [f"[{r['source']}]({r['url']}) · {_sources(r)}", ""]
    for key in cfg["desks"]:
        items = [byid[i] for i in ed["desks"].get(key, []) if i in byid]
        if not items:
            continue
        out += [f"## {names[key]}", ""]
        out += [f"- [{_head(r)}]({r['url']}) ({_sources(r)})" for r in items]
        out.append("")
    bs = ((latest or {}).get("black_sea") or {}).get("read") or {}
    if bs:
        out += ["## From the Radar", "", f"Black Sea: **{bs.get('status', '')}**. {bs.get('headline', '')}. "
                f"[Black Sea read]({SITE_URL}blacksea.html) · [Corridor map]({SITE_URL}corridors.html)", ""]
    out += [f"Full list, updated through the day: {SITE_URL}news.html", ""]
    return "\n".join(out)


def post_telegram(ed, cfg, latest=None):
    """Posts the morning edition to a Telegram channel once a day, if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set."""
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        return
    mark = ROOT / "data" / "news" / "telegram.json"
    try:
        last = json.load(open(mark)).get("date")
    except (OSError, ValueError):
        last = None
    if last == ed["date"] or _when(ed["updated"]).hour < 3:
        return
    byid = {r["id"]: r for r in ed["ranked"]}
    lines = [f"<b>Grain Radar Daily</b>, {_long_date(_when(ed['updated']))}", ""]
    if ed.get("lead"):
        lines += [e(" ".join(ed["lead"])), ""]
    for i in ed["top"]:
        r = byid.get(i)
        if r:
            lines.append(f"• <a href=\"{e(r['url'])}\">{e(_head(r))}</a>" + (f"\n{e(r['why'])}" if r.get("why") else ""))
    lines += ["", f"<a href=\"{SITE_URL}news.html\">All of today's stories</a>"]
    text = "\n".join(lines)[:4000]
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30,
                          json={"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True})
        r.raise_for_status()
        json.dump({"date": ed["date"]}, open(mark, "w"))
        print("telegram: posted")
    except requests.RequestException as ex:
        print(f"telegram: failed ({type(ex).__name__})", file=sys.stderr)


def feed_json(ed, wk):
    """A compact copy of the edition for other tools (Instagram or email automations): site/news.json."""
    byid = {r["id"]: r for r in ed["ranked"]}

    from radar import places

    def item(r):
        return {"headline": _head(r), "what": r.get("what") or "", "why": r.get("why") or "", "url": r["url"],
                "sources": r["sources"][:5], "n_sources": r["n_sources"], "desk": r["desk"], "time": r["time"],
                "countries": places.countries(r["headline"], r.get("teaser", ""))}
    return {"date": ed["date"], "updated": ed["updated"], "lead": ed.get("lead", []),
            "top": [item(byid[i]) for i in ed["top"] if i in byid],
            "desks": {d: [item(byid[i]) for i in ids if i in byid] for d, ids in ed["desks"].items()},
            "week": [{"headline": _head(r), "url": r["url"], "desk": r["desk"], "days": len(r["days"]),
                      "sources": r["sources"][:5]} for r in (wk or {}).get("top", [])],
            "stories": [item(r) for r in ed["ranked"]],
            "page": SITE_URL + "news.html"}


def publish(ed, wk, cfg, now):
    try:
        latest = json.load(open(ROOT / "data" / "latest.json", encoding="utf-8"))
    except (OSError, ValueError):
        latest = None
    site = ROOT / "site"
    site.mkdir(exist_ok=True)
    (site / "news.json").write_text(json.dumps(feed_json(ed, wk), ensure_ascii=False, indent=1), encoding="utf-8")
    from radar import site as reader
    reader.rebuild_news_pages()  # Today, News and Black Sea pages show the news
    briefs = ROOT / "briefs" / "daily"
    briefs.mkdir(parents=True, exist_ok=True)
    (briefs / f"{ed['date']}.md").write_text(render_markdown(ed, cfg, latest), encoding="utf-8")
    post_telegram(ed, cfg, latest)


def rebuild_from_disk():
    """Re-renders the pages that show news from the last saved edition, without fetching anything."""
    days = sorted((ROOT / "data" / "news").glob("20??-??-??.json"))
    if not days:
        return
    ed = json.load(open(days[-1], encoding="utf-8"))
    try:
        wk = json.load(open(ROOT / "data" / "news" / "week.json", encoding="utf-8"))
    except (OSError, ValueError):
        wk = None
    (ROOT / "site" / "news.json").write_text(json.dumps(feed_json(ed, wk), ensure_ascii=False, indent=1), encoding="utf-8")
    from radar import site as reader
    reader.rebuild_news_pages()
