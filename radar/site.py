"""Builds the reader-facing site from the morning snapshot and the latest news edition.

Pages: Today (index.html), News, Map, Black Sea, Prices and Countries. The trader dashboard moves to
traders.html and the corridor map stays at corridors.html. Every page is plain HTML written here, so it
reads without scripts; small scripts add the live map, filters, search and the daily quiz.

Ukraine and the Black Sea lead every page: the strip at the top, the first map pin, the first rows of the
route board and the plate chain all start there.
"""
import hashlib
import html
import json
import re
from datetime import date, datetime
from pathlib import Path

from radar import places

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "templates"
SUBSCRIBE = "https://s-newsletter-769f65.beehiiv.com/subscribe"
BEEHIIV = "https://s-newsletter-769f65.beehiiv.com"

NAV = [("index.html", "Today", "today"), ("news.html", "News", "news"), ("map.html", "Map", "map"),
       ("blacksea.html", "Black Sea", "blacksea"), ("prices.html", "Prices", "prices"),
       ("countries.html", "Countries", "countries")]
ICON = {
    "today": '<path d="M5 4h11v16H7a2 2 0 0 1-2-2zM16 8h3v10a2 2 0 0 1-2 2M8 8h5M8 12h5M8 16h3"/>',
    "news": '<path d="M4 6h16M4 12h16M4 18h11"/>',
    "map": '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c3.2 3.4 3.2 13.6 0 17M12 3.5c-3.2 3.4-3.2 13.6 0 17"/>',
    "blacksea": '<path d="M3 16c2.2 0 2.2 2 4.5 2s2.3-2 4.5-2 2.3 2 4.5 2 2.3-2 4.5-2M6 14l1-5h10l1 5M12 9V4"/>',
    "prices": '<path d="M4 19h16M5 15l4-4 3 3 7-8"/>',
}
BRAND_SVG = ('<svg width="28" height="28" viewBox="0 0 26 26" aria-hidden="true"><path d="M3 20 C 9 4, 17 4, 23 20" '
             'fill="none" stroke="#F2C14E" stroke-width="2.6" stroke-linecap="round"/><circle cx="3" cy="20" r="2.6" '
             'fill="#F2C14E"/><circle cx="23" cy="20" r="2.6" fill="none" stroke="#EAF2F5" stroke-width="2"/></svg>')
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; base-uri 'self'; form-action 'none'")
STATUS_CLASS = {0: "open", 1: "limited", 2: "disrupted", 3: "stopped"}
BAND_COLOUR = {"Low": "#2F6A6B", "Watch": "#B9A04F", "Elevated": "#E39B3A", "Severe": "#F2704A", "Extreme": "#FF4D6A"}
DESK_ORDER = ["blacksea", "markets", "politics", "food"]
BOARD = [("ua_odesa_sea", "Odesa sea ports"), ("ua_danube", "Danube ports"), ("ua_constanta", "Via Constanța, Romania"),
         ("ua_rail_poland", "Rail to Poland"), ("ua_rail_hungary", "Rail to Hungary"), ("bosphorus", "Bosphorus"),
         ("suez_red_sea", "Suez and the Red Sea"), ("hormuz", "Strait of Hormuz"), ("panama", "Panama Canal")]
SEASON = {"DJF": "Dec to Feb", "JFM": "Jan to Mar", "FMA": "Feb to Apr", "MAM": "Mar to May", "AMJ": "Apr to Jun",
          "MJJ": "May to Jul", "JJA": "Jun to Aug", "JAS": "Jul to Sep", "ASO": "Aug to Oct", "SON": "Sep to Nov",
          "OND": "Oct to Dec", "NDJ": "Nov to Jan"}
PRICE_INFO = {
    "Wheat, US HRW": ("Wheat", "US hard red winter, a tonne", "Bread, flour and noodles start here."),
    "Maize": ("Corn", "US yellow corn, a tonne", "Mostly animal feed, so it reaches meat, eggs and milk."),
    "Sunflower oil": ("Sunflower oil", "a tonne", "Ukraine and Russia grow most of the world's sunflower oil."),
    "Urea": ("Urea fertiliser", "a tonne", "Nitrogen for next season's crops; much of it ships through Hormuz."),
    "DAP": ("DAP fertiliser", "a tonne", "Phosphate for next season's crops."),
}

e = html.escape


# ---------- small helpers ----------

def _embed(obj):
    return json.dumps(obj, ensure_ascii=False, default=str).replace("</", "<\\/")


def _mt(kt):
    if kt is None:
        return "—"
    if kt >= 10000:
        return f"{kt / 1000:.1f} Mt"
    return f"{kt / 1000:.2f} Mt" if kt >= 1000 else f"{kt:,.0f} kt"


def _pct(x, digits=0):
    if x is None:
        return "—"
    v = round(x * 100, digits)
    s = f"{abs(v):.{digits}f}%"
    return ("+" if v > 0 else "−" if v < 0 else "") + s


def _month(ym, short=False):
    try:
        d = datetime.strptime(ym[:7], "%Y-%m")
    except (TypeError, ValueError):
        return ym or ""
    return d.strftime("%b %Y" if short else "%B")


def _hhmm(iso):
    try:
        return datetime.strptime(iso[:16], "%Y-%m-%dT%H:%M").strftime("%H:%M UTC")
    except (TypeError, ValueError):
        return ""


def _long(d):
    try:
        x = datetime.strptime(d[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return d or ""
    return f"{x.day} {x.strftime('%B %Y')}"


def _first_sentences(text, limit=230):
    text = re.sub(r"\s+", " ", text or "").strip().rstrip("…").strip()
    if not text:
        return ""
    out = ""
    for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"])", text):
        if len(out) + len(s) + 1 > limit:
            break
        out = (out + " " + s).strip()
    if not out:
        cut = text[:limit].rsplit(" ", 1)[0]
        out = cut.rstrip(",;:") + "…"
    return out


def tidy(text):
    """Reader-friendly numbers in machine-written text: 4 December, November 2026, a true minus sign."""
    def day(m):
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return m.group(0)
        return f"{d.day} {d.strftime('%B')}"
    def month(m):
        try:
            return date(int(m.group(1)), int(m.group(2)), 1).strftime("%B %Y")
        except ValueError:
            return m.group(0)
    text = re.sub(r"\b(20\d\d)-(\d\d)-(\d\d)\b", day, text or "")
    text = re.sub(r"\b(20\d\d)-(\d\d)\b(?!-)", month, text)
    return re.sub(r"(?<![\w.])-(?=\d)", "−", text)


def _spark(values, w=260, h=56, colour="#F2C14E", label=""):
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    pts = [(round(i * (w - 8) / (len(vals) - 1) + 4, 1), round(h - 6 - (v - lo) / span * (h - 12), 1)) for i, v in enumerate(vals)]
    d = "M" + " L".join(f"{x},{y}" for x, y in pts)
    x, y = pts[-1]
    return (f'<svg class="spk" viewBox="0 0 {w} {h}" width="100%" height="{h}" preserveAspectRatio="none" role="img" '
            f'aria-label="{e(label)}"><path d="{d}" fill="none" stroke="{colour}" stroke-width="2.5" '
            f'stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>'
            f'<circle cx="{x}" cy="{y}" r="4" fill="{colour}"/></svg>')


def _short(iso):
    """4 Dec"""
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return ""
    return f"{d.day} {d.strftime('%b')}"


def _group_date(snap, key):
    for g in ((snap.get("black_sea") or {}).get("groups") or []):
        if g.get("key") == key:
            return ((g.get("dry_bulk_calls") or {}).get("latest")) or ""
    return ""


def _choke_date(snap, prefix):
    for c in ((snap.get("black_sea") or {}).get("chokepoints") or []):
        if c.get("name", "").startswith(prefix):
            return ((c.get("dry_bulk") or {}).get("latest")) or ""
    return ""


def _corridors(snap):
    return {c["id"]: c for c in ((snap.get("corridors") or {}).get("corridors") or [])}


def _key_number(read, word):
    for k in read.get("key_numbers") or []:
        if word.lower() in k.get("label", "").lower():
            return k
    return None


def _band_counts(snap):
    out = {}
    for c in snap.get("countries", []):
        out[c.get("risk_band")] = out.get(c.get("risk_band"), 0) + 1
    return out


# ---------- news ----------

def load_news():
    days = sorted((ROOT / "data" / "news").glob("20??-??-??.json"))
    ed = json.load(open(days[-1], encoding="utf-8")) if days else None
    try:
        wk = json.load(open(ROOT / "data" / "news" / "week.json", encoding="utf-8"))
    except (OSError, ValueError):
        wk = None
    return ed, wk


def _desk_names():
    try:
        import yaml
        cfg = yaml.safe_load(open(ROOT / "config" / "news.yaml", encoding="utf-8"))
        return {k: v["name"] for k, v in cfg.get("desks", {}).items()}
    except Exception:
        return {"markets": "Markets and prices", "blacksea": "Black Sea and shipping",
                "politics": "Politics and trade", "food": "Food and weather"}


def _sources(r, n=2):
    src = r.get("sources") or [r.get("source", "")]
    more = len(src) - n
    if more <= 0:
        return ", ".join(src[:n])
    return ", ".join(src[:n]) + f" and {more} more"


def _teaser(r):
    t = re.sub(r"\s+", " ", r.get("teaser") or "").strip()
    head = (r.get("headline") or "").lower()
    if not t or t.lower().startswith(head[:40]) or len(t) < 40:
        return ""
    return _first_sentences(t, 200)


def story(r, names):
    """One story as the pages show it."""
    return {"id": r.get("id"), "head": r.get("ai_headline") or r["headline"], "what": r.get("what") or _teaser(r),
            "why": r.get("why") or "", "written": bool(r.get("what")), "src": _sources(r), "n": r.get("n_sources", 1),
            "url": r["url"], "desk": r.get("desk", ""), "deskname": names.get(r.get("desk", ""), ""),
            "time": r.get("time", ""), "cards": r.get("cards") or [],
            "places": places.find(r["headline"], r.get("teaser", ""))}


BLACK_SEA = {"Odesa, Ukraine", "Danube ports", "Mykolaiv, Ukraine", "Constanța, Romania", "Bosphorus", "Kerch Strait",
             "Sea of Azov", "Novorossiysk, Russia", "Black Sea", "Ukraine", "Romania", "Bulgaria", "Moldova"}


def is_black_sea(s):
    return any(p["name"] in BLACK_SEA for p in s["places"])


def ordered_stories(ed, names):
    """The edition's stories, Ukraine and the Black Sea first, then the top stories, then the rest by rank."""
    if not ed:
        return []
    byid = {r["id"]: r for r in ed.get("ranked", [])}
    ukr = lambda r: any(p["name"] in BLACK_SEA for p in places.find(r["headline"], r.get("teaser", "")))
    first = [byid[i] for i in ed.get("top", []) if i in byid]
    rest = sorted((r for r in ed.get("ranked", []) if r["id"] not in set(ed.get("top", []))), key=lambda r: -r.get("rank", 0))
    lead = [r for r in first + rest if ukr(r)][:3]
    seen = {r["id"] for r in lead}
    out = lead + [r for r in first + rest if r["id"] not in seen]
    return [story(r, names) for r in out]


# ---------- shared page parts ----------

def masthead(current, depth=0):
    p = "../" * depth
    links = "".join(f'<a href="{p}{href}"{" class=t5" if key != "countries" else ""}'
                    f'{" aria-current=page" if key == current else ""}>{name}</a>' for href, name, key in NAV)
    links += f'<a href="{p}traders.html"{" aria-current=page" if current == "traders" else ""}>For traders</a>'
    return (f'<header class="mast"><div class="wrap"><a class="brand" href="{p}./">{BRAND_SVG}Grain Radar</a>'
            f'<nav class="pages" aria-label="Pages">{links}</nav><span class="asof" id="asof"></span>'
            f'<a class="mastlink" href="{SUBSCRIBE}" target="_blank" rel="noopener">Get the morning brief</a></div></header>')


def tabbar(current, depth=0):
    p = "../" * depth
    out = []
    for href, name, key in NAV[:5]:
        cur = ' aria-current="page"' if key == current else ""
        out.append(f'<a href="{p}{href}"{cur}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" '
                   f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICON[key]}</svg>{name}</a>')
    return '<nav class="tabbar" aria-label="Sections">' + "".join(out) + "</nav>"


def now_strip(snap, ed, depth=0):
    p = "../" * depth
    bs = ((snap.get("black_sea") or {}).get("read")) or {}
    cor = _corridors(snap)
    parts = []
    if bs:
        cls = STATUS_CLASS.get(bs.get("level"), "limited")
        parts.append(f'<a href="{p}blacksea.html"><span class="lab">Black Sea</span><span class="pill s-{cls}">{e(bs.get("status", ""))}</span></a>')
        ua = bs.get("ukraine") or {}
        if ua.get("ratio") is not None:
            if ua.get("ratio_basis") == "week" and ua.get("pace_days"):
                lab, val = f"Ukraine's pace, last {ua['pace_days'] // 7} weeks", f"{round(ua['ratio'] * 100)}% of last year's"
            else:
                lab, val = f"Ukraine shipped, to {_short(ua.get('date'))}", f"{round(ua['ratio'] * 100)}% of last year"
            parts.append(f'<a href="{p}blacksea.html"><span class="lab">{e(lab)}</span><b>{e(val)}</b></a>')
    for cid, label in (("hormuz", "Hormuz"), ("suez_red_sea", "Red Sea")):
        c = cor.get(cid)
        if c:
            parts.append(f'<a href="{p}corridors.html"><span class="lab">{label}</span><span class="pill s-{e(c["status"])}">{e(c["label"])}</span></a>')
    wheat = (snap.get("global_prices") or {}).get("Wheat, US HRW") or []
    if len(wheat) >= 2:
        ch = wheat[-1]["value"] / wheat[-2]["value"] - 1
        parts.append(f'<a href="{p}prices.html"><span class="lab">Wheat</span><b>${wheat[-1]["value"]:.0f}/t</b>'
                     f'<span class="muted">{_pct(ch)} in {_month(wheat[-1]["month"])[:3]}</span></a>')
    upd = _hhmm((ed or {}).get("updated", "")) if ed else ""
    when = f'<span class="upd">News updated {upd}</span>' if upd else ""
    return f'<div class="now"><div class="wrap hs">{"".join(parts)}{when}</div></div>'


def footer(depth=0, extra=""):
    p = "../" * depth
    return (f'<footer><div class="wrap">{extra}<p>Headlines link to the outlets that published them. Indicators are built '
            'from public data and can be wrong, late or incomplete. <b>Not investment or trading advice.</b></p>'
            '<p>Data: USDA FAS, World Bank, FAO, NOAA, IMF PortWatch, IPC via HDX HAPI, ReliefWeb and Ukraine\'s grain export reports.</p>'
            f'<p class="flinks"><a href="{p}traders.html">For traders</a><a href="{p}corridors.html">Corridor map</a>'
            f'<a href="{BEEHIIV}/method">Method</a><a href="{BEEHIIV}/terms">Terms</a><a href="{BEEHIIV}/privacy">Privacy</a>'
            f'<a href="{BEEHIIV}/disclaimer">Disclaimer</a></p></div></footer>')


def page(current, title, desc, body, snap, ed, script="", og="og/corridors-map.png"):
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="strict-origin-when-cross-origin">
<meta name="theme-color" content="#08202D">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:image" content="{og}">
<meta name="twitter:card" content="summary_large_image">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Schibsted+Grotesk:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<link rel="stylesheet" href="style.css">
<link rel="stylesheet" href="app.css">
</head>
<body class="app">
{masthead(current)}
{now_strip(snap, ed)}
<main class="wrap">
{body}
</main>
{footer()}
{tabbar(current)}
{script}
</body>
</html>
"""


# ---------- the live map (shared by Today and Map) ----------

def map_colours(snap):
    return {c["num"]: c.get("risk_band") for c in snap.get("countries", []) if c.get("num")}


def map_countries(snap):
    return {c["num"]: [c["iso3"], c["name"], c.get("risk"), c.get("risk_band")] for c in snap.get("countries", []) if c.get("num")}


def _xy(lon, lat):
    g = places._geo()["proj"]
    if lon < g["lon0"]:
        lon += 360
    return (round((lon - g["lon0"]) / (g["lon1"] - g["lon0"]) * 100, 2),
            round((g["lat1"] - lat) / (g["lat1"] - g["lat0"]) * 100, 2))


MAP_KEY = ('<ul class="key">' + "".join(f'<li><i style="background:{c}"></i>{b}</li>' for b, c in list(BAND_COLOUR.items())[:4])
           + '<li><i style="background:#1F4A5E"></i>Not scored</li></ul>')

MAP_JS = r"""
function drawMap(canvas, colours, onReady){
  const COL = {Low:'#2F6A6B', Watch:'#B9A04F', Elevated:'#E39B3A', Severe:'#F2704A', Extreme:'#FF4D6A'};
  let geo = null;
  function paint(){
    if (!geo) return;
    const r = canvas.getBoundingClientRect(), dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (!r.width) return;
    canvas.width = Math.round(r.width * dpr); canvas.height = Math.round(r.height * dpr);
    const ctx = canvas.getContext('2d'), cw = canvas.width / geo.cols, ch = canvas.height / geo.rows;
    const rad = Math.max(Math.min(cw, ch) * 0.4, 0.8);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const groups = {};
    for (const [i, j, n] of geo.dots) { const c = COL[colours[n]] || '#1F4A5E'; (groups[c] = groups[c] || []).push(i, j); }
    for (const c in groups) {
      ctx.fillStyle = c; ctx.beginPath(); const g = groups[c];
      for (let k = 0; k < g.length; k += 2) { const x = (g[k] + .5) * cw, y = (g[k + 1] + .5) * ch; ctx.moveTo(x + rad, y); ctx.arc(x, y, rad, 0, 6.2832); }
      ctx.fill();
    }
  }
  fetch(canvas.dataset.geo).then(r => r.json()).then(g => {
    geo = g; geo.at = {}; for (const [i, j, n] of g.dots) geo.at[i + ',' + j] = n;
    paint(); if (onReady) onReady(geo);
  }).catch(() => {});
  let t; addEventListener('resize', () => { clearTimeout(t); t = setTimeout(paint, 120); });
}
"""


def map_stage(pins_html="", tall=False):
    return (f'<div class="mapbox2{" tall" if tall else ""}"><div class="stage"><canvas id="dots" data-geo="static/geo.json" '
            f'aria-hidden="true"></canvas>{pins_html}</div></div>')


# ---------- Today ----------

def _bs_pin(snap):
    read = ((snap.get("black_sea") or {}).get("read")) or {}
    if not read:
        return None
    paras = read.get("paragraphs") or []
    x, y = _xy(30.73, 46.48)
    return {"id": "bs", "x": x, "y": y, "place": "Odesa, Ukraine", "head": read.get("headline", ""),
            "what": tidy(_first_sentences(paras[0] if paras else "", 240)),
            "why": "Ukraine is one of the world's biggest grain sellers. When its ports slow, buyers turn to Romania, Bulgaria, Russia and others.",
            "src": "Grain Radar's Black Sea read, " + _long(read.get("as_of", "")), "url": "blacksea.html", "own": True, "cards": []}


def pins(snap, stories, limit=8):
    out = []
    bp = _bs_pin(snap)
    if bp:
        out.append(bp)
    for s in stories:
        if len(out) >= limit:
            break
        for p in s["places"]:
            if p["lon"] is None:
                continue
            x, y = _xy(p["lon"], p["lat"])
            if any(abs(x - q["x"]) < 2.6 and abs(y - q["y"]) < 5.5 for q in out):
                continue
            out.append({"id": s["id"], "x": x, "y": y, "place": p["name"], "head": s["head"], "what": s["what"],
                        "why": s["why"], "src": s["src"], "url": s["url"], "own": False, "cards": s["cards"]})
            break
    for i, p in enumerate(out):
        p["top"] = i < 3
    return out


def _story_panel(p):
    if not p:
        return '<div class="story"><p class="muted">No stories yet today.</p></div>'
    why = f'<p class="why"><b>Why it matters.</b> {e(p["why"])}</p>' if p["why"] else ""
    link = (f'<a class="btn line" href="{e(p["url"])}">Open the Black Sea page</a>' if p["own"]
            else f'<a class="btn line" href="{e(p["url"])}" target="_blank" rel="noopener">Read the story</a>')
    cards = '<button class="btn gold" type="button" data-cards>Watch it in 4 cards</button>' if p["cards"] else ""
    return (f'<div class="story" id="panel" aria-live="polite"><p class="where"><svg width="14" height="14" viewBox="0 0 24 24" '
            f'aria-hidden="true"><path fill="currentColor" d="M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5z"/></svg>'
            f'<span>{e(p["place"])}</span></p><h2>{e(p["head"])}</h2>'
            + (f'<p class="what">{e(p["what"])}</p>' if p["what"] else "")
            + f'{why}<p class="src">{e(p["src"])}</p><div class="acts">{cards}{link}</div></div>')


def _board(snap, ids=BOARD, title="Grain route board", sub="Like an airport board, for the world's food."):
    cor = _corridors(snap)
    rows = []
    for cid, short in ids:
        c = cor.get(cid)
        if not c:
            continue
        note = _first_sentences(c.get("status_note", ""), 70)
        if not c.get("fresh", True):
            note = f"As of {_short(c.get('verified'))}: " + note
        rows.append(f'<li><span class="nm">{e(short)}</span><span class="nt">{e(note)}</span>'
                    f'<span class="flap s-{e(c["status"])}">{e(c["label"])}</span></li>')
    seen = sorted({cor[cid].get("verified") or "" for cid, _ in ids if cid in cor} - {""})
    checked = (f"Checked {_long(seen[0])}" if len(seen) == 1 else
               f"Checked {_short(seen[0])} to {_long(seen[-1])}" if seen else "")
    return (f'<section class="board" aria-labelledby="bh"><div class="sec" style="margin:0"><h2 id="bh">{e(title)}</h2>'
            f'<span class="muted">{e(checked)}</span></div><p class="muted" style="margin:4px 0 0">{e(sub)}</p>'
            f'<ul>{"".join(rows)}</ul><p style="margin:14px 0 0"><a class="gold" href="corridors.html" style="font-weight:700;text-decoration:none">'
            'Every route on the map</a></p></section>')


def _chain(snap):
    """From Odesa to your plate. Every reading carries the date it describes, so nothing old reads as now."""
    read = ((snap.get("black_sea") or {}).get("read")) or {}
    cor = _corridors(snap)
    ua = read.get("ukraine") or {}
    steps = []  # (step, when, reading, hot)
    if ua.get("total_kt") is not None:
        steps.append(("Farmers in Ukraine harvest and sell their grain", _short(ua.get("date")),
                      f"exports since July {_mt(ua['total_kt'])}, {_pct(ua.get('yoy'))} on last season", (ua.get("yoy") or 0) < -0.1))
    od = cor.get("ua_odesa_sea")
    if od:
        steps.append(("Ships load at Odesa, Chornomorsk and Pivdennyi", _short(od.get("verified")),
                      _first_sentences(od.get("status_note", ""), 120), od.get("level", 0) >= 2))
    ro = _key_number(read, "Romanian")
    if ro:
        steps.append(("Some grain goes by the Danube, rail and Romania instead", "Week to " + _short(_group_date(snap, "ro")),
                      tidy(f"Romanian ports {ro['value']}, {ro['sub']}"), False))
    bo = _key_number(read, "Bosphorus")
    if bo:
        steps.append(("Ships pass the Bosphorus to buyers in Egypt, Turkey and Asia", "Week to " + _short(_choke_date(snap, "Bosp")),
                      tidy(f"grain-type ships through the Bosphorus {bo['value']}, {bo['sub']}"), bool(bo.get("bad"))))
    wheat = (snap.get("global_prices") or {}).get("Wheat, US HRW") or []
    if len(wheat) >= 2:
        ch = wheat[-1]["value"] / wheat[-2]["value"] - 1
        steps.append(("Traders set the world price of wheat", _month(wheat[-1]["month"]),
                      f"${wheat[-1]['value']:.0f} a tonne, {'up' if ch > 0 else 'down'} {abs(ch) * 100:.0f}% on the month", ch > 0.03))
    fao = snap.get("fao_index") or []
    if len(fao) >= 2 and fao[-1].get("cereals"):
        pts = round(fao[-1]["cereals"] - fao[-2]["cereals"], 1)
        steps.append(("Mills buy, and bread and flour prices follow months later", _month(fao[-1]["month"]),
                      f"UN cereal price index {fao[-1]['cereals']:.1f}, {'up' if pts > 0 else 'down'} {abs(pts):.1f} points on the month",
                      pts / fao[-2]["cereals"] > 0.02))
    items = "".join(f'<li><div class="n"><b class="{"hot" if hot else ""}">{i}</b><i></i></div><div class="t"><p class="st">{e(st)}</p>'
                    f'<p class="nw{" hot" if hot else ""}"><b>{e(when)}:</b> {e(now[:1].upper() + now[1:])}</p></div></li>'
                    for i, (st, when, now, hot) in enumerate(steps, 1))
    return ('<section class="panel chainwide" aria-labelledby="ch"><h2 id="ch" style="font-size:26px;font-weight:800">From Odesa to your plate</h2>'
            '<p class="muted" style="margin:6px 0 0">How Ukraine\'s grain reaches the world, and the latest reading for each step, with its date.</p>'
            f'<ol class="chain" style="grid-template-columns:repeat({len(steps)},minmax(0,1fr))">{items}</ol></section>')


def _numbers(snap):
    read = ((snap.get("black_sea") or {}).get("read")) or {}
    lm = ((read.get("ukraine") or {}).get("last_month")) or {}
    out = []
    if lm.get("ratio") is not None:
        out.append(f'<div class="panel"><h3 style="font-size:16px;font-weight:700">Ukraine\'s grain exports, {e(lm.get("month", ""))}</h3>'
                   f'<p class="big2">{round(lm["ratio"] * 100)}% <small>of last year</small></p>'
                   f'<p class="muted" style="margin:0;font-size:13.5px">This year, {_mt(lm.get("kt"))}</p>'
                   f'<div class="bar"><i style="width:{min(lm["ratio"], 1) * 100:.0f}%;background:var(--gold)"></i></div>'
                   f'<p class="muted" style="margin:0;font-size:13.5px">Last year, {_mt(lm.get("ly_kt"))}</p>'
                   '<div class="bar"><i style="width:100%;background:var(--line2)"></i></div></div>')
    wheat = ((snap.get("global_prices") or {}).get("Wheat, US HRW") or [])[-12:]
    if len(wheat) >= 3:
        last, prev = wheat[-1], wheat[-2]
        peak = max(wheat, key=lambda w: w["value"])
        ch = last["value"] / prev["value"] - 1
        out.append(f'<div class="panel"><h3 style="font-size:16px;font-weight:700">Wheat, last 12 months</h3>'
                   f'<p class="big2">${last["value"]:.0f} <small>a tonne, {"up" if ch > 0 else "down"} {abs(ch) * 100:.0f}% in {_month(last["month"])}</small></p>'
                   + _spark([w["value"] for w in wheat], label="Wheat price, last 12 months")
                   + f'<p class="muted" style="margin:6px 0 0;font-size:13px;display:flex;justify-content:space-between"><span>{_month(wheat[0]["month"], True)}</span>'
                   f'<span>Peak ${peak["value"]:.0f}, {_month(peak["month"], True)}</span><span>{_month(last["month"], True)}</span></p></div>')
    en = snap.get("enso") or {}
    lat = en.get("latest") or {}
    if lat.get("anom") is not None:
        a = lat["anom"]
        phase = en.get("phase", "")
        pos = max(2, min(98, (a + 2.5) / 5.5 * 100))
        what = ("Strong El Niños bring drought to parts of Asia, Africa and Australia, and rain to South America."
                if "El Nino" in phase else
                "La Niñas bring drought to Argentina, the southern US and East Africa." if "La Nina" in phase else
                "Neither El Niño nor La Niña: the Pacific is not pushing world weather much either way.")
        out.append(f'<div class="panel"><h3 style="font-size:16px;font-weight:700">El Niño strength</h3>'
                   f'<p class="big2">{"+" if a > 0 else "−" if a < 0 else ""}{abs(a):.1f}°C <small>{e(phase.replace("Nino", "Niño").replace("Nina", "Niña"))}</small></p>'
                   f'<div class="gauge"><b style="left:{pos:.0f}%"></b></div>'
                   '<p class="muted" style="margin:6px 0 0;font-size:13px;display:flex;justify-content:space-between"><span>La Niña</span><span>Neutral</span><span>Strong El Niño</span></p>'
                   f'<p style="margin:12px 0 0;font-size:14.5px;color:var(--soft)">Sea water in the Pacific was {abs(a):.1f}°C {"above" if a >= 0 else "below"} '
                   f'normal in {SEASON.get(lat.get("season"), lat.get("season", ""))}. {what}</p></div>')
    return f'<div class="grid3">{"".join(out)}</div>' if out else ""


def quiz_bank(snap):
    """Questions written from this morning's data; one is picked each day."""
    qs = []
    read = ((snap.get("black_sea") or {}).get("read")) or {}
    lm = ((read.get("ukraine") or {}).get("last_month")) or {}
    if lm.get("ratio") is not None:
        r = round(lm["ratio"] * 20) / 20
        opts = sorted({r, min(r + 0.25, 1.3), min(r + 0.5, 1.5), max(r - 0.2, 0.1)})
        qs.append({"q": f"How much grain did Ukraine ship in {lm['month']}, compared with a year earlier?",
                   "opts": [f"{round(o * 100)}% of last year's" for o in opts], "a": opts.index(r),
                   "ex": f"Ukraine shipped {_mt(lm.get('kt'))}, against {_mt(lm.get('ly_kt'))} a year earlier."})
    cor = _corridors(snap)
    h = cor.get("hormuz")
    if h:
        names = {"open": "Open", "limited": "Limited", "disrupted": "Disrupted", "stopped": "All but stopped", "closed": "Closed"}
        opts = ["Open", "Limited", "Disrupted", "Closed"]
        ans = names.get(h["status"], "Open")
        if ans not in opts:
            opts[2] = ans
        qs.append({"q": "How is normal shipping through the Strait of Hormuz this morning?", "opts": opts, "a": opts.index(ans),
                   "ex": _first_sentences(h.get("status_note", ""), 200)})
    wheat = (snap.get("global_prices") or {}).get("Wheat, US HRW") or []
    if len(wheat) >= 2:
        ch = wheat[-1]["value"] / wheat[-2]["value"] - 1
        opts = ["Up more than 5%", "Up a little", "Down a little", "Down more than 5%"]
        a = 0 if ch > 0.05 else 1 if ch >= 0 else 2 if ch > -0.05 else 3
        qs.append({"q": f"Did the world price of wheat go up or down in {_month(wheat[-1]['month'])}?", "opts": opts, "a": a,
                   "ex": f"Wheat (US hard red winter) averaged ${wheat[-1]['value']:.0f} a tonne, {_pct(ch)} on the month."})
    sev = sorted(c["name"] for c in snap.get("countries", []) if c.get("risk_band") == "Severe")
    if sev:
        n = len(sev)
        opts = sorted({n, n + 4, n + 9, max(n - 3, 1) if n > 3 else n + 15})
        qs.append({"q": f"How many of the {len(snap.get('countries', []))} countries we track are at severe food risk this morning?",
                   "opts": [str(o) for o in opts], "a": opts.index(n), "ex": f"{n}: " + ", ".join(sev) + "."})
    en = snap.get("enso") or {}
    if en.get("phase"):
        ans = "El Niño" if "El Nino" in en["phase"] else "La Niña" if "La Nina" in en["phase"] else "Neither"
        opts = ["El Niño", "La Niña", "Neither"]
        a_ = (en.get("latest") or {}).get("anom")
        qs.append({"q": "Is the Pacific in El Niño, La Niña or neither right now?", "opts": opts, "a": opts.index(ans),
                   "ex": f"{en['phase'].replace('Nino', 'Niño').replace('Nina', 'Niña')}: sea water {abs(a_ or 0):.1f}°C {'above' if (a_ or 0) >= 0 else 'below'} normal."})
    ex = [x for x in ((snap.get("black_sea") or {}).get("exporters") or []) if x.get("wheat_kt")]
    if len(ex) >= 4:
        ex4 = sorted(ex, key=lambda x: -x["wheat_kt"])[:4]
        names_ = sorted(x["name"] for x in ex4)
        top = ex4[0]
        qs.append({"q": "Who is expected to sell the most wheat abroad this season?", "opts": names_, "a": names_.index(top["name"]),
                   "ex": f"USDA expects {top['name']} to export {_mt(top['wheat_kt'])} of wheat this season."})
    fao = snap.get("fao_index") or []
    if len(fao) >= 2 and fao[-1].get("food"):
        ch = fao[-1]["food"] / fao[-2]["food"] - 1
        opts = ["It rose", "It fell", "No change"]
        a = 2 if abs(ch) < 0.001 else 0 if ch > 0 else 1
        qs.append({"q": f"Did the UN's world food price index rise or fall in {_month(fao[-1]['month'])}?", "opts": opts, "a": a,
                   "ex": f"The FAO food price index was {fao[-1]['food']:.1f}, {_pct(ch, 1)} on the month."})
    return qs


def quiz_of_day(snap, day):
    bank = quiz_bank(snap)
    if not bank:
        return None
    d = date.fromisoformat(day)
    q = dict(bank[d.toordinal() % len(bank)])
    seed = int(hashlib.sha1(day.encode()).hexdigest(), 16)
    if len(q["opts"]) > 3 and not all(re.match(r"^\d", o) for o in q["opts"]):
        order = sorted(range(len(q["opts"])), key=lambda i: (seed >> (i * 4)) & 15)
        q["opts"] = [q["opts"][i] for i in order]
        q["a"] = order.index(q["a"])
    q["day"] = day
    return q


def _story_list(stories, n=None, cls="list", attrs=True):
    items = []
    for s in stories[:n] if n else stories:
        what = f'<p class="wt">{e(s["what"])}</p>' if s["what"] else ""
        why = f'<p class="wy"><b>Why it matters.</b> {e(s["why"])}</p>' if s["why"] else ""
        a = (f' data-desk="{e(s["desk"])}" data-q="{e((s["head"] + " " + s["src"] + " " + s["what"]).lower())}"' if attrs else "")
        items.append(f'<li{a}><span class="dk">{e(s["deskname"])}</span><a class="h" href="{e(s["url"])}" target="_blank" rel="noopener">'
                     f'{e(s["head"])}</a>{what}{why}<p class="sr">{e(s["src"])} <time data-t="{e(s["time"])}"></time></p></li>')
    return f'<ol class="{cls}">{"".join(items)}</ol>'


REL_TIME_JS = r"""
document.querySelectorAll('time[data-t]').forEach(t => {
  const d = Date.parse(t.dataset.t); if (!d) return;
  const h = (Date.now() - d) / 36e5;
  t.textContent = h < 1 ? Math.max(1, Math.round(h * 60)) + ' min ago' : h < 24 ? Math.round(h) + ' h ago' : Math.round(h / 24) + ' d ago';
});
"""


def build_today(snap, ed, names):
    stories = ordered_stories(ed, names)
    pn = pins(snap, stories)
    pin_html = "".join(f'<button class="pin{" top" if p["top"] else ""}" type="button" style="left:{p["x"]}%;top:{p["y"]}%" '
                       f'data-i="{i}" aria-pressed="{"true" if i == 0 else "false"}" aria-label="{e(p["place"] + ": " + p["head"])}"><i></i><b></b></button>'
                       for i, p in enumerate(pn))
    day = (ed or {}).get("date") or snap.get("as_of")
    quiz = quiz_of_day(snap, day) if day else None
    st = (ed or {}).get("stats") or {}
    with_cards = [s for s in stories if s["cards"]][:6]
    bubbles = ""
    if with_cards:
        bubbles = ('<section aria-labelledby="sx"><div class="sec"><h2 id="sx">Today in 60 seconds</h2></div><div class="bubbles hs">'
                   + "".join(f'<button class="bubble" type="button" data-story="{e(s["id"])}"><span><em>{i}</em></span>{e(s["head"][:38])}</button>'
                             for i, s in enumerate(with_cards, 1)) + "</div></section>")
    quiz_html = ""
    if quiz:
        quiz_html = (f'<section class="quiz" aria-labelledby="qh"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap">'
                     f'<h2 id="qh">Quiz of the day</h2><span id="streak" style="font-weight:700;font-size:14px"></span></div>'
                     f'<p class="q">{e(quiz["q"])}</p><div class="opts">'
                     + "".join(f'<button type="button" data-o="{i}">{e(o)}</button>' for i, o in enumerate(quiz["opts"]))
                     + '</div><p class="ex" id="qex" hidden></p></section>')
    latest = sorted(stories[:30], key=lambda s: s["time"], reverse=True)[:6]
    body = f"""
<section aria-labelledby="mh">
  <div class="maphead"><div><h1 id="mh">The world's food, live</h1>
  <p class="lede">Every country coloured by food risk this morning. Pins are today's biggest stories, with Ukraine and the Black Sea first: tap one.</p></div>{MAP_KEY}</div>
  <div class="live">{map_stage(pin_html)}{_story_panel(pn[0] if pn else None)}</div>
</section>
{bubbles}
<div class="row" style="margin-top:34px"><div class="grow">{_board(snap)}</div>
  <div class="side">{quiz_html}<section class="join2" style="margin-top:18px"><h2>Get the morning brief</h2><p>The day's food and grain news in five minutes, free, by email.</p><a class="btn" style="background:#08202D;color:#EAF2F5" href="{SUBSCRIBE}" target="_blank" rel="noopener">Sign up free</a></section></div></div>
<div style="margin-top:22px">{_chain(snap)}</div>
<div class="sec"><h2>Numbers that matter today</h2><a href="prices.html">All prices</a></div>
{_numbers(snap)}
<section class="panel" style="margin-top:34px" aria-labelledby="lh"><div class="sec" style="margin:0 0 4px"><h2 id="lh">Latest</h2><a href="news.html">All {st.get("stories", len(stories))} stories</a></div>
{_story_list(latest, cls="list two", attrs=False)}</section>
</div>"""
    data = {"pins": pn, "colours": map_colours(snap), "quiz": quiz,
            "cards": {s["id"]: {"head": s["head"], "cards": s["cards"], "url": s["url"], "src": s["src"]} for s in with_cards}}
    script = f"""<script id="data" type="application/json">{_embed(data)}</script>
<script>
(function(){{
const old = {{blacksea: 'blacksea.html', overview: 'traders.html', watch: 'traders.html#watch', opps: 'traders.html#opps',
  prices: 'traders.html#prices', tenders: 'traders.html#tenders', calc: 'traders.html#calc', method: 'traders.html#method'}};
const h = location.hash.slice(1); if (old[h]) {{ location.replace(old[h]); return; }}
const D = JSON.parse(document.getElementById('data').textContent);
const esc = s => String(s ?? '').replace(/[&<>"]/g, x => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[x]));
{MAP_JS}
drawMap(document.getElementById('dots'), D.colours);
const panel = document.getElementById('panel');
function show(i){{
  const p = D.pins[i]; if (!p || !panel) return;
  document.querySelectorAll('.pin').forEach(b => b.setAttribute('aria-pressed', b.dataset.i == i ? 'true' : 'false'));
  const link = p.own ? `<a class="btn line" href="${{esc(p.url)}}">Open the Black Sea page</a>` : `<a class="btn line" href="${{esc(p.url)}}" target="_blank" rel="noopener">Read the story</a>`;
  panel.innerHTML = `<p class="where"><svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5z"/></svg><span>${{esc(p.place)}}</span></p>
    <h2>${{esc(p.head)}}</h2>${{p.what ? `<p class="what">${{esc(p.what)}}</p>` : ''}}${{p.why ? `<p class="why"><b>Why it matters.</b> ${{esc(p.why)}}</p>` : ''}}
    <p class="src">${{esc(p.src)}}</p><div class="acts">${{p.cards && p.cards.length ? '<button class="btn gold" type="button" data-cards>Watch it in 4 cards</button>' : ''}}${{link}}</div>`;
}}
document.querySelectorAll('.pin').forEach(b => b.addEventListener('click', () => show(+b.dataset.i)));
document.addEventListener('click', ev => {{
  const c = ev.target.closest('[data-cards]'); if (c) {{ const p = D.pins[+document.querySelector('.pin[aria-pressed=true]').dataset.i]; openCards(p.id); }}
  const b = ev.target.closest('[data-story]'); if (b) openCards(b.dataset.story);
}});
function openCards(id){{
  const s = D.cards[id] || (D.pins.find(p => p.id === id) || {{}});
  if (!s.cards || !s.cards.length) return;
  let k = 0, timer;
  const v = document.createElement('div'); v.className = 'sv on'; v.setAttribute('role', 'dialog'); v.setAttribute('aria-modal', 'true'); v.setAttribute('aria-label', s.head);
  const draw = () => {{
    clearTimeout(timer);
    const c = s.cards[k];
    v.innerHTML = `<div class="card"><div class="bars">${{s.cards.map((_, i) => `<span class="${{i < k ? 'done' : i == k ? 'cur' : ''}}"><i></i></span>`).join('')}}</div>
      <button class="x" type="button" aria-label="Close"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
      <div class="pane"><p class="k">${{esc(c.k || '')}}</p><h3>${{esc(c.t || '')}}</h3>${{c.d ? `<p>${{esc(c.d)}}</p>` : ''}}</div>
      <button class="tap prev" type="button" aria-label="Previous card"></button><button class="tap next" type="button" aria-label="Next card"></button>
      <div class="foot"><a class="btn line" style="flex:1" href="${{esc(s.url)}}" target="_blank" rel="noopener">Read the story</a></div></div>`;
    v.querySelector('.x').onclick = close; v.querySelector('.prev').onclick = () => {{ k = Math.max(0, k - 1); draw(); }};
    v.querySelector('.next').onclick = next;
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches) timer = setTimeout(next, 7000);
  }};
  const next = () => {{ if (k < s.cards.length - 1) {{ k++; draw(); }} else close(); }};
  const close = () => {{ clearTimeout(timer); v.remove(); document.removeEventListener('keydown', key); }};
  const key = ev => {{ if (ev.key === 'Escape') close(); if (ev.key === 'ArrowRight') next(); if (ev.key === 'ArrowLeft') {{ k = Math.max(0, k - 1); draw(); }} }};
  document.addEventListener('keydown', key); document.body.appendChild(v); draw(); v.querySelector('.x').focus();
}}
const Q = D.quiz;
if (Q) {{
  let st = {{}};
  try {{ st = JSON.parse(localStorage.getItem('gr_quiz') || '{{}}'); }} catch (err) {{ st = {{}}; }}
  const sk = document.getElementById('streak');
  const paint = () => {{ if (st.streak) sk.textContent = 'Your streak: ' + st.streak + (st.streak == 1 ? ' day' : ' days'); }};
  const answer = (o, save) => {{
    document.querySelectorAll('.quiz .opts button').forEach(b => {{ b.disabled = true; const i = +b.dataset.o;
      if (i === Q.a) b.classList.add('right'); else if (i === o) b.classList.add('wrong'); }});
    const ex = document.getElementById('qex'); ex.hidden = false; ex.textContent = (o === Q.a ? 'Right. ' : 'Not quite. ') + Q.ex;
    if (save) {{
      const y = new Date(Date.parse(Q.day) - 864e5).toISOString().slice(0, 10);
      if (st.last !== Q.day) st.streak = st.last === y ? (st.streak || 0) + 1 : 1;
      st.last = Q.day; st.pick = o;
      try {{ localStorage.setItem('gr_quiz', JSON.stringify(st)); }} catch (err) {{}}
    }}
    paint();
  }};
  document.querySelectorAll('.quiz .opts button').forEach(b => b.addEventListener('click', () => answer(+b.dataset.o, true)));
  if (st.last === Q.day && st.pick != null) answer(st.pick, false); else paint();
}}
{REL_TIME_JS}
}})();
</script>"""
    title = "Grain Radar: the world's food, live"
    desc = "Today's news on grain, food and the Black Sea on one live map, with Ukraine's grain routes, prices and the numbers that matter, updated through the day."
    return page("today", title, desc, body, snap, ed, script, og="og/today.png")


# ---------- News ----------

def build_news(snap, ed, wk, names):
    stories = ordered_stories(ed, names)
    st = (ed or {}).get("stats") or {}
    week = []
    if wk:
        seen = set()
        pool = list(wk.get("top", [])) + [r for ids in (wk.get("desks") or {}).values() for r in ids if isinstance(r, dict)]
        for r in pool:
            if r.get("url") in seen:
                continue
            seen.add(r.get("url"))
            s = story(r, names)
            days = len(r.get("days") or [])
            s["src"] = s["src"] + (f". In the news {days} days" if days > 1 else "")
            week.append(s)
    chips = '<button class="chip" type="button" data-desk="" aria-pressed="true">All</button>' + "".join(
        f'<button class="chip" type="button" data-desk="{d}" aria-pressed="false">{e(names.get(d, d))}</button>' for d in DESK_ORDER)
    lead = ""
    if ed and ed.get("lead"):
        lead = ('<section class="panel" style="margin-top:18px"><h2 style="font-size:15px;color:var(--gold)">The day in three lines</h2>'
                + "".join(f'<p style="margin:8px 0 0;font-size:17px">{e(x)}</p>' for x in ed["lead"]) + "</section>")
    wk_range = f"{_long(wk.get('from', ''))} to {_long(wk.get('to', ''))}" if wk else ""
    body = f"""
<h1>News</h1>
<p class="lede">{st.get("stories", len(stories))} stories from {st.get("outlets", "dozens of")} outlets on food, grain, farming, shipping and the politics behind them, grouped and ranked. Updated {_hhmm((ed or {}).get("updated", ""))}.</p>
<div style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-top:20px">
  <div class="seg" role="group" aria-label="Period"><button type="button" data-view="today" aria-pressed="true">Today</button><button type="button" data-view="week" aria-pressed="false">This week</button></div>
  <label class="search" style="flex:1 1 260px"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg><input id="q" type="search" placeholder="Search: wheat, Odesa, fertiliser…" aria-label="Search the news"></label>
</div>
<div class="chips hs" style="margin-top:12px;flex-wrap:nowrap;overflow-x:auto">{chips}</div>
{lead}
<section class="panel" style="margin-top:18px"><div id="today">{_story_list(stories)}</div>
<div id="week" hidden><p class="muted" style="margin:0 0 6px">The week's biggest stories, {e(wk_range)}.</p>{_story_list(week)}</div>
<p id="none" class="muted" hidden>No stories match. Try another word or subject.</p></section>
<p class="muted" style="font-size:13.5px;margin-top:18px">How this works: every three hours a robot reads {(ed or {}).get("feeds_ok", "dozens of")} news feeds, groups the same story told by different outlets and ranks it by how many carry it and how much it matters for food, farming and trade. Stories about Ukraine and the Black Sea come first.{" Plain-English summaries are written by AI from the outlets' own headlines and teasers." if (ed or {}).get("written_by") else ""}</p>"""
    script = f"""<script>
(function(){{
let view = 'today', desk = '', q = '';
const qi = document.getElementById('q');
function apply(){{
  document.getElementById('today').hidden = view !== 'today'; document.getElementById('week').hidden = view !== 'week';
  let n = 0;
  document.querySelectorAll('#' + view + ' li').forEach(li => {{
    const ok = (!desk || li.dataset.desk === desk) && (!q || li.dataset.q.includes(q));
    li.hidden = !ok; if (ok) n++;
  }});
  document.getElementById('none').hidden = n > 0;
}}
document.querySelectorAll('[data-view]').forEach(b => b.addEventListener('click', () => {{ view = b.dataset.view;
  document.querySelectorAll('[data-view]').forEach(x => x.setAttribute('aria-pressed', x === b)); apply(); }}));
document.querySelectorAll('.chip').forEach(b => b.addEventListener('click', () => {{ desk = b.dataset.desk;
  document.querySelectorAll('.chip').forEach(x => x.setAttribute('aria-pressed', x === b)); apply(); }}));
qi.addEventListener('input', () => {{ q = qi.value.trim().toLowerCase(); apply(); }});
const u = new URLSearchParams(location.search); if (u.get('q')) {{ qi.value = u.get('q'); q = qi.value.toLowerCase(); }}
if (location.hash === '#week') document.querySelector('[data-view=week]').click(); else apply();
{REL_TIME_JS}
}})();
</script>"""
    return page("news", "News: food, grain and the Black Sea | Grain Radar",
                "Today's and this week's news on grain, food, farming, shipping and the politics behind them, from dozens of outlets, grouped and ranked.",
                body, snap, ed, script)


# ---------- Map ----------

def build_map(snap, ed):
    cs = snap.get("countries", [])
    watch = sorted((c for c in cs if c.get("risk_band") in ("Severe", "Extreme", "Elevated") and c.get("risk") is not None),
                   key=lambda c: -c["risk"])[:12]
    bands = _band_counts(snap)

    def chg(c):
        ch = c.get("risk_change")
        if not ch:
            return ""
        return f'<small style="color:{"#FF8A7A" if ch > 0 else "#5ED3A0"}">{"up" if ch > 0 else "down"} {abs(ch)} this week</small>'
    rows = "".join(f'<li><a class="nm" href="c/{e(c["iso3"])}.html">{e(c["name"])}{chg(c)}</a>'
                   f'<span class="pill b-{e(c["risk_band"])}">{e(c["risk_band"])}</span><span class="sc">{c["risk"]}</span></li>' for c in watch)
    tiles = "".join(f'<div class="tile"><span>{b}</span><b style="color:{BAND_COLOUR[b]}">{bands.get(b, 0)}</b><span>countries</span></div>'
                    for b in ("Severe", "Elevated", "Watch", "Low"))
    opts = "".join(f'<option value="{e(c["name"])}">' for c in sorted(cs, key=lambda c: c["name"]))
    body = f"""
<div class="maphead"><div><h1>The food risk map</h1>
<p class="lede">Every country we track, coloured by its food-risk score this morning: how much of its grain it buys abroad, how much it has in store, and how its currency is doing. Tap a country to open it.</p></div>
<div class="chips"><span class="chip" aria-pressed="true" style="display:inline-flex;align-items:center">Food risk</span><a class="chip" href="corridors.html" style="display:inline-flex;align-items:center;text-decoration:none">Grain routes</a></div></div>
{MAP_KEY.replace('class="key"', 'class="key" style="margin-bottom:12px"')}
{map_stage('<div class="tip" id="tip" hidden></div>', tall=True)}
<div class="row" style="margin-top:28px">
  <section class="grow panel" aria-labelledby="wh"><div class="sec" style="margin:0 0 4px"><h2 id="wh">Countries to watch</h2><a href="countries.html">All countries</a></div>
  <p class="muted" style="margin:0 0 6px">Highest food-risk scores this morning, out of 100.</p><ul class="rows">{rows}</ul></section>
  <div class="side"><section class="panel" aria-labelledby="fh"><h2 id="fh" style="font-size:20px;font-weight:800">Find a country</h2>
  <label class="search" style="margin-top:12px"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg><input id="find" list="clist" placeholder="Type a country" aria-label="Find a country"></label>
  <datalist id="clist">{opts}</datalist><p id="findmsg" class="muted" style="margin:8px 0 0;font-size:13.5px"></p></section>
  <div class="tiles" style="grid-template-columns:repeat(2,minmax(0,1fr))">{tiles}</div></div>
</div>"""
    data = {"colours": map_colours(snap), "countries": map_countries(snap)}
    script = f"""<script id="data" type="application/json">{_embed(data)}</script>
<script>
(function(){{
const D = JSON.parse(document.getElementById('data').textContent);
const esc = s => String(s ?? '').replace(/[&<>"]/g, x => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[x]));
{MAP_JS}
const cv = document.getElementById('dots'), tip = document.getElementById('tip');
let G = null;
drawMap(cv, D.colours, g => {{ G = g; }});
function hit(ev){{
  if (!G) return null;
  const r = cv.getBoundingClientRect(), i = Math.floor((ev.clientX - r.left) / r.width * G.cols), j = Math.floor((ev.clientY - r.top) / r.height * G.rows);
  for (const [di, dj] of [[0,0],[1,0],[-1,0],[0,1],[0,-1]]) {{ const n = G.at[(i + di) + ',' + (j + dj)]; if (n) return {{n, x: ev.clientX - r.left, y: ev.clientY - r.top}}; }}
  return null;
}}
cv.addEventListener('mousemove', ev => {{
  const h = hit(ev);
  if (!h) {{ tip.hidden = true; cv.style.cursor = ''; return; }}
  const c = D.countries[h.n], name = c ? c[1] : (G.countries[h.n] || [])[2];
  tip.hidden = false; tip.style.left = h.x + 'px'; tip.style.top = h.y + 'px';
  tip.innerHTML = c ? `<b>${{esc(name)}}</b><span>${{esc(c[3])}}, ${{c[2] ?? '—'}} of 100</span>` : `<b>${{esc(name || '')}}</b><span>Not scored</span>`;
  cv.style.cursor = c ? 'pointer' : '';
}});
cv.addEventListener('mouseleave', () => {{ tip.hidden = true; }});
cv.addEventListener('click', ev => {{ const h = hit(ev); const c = h && D.countries[h.n]; if (c) location.href = 'c/' + c[0] + '.html'; }});
const f = document.getElementById('find'), msg = document.getElementById('findmsg');
const byName = {{}}; for (const n in D.countries) byName[D.countries[n][1].toLowerCase()] = D.countries[n];
function go(){{ const c = byName[f.value.trim().toLowerCase()]; if (c) location.href = 'c/' + c[0] + '.html'; else if (f.value.trim()) msg.textContent = 'Not on our list yet. We track countries that buy grain abroad.'; }}
f.addEventListener('change', go); f.addEventListener('keydown', ev => {{ if (ev.key === 'Enter') go(); }});
}})();
</script>"""
    return page("map", "The food risk map | Grain Radar",
                "Every country that buys grain abroad, coloured by its food-risk score this morning.", body, snap, ed, script, og="og/map.png")


# ---------- Black Sea ----------

def build_blacksea(snap, ed, names):
    bs = snap.get("black_sea") or {}
    read = bs.get("read") or {}
    cls = STATUS_CLASS.get(read.get("level"), "limited")
    tiles = "".join(f'<div class="tile{" bad" if k.get("bad") else ""}"><span>{e(k["label"])}</span><b>{e(k["value"])}</b>'
                    f'<span>{e(tidy(k.get("sub", "")))}</span></div>' for k in (read.get("key_numbers") or []))
    paras = "".join(f'<p style="margin:0 0 12px;font-size:16.5px;line-height:1.55">{e(tidy(p))}</p>' for p in (read.get("paragraphs") or []))
    ua_ids = [(c["id"], c["name"]) for c in ((snap.get("corridors") or {}).get("corridors") or []) if c.get("country") == "Ukraine"]
    stories = [s for s in ordered_stories(ed, names) if is_black_sea(s)][:8]
    ex = sorted(bs.get("exporters") or [], key=lambda x: -(x.get("wheat_kt") or 0))
    ex_rows = "".join(f'<tr><td><b>{e(x["name"])}</b><div class="muted" style="font-size:13px">{e(x.get("route", ""))}</div></td>'
                      f'<td class="n">{_mt(x.get("wheat_kt"))}</td><td class="n">{_pct((x.get("wheat_vs_avg") or 1) - 1) if x.get("wheat_vs_avg") else "—"}</td>'
                      f'<td class="n">{_mt(x.get("corn_kt"))}</td></tr>' for x in ex)
    buyers = "".join(f'<li><a class="nm" href="c/{e(b["iso3"])}.html">{e(b["name"])}<small>Buys {_mt(b.get("imports_kt"))} of grain a year. '
                     f'Tender signal {e(str(b.get("tender", "")).lower())}</small></a><span class="sc">{b.get("risk", "")}</span></li>'
                     for b in (read.get("buyers") or []))
    news = _story_list(stories, attrs=False) if stories else '<p class="muted">No Black Sea stories in today\'s news yet.</p>'
    body = f"""
<p class="muted" style="margin:0 0 8px">Black Sea read for {_long(read.get("as_of", ""))}</p>
<div style="display:flex;flex-wrap:wrap;align-items:center;gap:12px 16px"><h1 style="max-width:900px">{e(read.get("headline", "The Black Sea"))}</h1><span class="pill s-{cls}" style="font-size:14px;padding:6px 14px">{e(read.get("status", ""))}</span></div>
<p class="lede">What's moving through Ukraine's ports, rivers and railways, where buyers turn instead, and the news behind it. Checked every morning.</p>
<div class="tiles" style="margin-top:22px">{tiles}</div>
<div style="margin-top:22px">{_board(snap, ua_ids, "Ukraine's routes", "Every way Ukraine's grain leaves the country, checked by hand.")}</div>
<div class="row" style="margin-top:22px">
  <section class="grow panel" aria-labelledby="rh"><h2 id="rh" style="font-size:22px;font-weight:800;margin-bottom:12px">What's happening</h2>{paras}
  <p style="margin:6px 0 0;display:flex;flex-wrap:wrap;gap:8px"><a class="btn line" href="corridors.html">Open the corridor map</a><a class="btn line" href="c/UKR.html">Ukraine's page</a></p></section>
  <section class="side panel" aria-labelledby="yh" style="display:block"><h2 id="yh" style="font-size:22px;font-weight:800">Buyers to watch</h2>
  <p class="muted" style="margin:4px 0 6px">Countries that normally buy Black Sea grain. Score is food risk out of 100.</p><ul class="rows">{buyers}</ul></section>
</div>
<div class="sec"><h2>Black Sea news</h2><a href="news.html">All news</a></div>
<section class="panel">{news}</section>
<section class="panel" style="margin-top:22px" aria-labelledby="xh"><h2 id="xh" style="font-size:22px;font-weight:800">Where buyers turn instead</h2>
<p class="muted" style="margin:4px 0 10px">The biggest grain sellers this season, USDA estimates. Change is against each one's five-year average.</p>
<div class="tablewrap"><table><thead><tr><th>Seller</th><th class="n">Wheat exports</th><th class="n">vs normal</th><th class="n">Corn exports</th></tr></thead><tbody>{ex_rows}</tbody></table></div></section>
</div>"""
    script = f"<script>{REL_TIME_JS}</script>"
    return page("blacksea", "The Black Sea: Ukraine's grain routes today | Grain Radar",
                "Ukraine's grain exports, its sea, river and rail routes, where buyers turn instead, and the Black Sea news, checked every morning.",
                body, snap, ed, script, og="og/blacksea.png")


# ---------- Prices ----------

def build_prices(snap, ed):
    gp = snap.get("global_prices") or {}
    cards = []
    for key, (name, unit, why) in PRICE_INFO.items():
        s = gp.get(key) or []
        if len(s) < 2:
            continue
        last, prev = s[-1], s[-2]
        yr = next((x for x in s if x["month"] == f"{int(last['month'][:4]) - 1}{last['month'][4:]}"), None)
        mm = last["value"] / prev["value"] - 1
        yy = last["value"] / yr["value"] - 1 if yr else None
        tail = s[-12:]
        cards.append(f'<section class="panel"><h2 style="font-size:19px;font-weight:800">{e(name)}</h2><p class="muted" style="margin:2px 0 0;font-size:13.5px">{e(unit)}, World Bank</p>'
                     f'<p class="big2">${last["value"]:,.0f}</p><p style="margin:0;font-weight:700"><span style="color:{"#FF8A7A" if mm > 0 else "#5ED3A0"}">{_pct(mm)}</span> '
                     f'<span class="muted" style="font-weight:500">in {_month(last["month"])}</span>'
                     + (f' · <span style="color:{"#FF8A7A" if yy > 0 else "#5ED3A0"}">{_pct(yy)}</span> <span class="muted" style="font-weight:500">on a year ago</span>' if yy is not None else "")
                     + f'</p>{_spark([x["value"] for x in tail], label=name + ", last 12 months")}'
                     f'<p class="muted" style="margin:4px 0 10px;font-size:12.5px;display:flex;justify-content:space-between"><span>{_month(tail[0]["month"], True)}</span><span>{_month(tail[-1]["month"], True)}</span></p>'
                     f'<p style="margin:0;color:var(--soft);font-size:14.5px">{e(why)}</p></section>')
    fao = snap.get("fao_index") or []
    if len(fao) >= 2:
        rows = []
        for k, name in (("food", "All food"), ("cereals", "Cereals"), ("oils", "Vegetable oils")):
            vals = [x.get(k) for x in fao[-12:]]
            if vals[-1] is None or vals[-2] is None:
                continue
            pts = round(vals[-1] - vals[-2], 1)
            rows.append(f'<li><span class="nm">{name}<small>{vals[-1]:.1f}, {"up" if pts > 0 else "down"} {abs(pts):.1f} points in {_month(fao[-1]["month"])}</small></span>'
                        f'<span style="flex:0 0 120px">{_spark(vals, w=120, h=34, label=name)}</span></li>')
        cards.append('<section class="panel"><h2 style="font-size:19px;font-weight:800">UN food price index</h2>'
                     '<p class="muted" style="margin:2px 0 8px;font-size:13.5px">FAO, 2014 to 2016 = 100. Last 12 months.</p>'
                     f'<ul class="rows">{"".join(rows)}</ul><p style="margin:10px 0 0;color:var(--soft);font-size:14.5px">What food costs on world markets; shop prices follow months later.</p></section>')
    body = f"""
<h1>Prices</h1>
<p class="lede">World prices for grain, cooking oil and fertiliser, month by month from the World Bank, and the UN's food price index from FAO. Red means dearer than the month before.</p>
<div class="grid3" style="margin-top:22px">{"".join(cards)}</div>
<p class="muted" style="font-size:13.5px;margin-top:18px">Monthly averages, published in the first days of each month. For the delivered-price (CIF) calculator, tenders and export opportunities, see <a href="traders.html#calc">For traders</a>.</p>"""
    return page("prices", "Grain, oil and fertiliser prices | Grain Radar",
                "World prices for wheat, corn, sunflower oil and fertiliser over the last 12 months, and the UN food price index.", body, snap, ed)


# ---------- Countries ----------

def build_countries(snap, ed):
    cs = sorted(snap.get("countries", []), key=lambda c: c["name"])
    items, letter = [], ""
    for c in cs:
        if c["name"][0] != letter:
            letter = c["name"][0]
            items.append(f'<li class="lt" data-l="{e(letter)}"><b class="gold">{e(letter)}</b></li>')
        band = c.get("risk_band") or "No data"
        pill = f'<span class="pill b-{e(band)}">{e(band)}</span>' if band in BAND_COLOUR else '<span class="muted" style="font-size:13px">No data</span>'
        items.append(f'<li data-n="{e(c["name"].lower())}" data-r="{c.get("risk") if c.get("risk") is not None else -1}" data-l="{e(letter)}">'
                     f'<a class="nm" href="c/{e(c["iso3"])}.html">{e(c["name"])}</a>{pill}<span class="sc">{c.get("risk") if c.get("risk") is not None else "—"}</span></li>')
    body = f"""
<h1>Countries</h1>
<p class="lede">{len(cs)} countries, scored every morning for food risk out of 100. Most buy grain abroad; the big sellers are listed for comparison. Open one for its grain, currency, hunger data and news.</p>
<div style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-top:20px">
  <label class="search" style="flex:1 1 260px"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg><input id="q" type="search" placeholder="Find a country" aria-label="Find a country"></label>
  <div class="seg" role="group" aria-label="Order"><button type="button" data-s="az" aria-pressed="true">A to Z</button><button type="button" data-s="risk" aria-pressed="false">Highest risk</button></div>
</div>
<section class="panel" style="margin-top:16px"><ul class="rows" id="cl">{"".join(items)}</ul><p id="none" class="muted" hidden>No country by that name. We track countries that buy grain abroad.</p></section>"""
    script = """<script>
(function(){
const ul = document.getElementById('cl'), all = [...ul.children], q = document.getElementById('q');
let sort = 'az';
function apply(){
  const t = q.value.trim().toLowerCase();
  let rows = all.filter(li => li.dataset.n && (!t || li.dataset.n.includes(t)));
  if (sort === 'risk') rows.sort((a, b) => b.dataset.r - a.dataset.r);
  const out = [];
  if (sort === 'az' && !t) { all.forEach(li => out.push(li)); } else rows.forEach(li => out.push(li));
  ul.replaceChildren(...out);
  document.getElementById('none').hidden = rows.length > 0;
}
q.addEventListener('input', apply);
document.querySelectorAll('[data-s]').forEach(b => b.addEventListener('click', () => { sort = b.dataset.s;
  document.querySelectorAll('[data-s]').forEach(x => x.setAttribute('aria-pressed', x === b)); apply(); }));
})();
</script>"""
    return page("countries", "Countries A to Z | Grain Radar",
                "Every country that buys grain abroad, with its food-risk score this morning.", body, snap, ed, script)


# ---------- country pages: a plain summary on top ----------

def _exporter_summary(c):
    psd = c.get("psd") or {}
    tiles, bits = [], []
    for crop in ("wheat", "corn"):
        b = psd.get(crop) or {}
        if b.get("exports"):
            vs = b.get("exports_vs_avg")
            tiles.append({"k": f"{crop.capitalize()} exports this season", "v": _mt(b["exports"]),
                          "s": (f"{_pct(vs - 1)} on its five-year average" if vs else "USDA estimate"), "bad": bool(vs and vs < 0.8)})
            if vs:
                bits.append(f"{crop} exports {abs(round((vs - 1) * 100))}% {'below' if vs < 1 else 'above'} normal")
        if b.get("production_vs_avg") and crop == "wheat":
            pv = b["production_vs_avg"]
            tiles.append({"k": "Wheat harvest", "v": _mt(b.get("production")), "s": f"{_pct(pv - 1)} on its five-year average", "bad": pv < 0.9})
    line = f"{c['name']} is one of the world's big grain sellers, so it is watched for supply rather than scored for food risk."
    if bits:
        line += " USDA expects " + " and ".join(bits) + " this season."
    if c["iso3"] == "UKR":
        line += " The Black Sea page tracks its ports, rivers and railways every morning."
    return {"line": line, "tiles": tiles[:4], "moves": []}


def country_summary(c):
    if c.get("role") == "exporter":
        return _exporter_summary(c)
    band, risk, ch = c.get("risk_band"), c.get("risk"), c.get("risk_change")
    g = c.get("grain") or {}
    parts = c.get("risk_parts") or {}
    if risk is None:
        line = f"{c['name']} does not have enough data to score yet."
    else:
        trend = ("up " + str(ch) + " this week" if ch and ch > 0 else "down " + str(abs(ch)) + " this week" if ch and ch < 0 else "unchanged this week")
        line = f"{c['name']} is at {band.lower()} food risk: {risk} out of 100, {trend}."
        bits = []
        if g.get("import_dependence") is not None:
            bits.append(f"it buys about {round(g['import_dependence'] * 100)}% of the grain it uses from abroad")
        if g.get("stocks_to_use") is not None:
            months = g["stocks_to_use"] * 12
            bits.append(f"its grain stores would last about {months:.1f} months" if months < 24 else "its grain stores are large")
        if bits:
            line += " " + bits[0][0].upper() + bits[0][1:] + (", and " + bits[1] if len(bits) > 1 else "") + "."
    tiles = []
    if g.get("imports"):
        tiles.append({"k": "Grain imports", "v": _mt(g["imports"]), "s": "a year, USDA", "bad": False})
    if g.get("import_dependence") is not None:
        tiles.append({"k": "Grain bought abroad", "v": f"{round(g['import_dependence'] * 100)}%", "s": "of what it uses", "bad": g["import_dependence"] > 0.5})
    if g.get("stocks_to_use") is not None:
        m = g["stocks_to_use"] * 12
        tiles.append({"k": "Grain in store", "v": f"{m:.1f} months" if m < 24 else "Over 2 years", "s": "of normal use", "bad": m < 2})
    if c.get("fx_change_30d") is not None:
        fx = c["fx_change_30d"]
        tiles.append({"k": "Currency, 30 days", "v": ("weaker " if fx > 0 else "stronger ") + f"{abs(fx) * 100:.1f}%" if abs(fx) >= 0.0005 else "flat",
                      "s": f"{c.get('fx') or ''} against the dollar", "bad": fx > 0.03})
    moves = []
    names = {"imports": ("Import need", "how much of its grain it has to buy abroad"),
             "stocks": ("Grain stocks", "how long its stores would last"),
             "fx": ("Currency", "how fast its money is losing value against the dollar"),
             "hunger": ("Hunger", "how many people the UN-backed IPC counts in crisis or worse")}
    for k, (n, d) in names.items():
        if parts.get(k) is not None:
            moves.append({"k": n, "v": parts[k], "d": d})
    moves.sort(key=lambda m: -m["v"])
    return {"line": line, "tiles": tiles[:4], "moves": moves}


# ---------- what needs a fresh look ----------

def stale_report(snap):
    """Everything on the site whose facts are older than they should be, for the person who checks them."""
    out = []
    as_of = snap.get("as_of") or ""
    try:
        today = date.fromisoformat(as_of[:10])
    except ValueError:
        return out

    def age(iso):
        try:
            return (today - date.fromisoformat(str(iso)[:10])).days
        except ValueError:
            return None
    for c in ((snap.get("corridors") or {}).get("corridors") or []):
        for f in c.get("flags") or []:
            if f.startswith("Re-check due"):
                out.append(f"Route **{c['name']}**: {f[len('Re-check due: '):]}. Note: \"{c.get('status_note', '')}\"")
    ua = (((snap.get("black_sea") or {}).get("read")) or {}).get("ukraine") or {}
    a = age(ua.get("date"))
    if a is not None and a > 7:
        out.append(f"Ukraine's export figures are {a} days old (to {_long(ua['date'])}); look for a newer ministry update")
    for name, s in ((snap.get("global_prices") or {}).items()):
        if s and age(s[-1]["month"] + "-01") is not None and age(s[-1]["month"] + "-01") > 62:
            out.append(f"World Bank price for {name} stops at {_month(s[-1]['month'], True)}")
    read = ((snap.get("black_sea") or {}).get("read")) or {}
    a = age(read.get("as_of"))
    if a is not None and a > 2:
        out.append(f"The Black Sea read is {a} days old")
    return out


def write_stale_report(snap, path=None):
    import os
    items = stale_report(snap)
    text = "## Due for a re-check\n\n" + ("\n".join(f"- {i}" for i in items) if items else "Nothing: every note is up to date.") + "\n"
    (Path(path) if path else ROOT / "data" / "recheck.md").write_text(text, encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text)
    for i in items:
        print("re-check:", i)
    return items


# ---------- old pages: new masthead and tab bar ----------

def retrofit(html_text, current, depth=0):
    """Gives a trader page the new masthead and the phone tab bar."""
    html_text = re.sub(r'<header class="mast">.*?</header>', masthead(current, depth), html_text, count=1, flags=re.S)
    html_text = html_text.replace("</body>", tabbar(current, depth) + "\n</body>", 1)
    return html_text


def build(snap, site, ed=None, wk=None):
    """Writes every reader page into site/. Called by the daily build and by each news run."""
    site = Path(site)
    if ed is None and wk is None:
        ed, wk = load_news()
    names = _desk_names()
    (site / "static").mkdir(exist_ok=True)
    (site / "static" / "geo.json").write_text((TPL / "static" / "geo.json").read_text(encoding="utf-8"), encoding="utf-8")
    (site / "app.css").write_text((TPL / "app.css").read_text(encoding="utf-8"), encoding="utf-8")
    out = {"index.html": build_today(snap, ed, names), "news.html": build_news(snap, ed, wk, names),
           "map.html": build_map(snap, ed), "blacksea.html": build_blacksea(snap, ed, names),
           "prices.html": build_prices(snap, ed), "countries.html": build_countries(snap, ed)}
    for name, text in out.items():
        (site / name).write_text(text, encoding="utf-8")
    return list(out)


def rebuild_news_pages():
    """After a news run: rewrites the pages that show news, from the saved snapshot and edition."""
    try:
        snap = json.load(open(ROOT / "data" / "latest.json", encoding="utf-8"))
    except (OSError, ValueError):
        return []
    site = ROOT / "site"
    if not (site / "style.css").exists():
        return []
    ed, wk = load_news()
    names = _desk_names()
    (site / "app.css").write_text((TPL / "app.css").read_text(encoding="utf-8"), encoding="utf-8")
    out = {"index.html": build_today(snap, ed, names), "news.html": build_news(snap, ed, wk, names),
           "blacksea.html": build_blacksea(snap, ed, names)}
    for name, text in out.items():
        (site / name).write_text(text, encoding="utf-8")
    return list(out)
