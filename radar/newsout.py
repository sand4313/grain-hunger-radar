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


def _radar_box(latest):
    """A small link back to the Radar's own data: the Black Sea read and the corridor counts."""
    bs = ((latest or {}).get("black_sea") or {}).get("read") or {}
    counts = ((latest or {}).get("corridors") or {}).get("counts") or {}
    if not bs and not counts:
        return ""
    lvl = int(bs.get("level") or 0)
    out = ['<section class="rbox" aria-label="From the Radar"><h2>From the Radar</h2>']
    if bs:
        out.append(f'<p class="rstat"><span class="pill l{lvl}">{e(bs.get("status", ""))}</span>'
                   f'<span class="muted">Black Sea, {e(bs.get("as_of", ""))}</span></p>'
                   f'<p class="rhead"><a href="./#blacksea">{e(bs.get("headline", ""))}</a></p>')
    if counts:
        order = [("open", "open"), ("limited", "limited"), ("disrupted", "disrupted"), ("stopped", "all but stopped"), ("closed", "closed")]
        cells = "".join(f'<li class="s-{k}"><b>{counts.get(k, 0)}</b> {lab}</li>' for k, lab in order if counts.get(k))
        out.append(f'<p class="rlab">Grain corridors today</p><ul class="rcounts">{cells}</ul>'
                   f'<p class="rlinks"><a href="./corridors.html">Open the corridor map</a></p>')
    out.append("</section>")
    return "".join(out)


def _story(r, big=False):
    desk = r["desk"]
    parts = [f'<li class="story{" major" if big else ""}">']
    if big:
        parts.append(f'<span class="desk">{e(DESK_NAMES.get(desk, desk))}</span>')
    parts.append(f'<a class="h" href="{e(r["url"])}" target="_blank" rel="noopener">{e(_head(r))}</a>')
    if r.get("what"):
        parts.append(f'<p class="what">{e(r["what"])}</p>')
    if big and r.get("why"):
        parts.append(f'<p class="why"><b>Why it matters.</b> {e(r["why"])}</p>')
    parts.append(f'<p class="src">{e(_sources(r, 3 if big else 2))} <time datetime="{r["time"]}" data-t="{r["time"]}"></time></p>')
    parts.append("</li>")
    return "".join(parts)


DESK_NAMES = {}


def render_page(ed, wk, cfg, latest=None):
    DESK_NAMES.update({k: v["name"] for k, v in cfg["desks"].items()})
    byid = {r["id"]: r for r in ed["ranked"]}
    upd = _when(ed["updated"])
    st = ed["stats"]
    meta = (f'{_long_date(upd)}. Updated <time datetime="{ed["updated"]}">{upd:%H:%M}</time> UTC from '
            f'{st["outlets"]} outlets; {st["stories"]} stories made the cut.')
    lead = ""
    if ed.get("lead"):
        lead = '<section class="brief"><h2>The day in brief</h2>' + "".join(f"<p>{e(s)}</p>" for s in ed["lead"]) + "</section>"
    tops = "".join(_story(byid[i], big=True) for i in ed["top"] if i in byid)
    desks = []
    for key, d in cfg["desks"].items():
        items = [byid[i] for i in ed["desks"].get(key, []) if i in byid]
        body = "".join(_story(r) for r in items) or '<li class="empty">Nothing big here in the last 24 hours.</li>'
        desks.append(f'<section class="deskp" id="{key}"><h2>{e(d["name"])}</h2><p class="blurb">{e(d["blurb"])}</p><ul>{body}</ul></section>')
    week = ""
    if wk and wk.get("top"):
        wl = ""
        if wk.get("lead"):
            wl = "".join(f"<p>{e(s)}</p>" for s in wk["lead"])
        rows = []
        for r in wk["top"]:
            days = len(r["days"])
            rows.append(f'<li><a class="h" href="{e(r["url"])}" target="_blank" rel="noopener">{e(_head(r))}</a>'
                        f'<p class="src">{e(DESK_NAMES.get(r["desk"], r["desk"]))}. {e(_sources(r))}. '
                        f'In the news {days} day{"s" if days != 1 else ""}.</p></li>')
        span = f'{wk["from"]} to {wk["to"]}' if wk["from"] != wk["to"] else wk["to"]
        week = (f'<section class="week" id="week"><div class="weekhead"><h2>This week</h2><p class="muted">{e(span)}. '
                f'Ranked by how big each story was and how many days it stayed in the news.</p></div>{wl}'
                f'<ol class="wlist">{"".join(rows)}</ol></section>')
    ai = ""
    if ed.get("written_by"):
        ai = " Headlines are rewritten and the short summaries written with AI, from the outlets' own headlines and teasers only; follow the link for the full story."
    tpl = (ROOT / "templates" / "news.html").read_text(encoding="utf-8")
    return (tpl.replace("__META__", meta).replace("__LEAD__", lead).replace("__TOPS__", tops)
            .replace("__RADAR__", _radar_box(latest)).replace("__DESKS__", "".join(desks)).replace("__WEEK__", week)
            .replace("__AI__", ai).replace("__SUBSCRIBE__", SUBSCRIBE).replace("__FEEDS__", str(ed.get("feeds_ok") or st["outlets"])))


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
                f"[Black Sea read]({SITE_URL}#blacksea) · [Corridor map]({SITE_URL}corridors.html)", ""]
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

    def item(r):
        return {"headline": _head(r), "what": r.get("what") or "", "why": r.get("why") or "", "url": r["url"],
                "sources": r["sources"][:5], "n_sources": r["n_sources"], "desk": r["desk"], "time": r["time"]}
    return {"date": ed["date"], "updated": ed["updated"], "lead": ed.get("lead", []),
            "top": [item(byid[i]) for i in ed["top"] if i in byid],
            "desks": {d: [item(byid[i]) for i in ids if i in byid] for d, ids in ed["desks"].items()},
            "week": [{"headline": _head(r), "url": r["url"], "desk": r["desk"], "days": len(r["days"]),
                      "sources": r["sources"][:5]} for r in (wk or {}).get("top", [])],
            "page": SITE_URL + "news.html"}


def publish(ed, wk, cfg, now):
    try:
        latest = json.load(open(ROOT / "data" / "latest.json", encoding="utf-8"))
    except (OSError, ValueError):
        latest = None
    site = ROOT / "site"
    site.mkdir(exist_ok=True)
    (site / "news.html").write_text(render_page(ed, wk, cfg, latest), encoding="utf-8")
    (site / "news.json").write_text(json.dumps(feed_json(ed, wk), ensure_ascii=False, indent=1), encoding="utf-8")
    briefs = ROOT / "briefs" / "daily"
    briefs.mkdir(parents=True, exist_ok=True)
    (briefs / f"{ed['date']}.md").write_text(render_markdown(ed, cfg, latest), encoding="utf-8")
    post_telegram(ed, cfg, latest)


def rebuild_from_disk():
    """Re-renders the Today page from the last saved edition, without fetching anything."""
    from radar.sources import feeds
    days = sorted((ROOT / "data" / "news").glob("20??-??-??.json"))
    if not days:
        return
    ed = json.load(open(days[-1], encoding="utf-8"))
    try:
        wk = json.load(open(ROOT / "data" / "news" / "week.json", encoding="utf-8"))
    except (OSError, ValueError):
        wk = None
    try:
        latest = json.load(open(ROOT / "data" / "latest.json", encoding="utf-8"))
    except (OSError, ValueError):
        latest = None
    (ROOT / "site" / "news.html").write_text(render_page(ed, wk, feeds.load_config(), latest), encoding="utf-8")
    (ROOT / "site" / "news.json").write_text(json.dumps(feed_json(ed, wk), ensure_ascii=False, indent=1), encoding="utf-8")
