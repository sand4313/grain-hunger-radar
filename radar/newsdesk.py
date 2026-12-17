"""News desk: the day's food, farming, commodity and geopolitics news in one short list.

Every run it reads the outlets in config/news.yaml (plus GDELT when it answers), groups the same
story told by different outlets, sorts each story into one of four desks and ranks it by how many
outlets carry it, how much those outlets weigh and how much it matters for food and trade.

Outputs:
  data/news/YYYY-MM-DD.json   today's edition and the ranked stories behind it (kept for the weekly)
  site/news.html              the Today page
  briefs/daily/YYYY-MM-DD.md  the same edition, ready to paste into an email

Run:  python -m radar.newsdesk            (live)
      python -m radar.newsdesk --pool FILE (from a saved pool of stories, for testing)
"""
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESKS = ("markets", "blacksea", "politics", "food")
ISO = "%Y-%m-%dT%H:%M:%SZ"

# ---------------------------------------------------------------- words

STOP = set("""a an the and or but of to in on at for from by with as is are was were be been being it its this that these
those has have had will would can could may might must should do does did not no new says said say over after before into
amid about against up down out off than then there their they them he she his her we our you your who what when where why
how more most less very just also still yet only first last next year years week weeks day days month months today
now how here live latest update updates report reports news amp via per set sets get gets make makes take takes back""".split())
SAME = {"maize": "corn", "soya": "soy", "soybean": "soy", "soybeans": "soy", "russian": "russia", "russians": "russia",
        "ukrainian": "ukraine", "ukrainians": "ukraine", "chinese": "china", "indian": "india", "egyptian": "egypt",
        "turkish": "turkey", "türkiye": "turkey", "american": "us", "u.s.": "us", "usa": "us", "european": "eu",
        "iranian": "iran", "israeli": "israel", "saudi": "saudi", "brazilian": "brazil", "fertiliser": "fertilizer",
        "fertilisers": "fertilizer", "kyiv": "ukraine", "moscow": "russia", "beijing": "china", "tariff": "tariff"}
WORD = re.compile(r"[^\W_]+(?:[.'’][^\W_]+)*", re.U)
YEAR = re.compile(r"^(19|20)\d\d$")
CYRILLIC = re.compile(r"[Ѐ-ӿ]")
NOT_ENGLISH = re.compile(r"\b(les|des|avec|pour|une|est|sont|dans|et|le|du|aux|sur|und|der|die|das|mit|para|los|las|por|una|"
                         r"che|della)\b|\s[àé]\s|\b[ldj][’'][aeiouyhàâéèêîôû]", re.I)


def tokens(text):
    out = set()
    for w in WORD.findall((text or "").lower()):
        w = w.replace("’", "'")
        if w.endswith("'s"):
            w = w[:-2]
        w = SAME.get(w, w)
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = SAME.get(w[:-1], w[:-1])
        if w in STOP or YEAR.match(w) or (len(w) < 3 and w not in ("us", "eu", "uk", "un")):
            continue
        out.add(w)
    return out


def looks_english(title):
    return not CYRILLIC.search(title) and len(NOT_ENGLISH.findall(title)) < 2


UTM = re.compile(r"(?<=[?&])utm_[^&#]*&?")
LEADING_JUNK = re.compile(r"^[^\w\"'‘“(]+", re.U)


def tidy_title(title, source=""):
    """Drops emoji in front and the ' - Outlet' or ' | Outlet' tail many feeds and GDELT add."""
    title = LEADING_JUNK.sub("", title)
    t = re.split(r"\s+[|–—-]\s+(?=[^|–—-]{2,40}$)", title.strip())
    if len(t) > 1 and len(t[-1]) <= 40 and (not source or source.lower()[:5] in t[-1].lower() or len(t[-1].split()) <= 4):
        title = " - ".join(t[:-1]) if len(t) > 2 else t[0]
    return title.strip()

# ---------------------------------------------------------------- desks

def _rx(pairs):
    return [(re.compile(p, re.I), w) for p, w in pairs]


RULES = {
    "markets": _rx([
        (r"\bwheat\b", 3), (r"\bcorn\b|\bmaize\b", 3), (r"\bsoy\w*", 3), (r"\brice\b", 3), (r"\bgrains?\b|\bcereals?\b", 3),
        (r"\bbarley\b|\bsorghum\b|\boats\b|\bpulses?\b|lentils?|chickpeas?|yellow peas?", 2),
        (r"oilseeds?|\bcanola\b|rapeseed|sunflower|palm oil|vegetable oils?|edible oils?", 3),
        (r"\bsugar\b|\bcocoa\b|\bcoffee\b|\bcotton\b", 2),
        (r"fertili[sz]ers?|\burea\b|potash|phosphates?|ammonia|nitrogen", 3),
        (r"\bcattle\b|\bbeef\b|\bpork\b|\bhogs?\b|\bpoultry\b|\beggs?\b|\bdairy\b|\bmilk\b|livestock", 1.5),
        (r"commodit", 2), (r"\bfutures\b|\bcbot\b|\bmatif\b|euronext", 1.5),
        (r"\bcrude\b|\bbrent\b|\bopec\b|(?<!palm )(?<!sunflower )(?<!vegetable )(?<!edible )(?<!cooking )\boil\b", 2),
        (r"natural gas|\blng\b|diesel", 1), (r"baltic dry|dry bulk|freight rates?", 1.5),
        (r"\bfarm(ers?|ing|s|land)?\b|\bcrops?\b|agricultur|agri\w*|agribusiness", 1),
        (r"\bprices?\b|\bexports?\b|\bimports?\b|\btenders?\b|\bharvest", 0.7),
    ]),
    "blacksea": _rx([
        (r"black sea|\bodes+a\b|chornomorsk|pivdennyi|izmail|\breni\b|\bdanube\b|bosp[ho]+rus|dardanelles|novorossiysk|"
         r"tuapse|\bazov\b|kerch|crimea|constan[tț]a|\bvarna\b|burgas|sulina|mykolaiv", 4),
        (r"red sea|suez|houthi|mandeb|hormuz|panama canal|\bstraits?\b|shipping lanes?", 3),
        (r"\bships?\b|shipping|vessels?|\bports?\b|tankers?|bulk carriers?|maritime|seafarers?|cargo|\bfleet\b|icebreaker", 1.5),
        (r"(ships?|vessels?|tankers?|cargo|shipping|freighters?)\W+(\w+\W+){0,4}(attack|hit|strike|struck|seiz|mines?|fire|sank|sunk)|"
         r"(attack|strike|drone|missile|mine)\w*\W+(\w+\W+){0,4}(ships?|vessels?|tankers?|ports?|terminals?)", 2),
        (r"ukrain\w*\W+(\w+\W+){0,3}(grain|exports?|ports?|harvest|wheat|corn|sea)|"
         r"russia\w*\W+(\w+\W+){0,3}(grain|wheat|exports?|ports?)", 3),
    ]),
    "politics": _rx([
        (r"\bbans?\b.{0,30}\bexports?\b|\bhalts?\b.{0,30}\bexports?\b|tariffs?|sanctions?|embargo|export bans?|export (curbs|restrictions?|quotas?|dut(y|ies))|"
         r"import (bans?|dut(y|ies)|quotas?)|trade (war|deal|talks|pact|agreement|dispute|barriers?|truce)|\bwto\b|"
         r"mercosur|free.trade|\bcepa\b", 3),
        (r"\btrade\b|\bdeal\b", 1.5),
        (r"\bwar\b|ceasefires?|truce|hostilities|pause in (fighting|attacks)|peace (talks|deal|plan|process)|invasion|"
         r"missiles?|drones?|air ?strikes?|\bstruck\b|\bstrikes?\b|\battacks?\b|offensive|\btroops\b|front ?line|"
         r"\bnato\b|shelling|bombard", 2),
        (r"\belections?\b|\bpresident\b|prime minister|government|parliament|summit|\bg7\b|\bg20\b|"
         r"european commission|kremlin|white house|minister", 1),
        (r"subsid|farm bill|common agricultural policy|farmers?\W+protest|protests?", 1.5),
    ]),
    "food": _rx([
        (r"food (prices?|inflation|security|insecurity|crisis|shortages?|aid|imports?|supply|supplies|costs?|system)", 4),
        (r"hunger|famine|malnutrition|starv", 3),
        (r"harvests?|\bcrops?\b|yields?|planting|sowing|growers?", 2),
        (r"drought|floods?|flooding|heat ?waves?|el ni[nñ]o|la ni[nñ]a|monsoon|rainfall|\bfrost\b|wildfires?|"
         r"cyclone|hurricane|typhoon|climate", 2),
        (r"locusts?|bird flu|avian (flu|influenza)|swine fever|foot.and.mouth|\bblight\b|h5n1", 3),
        (r"\bbread\b|cooking oil|groceries|grocery|supermarkets?|\bfood\b", 1.5),
    ]),
}
REGION = re.compile(r"ukrain|russia|china|india|iran|israel|gaza|yemen|sudan|egypt|turkey|türkiye|saudi|gulf|"
                    r"united states|\bus\b|\bu\.s\.|trump|brazil|argentina|indonesia|\beu\b|europe|syria|lebanon|"
                    r"pakistan|bangladesh|nigeria|ethiopia|kazakhstan|black sea|middle east", re.I)
TRADE = re.compile(r"\btrade\b|tariff|sanction|embargo|export|import|\bdeal\b|\bwto\b|subsid|farm", re.I)
THEATRE = re.compile(r"ukrain|russia|kremlin|putin|zelensk|black sea|crimea|iran|hormuz|gulf|red sea|yemen|houthi|"
                     r"saudi|kuwait|qatar|\buae\b|emirat|iraq|sudan|egypt|suez|china|taiwan|india|pakistan|turkey|türkiye|"
                     r"\bg20\b|\bg7\b|\bopec|\bwto\b|tariff|sanction", re.I)
STRONG_FOOD = re.compile(r"\bwheat\b|\bcorn\b|maize|\bsoy|\brice\b|\bgrain|fertili[sz]|food|famine|hunger|harvest|"
                         r"sunflower|oilseed|\bcrops?\b|cocoa|coffee|\bsugar\b|farm", re.I)
NOISE = re.compile(r"cocaine|drug (?:traffick|smuggl|cartel)|\bgold\b|\bsilver\b|copper|lithium|platinum|bitcoin|crypto|nasdaq composite|s&p 500|dow jones|"
                   r"stocks? to (buy|watch)|\betfs?\b|dividend|football|soccer|cricket|tennis|\bnba\b|\bnfl\b|golf\b|"
                   r"celebrit|oscars?|grammy|royal family|murder|stabbing|horoscope|recipe|quiz|crossword|podcast|"
                   r"obituar|\bdies at\b|fashion|movie|box office|netflix", re.I)
# Ukraine and the Black Sea lead the edition every day
HOME = re.compile(r"ukrain|\bodes+a\b|chornomorsk|pivdenn|\bizmail\b|\bdanube\b|black sea|bosp(?:h)?or|\bkyiv\b|zelensk|"
                  r"constan[tț]a|\bazov\b|novorossiysk|\bkerch\b", re.I)
HOME_BOOST = 2.0
BIG = re.compile(r"\brecord\b|\bbans?\b|\bbanned\b|halt|suspend|surge|soar|jump|spike|plunge|slump|tumble|crash|"
                 r"crisis|attack|strikes?\b|collapse|default|emergency|shortage|famine|\bwar\b|sanction|tariff|"
                 r"\bdeal\b|ceasefire|blockade|seize|closes?|closure|reopen", re.I)


def classify(title, teaser="", hint=None):
    """Score for each desk. Words in the headline count fully, words only in the teaser count half.
    A specialist outlet's own subject gets a small head start."""
    scores = {}
    for desk, rules in RULES.items():
        sc = 0.0
        for rx, w in rules:
            if rx.search(title):
                sc += w
            elif teaser and rx.search(teaser):
                sc += w / 2
        scores[desk] = sc
    if scores["politics"] >= 2:  # conflict and politics count most where they touch supply routes and big producers
        scores["politics"] += 1.5 if THEATRE.search(title) else (0.5 if REGION.search(title) else 0)
    if hint in scores:
        scores[hint] += 1
    return scores


FEATURE = re.compile(r"^(opinion|op-ed|column|comment|editorial|letters?|podcast|video|watch|listen|quiz|q&a|"
                     r"in pictures|photos|review|sponsored|advertis|webinar)\b|reflections on|\btips? (for|to)\b|"
                     r"how to |\bwhat to (know|watch)\b|grab a |\bkey numbers\b|\bpodcast\b|nominations open|"
                     r"\baward\b|answer your questions", re.I)
SHIP_MATTERS = re.compile(r"grain|wheat|corn|soy|fertili|bulk|tanker|\boil\b|crude|\blng\b|black sea|red sea|hormuz|"
                          r"suez|panama|bosp|danube|strait|sanction|attack|strike|drone|mine|seiz|blockade|"
                          r"freight rates?|baltic dry|insur", re.I)


def relevant(title, teaser, scores, hint=None):
    if FEATURE.search(title):
        return False
    if NOISE.search(title) and not STRONG_FOOD.search(title):
        return False
    if hint == "blacksea" and not SHIP_MATTERS.search(title):
        return False  # container-line deals, ship recycling and the like
    if max(scores.values()) < 3:
        return False
    if max(scores["markets"], scores["blacksea"], scores["food"]) < 3 and not (THEATRE.search(title) or TRADE.search(title)):
        return False  # politics that touches no supply route, big producer or trade measure
    return True


def pick_desk(scores):
    # A story that names a Black Sea place or sea lane belongs there first; otherwise the highest score.
    if scores["blacksea"] >= 4.5:
        return "blacksea"
    order = sorted(DESKS, key=lambda d: (-scores[d], DESKS.index(d)))
    return order[0]

# ---------------------------------------------------------------- grouping


def _idf(stories, key="tok"):
    df = Counter()
    for s in stories:
        df.update(s[key])
    n = max(len(stories), 1)
    return {t: math.log((n + 1) / (c + 0.5)) for t, c in df.items()}, df, n


def cluster(stories):
    """Groups stories that tell the same news. Shared rare words count far more than shared common ones."""
    idf, df, n = _idf(stories)
    rare = max(3, int(0.05 * n))  # a word in at most this many headlines says which event it is
    clusters, index = [], defaultdict(set)
    for s in sorted(stories, key=lambda s: (-s["weight"], s["time"])):
        T = s["tok"]
        wt = sum(idf[t] for t in T) or 1.0
        cand = Counter()
        for t in T:
            for ci in index[t]:
                cand[ci] += 1
        best, best_sim = None, 0.0
        for ci, n in cand.most_common(25):
            if n < 2:
                break
            for m in clusters[ci]["toks"][:8]:
                shared = T & m
                if len(shared) < 2 or not any(df[t] <= rare for t in shared):
                    continue
                sim = sum(idf[t] for t in shared) / min(wt, sum(idf[t] for t in m) or 1.0)
                if sim > best_sim:
                    best, best_sim = ci, sim
        when = s["time"]
        if best is not None and best_sim >= 0.5 and abs(_hours(when, clusters[best]["members"][0]["time"])) <= 48:
            c = clusters[best]
            c["members"].append(s)
            c["toks"].append(T)
        else:
            best = len(clusters)
            clusters.append({"members": [s], "toks": [T]})
        for t in T:
            index[t].add(best)
    return clusters


def _hours(a, b):
    return (datetime.strptime(a, ISO) - datetime.strptime(b, ISO)).total_seconds() / 3600


def score_cluster(c, now):
    members = c["members"]
    by_source = {}
    for m in members:
        by_source[m["source"]] = max(by_source.get(m["source"], 0), m["weight"])
    coverage = sum(sorted(by_source.values(), reverse=True)[:8])
    text = " ".join(m["title"] + " " + m.get("teaser", "") for m in members[:6])
    sc = Counter()
    for m in members:
        for d, v in m["scores"].items():
            sc[d] = max(sc[d], v)
    rel = min(max(sc.values()), 9)
    big = min(len(set(w.lower() for w in BIG.findall(" ".join(m["title"] for m in members[:6])))), 3)
    newest = max(m["time"] for m in members)
    age = max(_hours(now.strftime(ISO), newest), 0)
    base = coverage * 1.4 + rel * 1.0 + big * 1.0
    if HOME.search(" ".join(m["title"] for m in members[:6])):
        base += HOME_BOOST
    return {"score": round(base, 2), "fresh": round(base * 0.5 ** (age / 16), 2), "desk_scores": dict(sc),
            "sources": sorted(by_source, key=lambda s: -by_source[s]), "newest": newest,
            "oldest": min(m["time"] for m in members), "text": text}


def best_member(c):
    english = [m for m in c["members"] if m["lang"] == "en" and looks_english(m["title"])]
    pool = english or c["members"]
    return max(pool, key=lambda m: (m["weight"] + (0.3 if m["feed"] != "gdelt" else 0) - (0.5 if len(m["title"]) > 120 else 0),
                                    m["time"]))

# ---------------------------------------------------------------- the edition


def build(stories, now=None, prev=None):
    """From raw stories to today's edition. prev: the earlier edition of the same day, to keep written text."""
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(hours=36)).strftime(ISO)
    keep = []
    for s in stories:
        if s["time"] < since:
            continue
        s = dict(s)
        s["title"] = tidy_title(s["title"], s["source"])
        s["url"] = UTM.sub("", s["url"]).rstrip("?&")
        if s["lang"] == "en" and not looks_english(s["title"]):
            continue
        s["scores"] = classify(s["title"], s.get("teaser", ""), s.get("desk_hint"))
        if not relevant(s["title"], s.get("teaser", ""), s["scores"], s.get("desk_hint")):
            continue
        s["tok"] = tokens(s["title"])
        if len(s["tok"]) < 2:
            continue
        keep.append(s)
    groups = cluster(keep)
    day_ago = (now - timedelta(hours=24)).strftime(ISO)
    ranked = []
    for i, c in enumerate(groups):
        info = score_cluster(c, now)
        if info["newest"] < day_ago:
            continue
        lead = best_member(c)
        ranked.append({
            "id": f"s{i}",
            "headline": lead["title"],
            "url": lead["url"],
            "source": lead["source"],
            "sources": info["sources"],
            "n_sources": len(info["sources"]),
            "time": info["newest"],
            "first_seen": info["oldest"],
            "desk": pick_desk(info["desk_scores"]),
            "score": info["score"],
            "rank": info["fresh"],
            "lang": "en" if looks_english(lead["title"]) else lead["lang"],
            "teaser": lead.get("teaser", ""),
            "urls": [m["url"] for m in c["members"]][:12],
            "tokens": sorted(set().union(*c["toks"]))[:40],
        })
    ranked.sort(key=lambda r: -r["rank"])
    carry_text(ranked, prev)
    return edition(ranked, now, n_read=len(stories), n_kept=len(keep))


def carry_text(ranked, prev):
    """Keeps the written summary of a story already written earlier today (matched by a shared link)."""
    if not prev:
        return
    written = {}
    for item in prev.get("ranked", []):
        if item.get("what") or item.get("ai_headline"):
            for u in item.get("urls", []):
                written[u] = item
    for r in ranked:
        for u in r["urls"]:
            if u in written:
                w = written[u]
                for k in ("ai_headline", "what", "why", "lang_ok", "cards"):
                    if w.get(k):
                        r[k] = w[k]
                break


def select(ranked, top_n=5, per_desk=6, floor=6.0, thin=4.5, min_show=3):
    """Top stories (at most two from one desk), then the next best of each desk. Untranslated stories wait."""
    shown = [r for r in ranked if r["lang"] == "en" or r.get("lang_ok")]
    top, per = [], Counter()
    for r in shown:
        if len(top) >= top_n:
            break
        if per[r["desk"]] >= 2:
            continue
        top.append(r["id"])
        per[r["desk"]] += 1
    used = set(top)
    desks = {d: [] for d in DESKS}
    for r in shown:
        if r["id"] in used or len(desks[r["desk"]]) >= per_desk or r["score"] < floor:
            continue
        desks[r["desk"]].append(r["id"])
    for r in shown:  # a quiet desk still shows its best few, if they clear a lower bar
        d = desks[r["desk"]]
        if len(d) < min_show and r["id"] not in used and r["id"] not in d and r["score"] >= thin:
            d.append(r["id"])
    return top, desks


def edition(ranked, now, n_read=0, n_kept=0):
    top, desks = select(ranked)
    return {
        "date": now.strftime("%Y-%m-%d"),
        "updated": now.strftime(ISO),
        "lead": [],
        "top": top,
        "desks": desks,
        "stats": {"read": n_read, "relevant": n_kept, "stories": len(ranked),
                  "outlets": len({s for r in ranked for s in r["sources"]})},
        "ranked": ranked[:120],
    }

# ---------------------------------------------------------------- the week


def week(days, now=None, top_n=10, per_desk=4):
    """Rolls a week of daily editions into the stories that mattered most: big, and still in the news on several days."""
    items = []
    for d in days:
        for r in d.get("ranked", [])[:60]:
            if r["lang"] != "en" and not r.get("lang_ok"):
                continue
            r = dict(r)
            r["day"] = d["date"]
            r["tok"] = set(r.get("tokens", []))
            items.append(r)
    idf, _, _ = _idf(items)
    groups = []
    for r in sorted(items, key=lambda r: -r["score"]):
        placed = False
        for g in groups:
            shared = r["tok"] & g["tok"]
            if len(shared) < 3:
                continue
            sim = sum(idf[t] for t in shared) / (min(sum(idf[t] for t in r["tok"]), sum(idf[t] for t in g["tok"])) or 1)
            if sim >= 0.5 or set(r["urls"]) & g["urls"]:
                g["items"].append(r)
                g["days"].add(r["day"])
                g["urls"] |= set(r["urls"])
                placed = True
                break
        if not placed:
            groups.append({"items": [r], "days": {r["day"]}, "tok": r["tok"], "urls": set(r["urls"])})
    out = []
    for g in groups:
        lead = max(g["items"], key=lambda r: r["score"])
        sources = []
        for r in g["items"]:
            for s in r["sources"]:
                if s not in sources:
                    sources.append(s)
        out.append({k: lead.get(k) for k in ("id", "headline", "url", "source", "desk", "ai_headline", "what", "why", "time")}
                   | {"sources": sources, "n_sources": len(sources), "days": sorted(g["days"]),
                      "weight": round(max(r["score"] for r in g["items"]) + 2.0 * (len(g["days"]) - 1), 2)})
    out.sort(key=lambda r: -r["weight"])
    top, per = [], Counter()
    for r in out:
        if len(top) >= top_n:
            break
        if per[r["desk"]] >= 3:
            continue
        top.append(r)
        per[r["desk"]] += 1
    chosen = {id(r) for r in top}
    desks = {d: [r for r in out if r["desk"] == d and id(r) not in chosen][:per_desk] for d in DESKS}
    first = min((d["date"] for d in days), default="")
    last = max((d["date"] for d in days), default="")
    return {"from": first, "to": last, "top": top, "desks": desks, "n_days": len(days)}

# ---------------------------------------------------------------- run


def load_pool(path, now):
    try:
        pool = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        pool = []
    cut = (now - timedelta(hours=48)).strftime(ISO)
    return [s for s in pool if s.get("time", "") >= cut]


def merge_pool(pool, fresh):
    seen = {s["url"] for s in pool}
    for s in fresh:
        if s["url"] not in seen:
            pool.append(s)
            seen.add(s["url"])
    return pool


def gdelt_stories(cfg, now):
    from radar.http import session
    from radar.sources import news
    g = cfg.get("gdelt") or {}
    if not g:
        return []
    arts = news._one(session(), g["query"], g.get("timespan", "1d"))
    print(f"GDELT returned {len(arts)} articles")
    out = []
    for a in arts:
        d = a.get("seendate") or ""
        try:
            when = datetime.strptime(d[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        except ValueError:
            when = now
        dom = (a.get("domain") or "").lower()
        if (a.get("language") or "English") != "English" or not (a.get("url") or "").startswith("http"):
            continue
        out.append({"title": (a.get("title") or "").strip(), "url": a["url"], "teaser": "",
                    "time": min(when, now).strftime(ISO), "source": dom, "feed": "gdelt",
                    "weight": float(g.get("weights", {}).get(dom, g.get("default_weight", 0.7))),
                    "desk_hint": None, "lang": "en"})
    return out


def main(argv=None):
    argv = argv or sys.argv[1:]
    from radar.sources import feeds as feedmod
    from radar import newsout, writer
    now = datetime.now(timezone.utc)
    cfg = feedmod.load_config()
    pool_path = Path(os.environ.get("NEWS_POOL", ROOT / ".cache" / "news_pool.json"))
    if "--pool" in argv:
        pool = json.load(open(argv[argv.index("--pool") + 1], encoding="utf-8"))
        now = max(datetime.strptime(s["time"], ISO).replace(tzinfo=timezone.utc) for s in pool)
        status = {}
    else:
        fresh, status = feedmod.fetch_all(cfg["feeds"])
        ok = sum(1 for v in status.values() if v["ok"])
        print(f"feeds: {ok}/{len(status)} working, {len(fresh)} stories")
        for fid, v in status.items():
            if not v["ok"]:
                print(f"  feed {fid}: {v['error']}")
        try:
            g = gdelt_stories(cfg, now)
            print(f"GDELT: {len(g)} stories")
            fresh += g
        except Exception as e:  # GDELT often limits GitHub's shared addresses; the feeds carry the day without it
            print(f"GDELT skipped: {e}")
        pool = merge_pool(load_pool(pool_path, now), fresh)
        pool_path.parent.mkdir(parents=True, exist_ok=True)
        json.dump(pool, open(pool_path, "w", encoding="utf-8"), ensure_ascii=False)
    out_dir = ROOT / "data" / "news"
    out_dir.mkdir(parents=True, exist_ok=True)
    day_file = out_dir / f"{now:%Y-%m-%d}.json"
    prev = json.load(open(day_file, encoding="utf-8")) if day_file.exists() else None
    ed = build(pool, now, prev)
    ed["feeds_ok"] = sum(1 for v in status.values() if v["ok"]) if status else None
    ed["feeds_total"] = len(status) or None
    writer.write_edition(ed, prev)
    ed["top"], ed["desks"] = select(ed["ranked"])
    json.dump(ed, open(day_file, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    days = []
    for i in range(7):
        f = out_dir / f"{(now - timedelta(days=i)):%Y-%m-%d}.json"
        if f.exists():
            days.append(ed if i == 0 else json.load(open(f, encoding="utf-8")))
    wk = week(days, now)
    writer.write_week(wk, out_dir / "week.json")
    json.dump(wk, open(out_dir / "week.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    newsout.publish(ed, wk, cfg, now)
    print(f"edition {ed['date']}: {ed['stats']} | top: " + " / ".join(
        next(r["headline"] for r in ed["ranked"] if r["id"] == i)[:60] for i in ed["top"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
