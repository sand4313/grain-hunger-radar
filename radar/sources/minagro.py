"""Ukraine's official grain exports (Ministry of Agrarian Policy, from State Customs data).

The ministry publishes a season-to-date figure about twice a week, and Ukrainian agri
news sites republish it in a fixed form, e.g. "Станом на 4 грудня у 2026/2027 МР
Україна експортувала 8 млн 434 тис. тонн зернових та зернобобових культур, що на
4 млн 402 тис. тонн або на 34,2% менше, ніж торік."

This module finds those articles (ministry site and news feeds), reads the numbers,
and keeps a small history in data/ukraine_exports.csv. Every number is checked
before it is kept; a page that does not parse cleanly is skipped.
"""
import calendar
import csv
import html
import json
import re
from datetime import date, timedelta
from pathlib import Path

SOURCES = [
    "https://minagro.gov.ua/news",
    "https://ukragroconsult.com/feed/",
    "https://agrotimes.ua/feed/",
    "https://www.epravda.com.ua/rss/",
    "https://latifundist.com/rss",
    "https://agroportal.ua/rss",
    "https://www.ukrinform.ua/rss/rubric-economy",
    "https://dia.dp.gov.ua/feed/",
    "https://www.apk-inform.com/uk/rss",
    "https://zn.ua/rss/full.rss",
    "https://censor.net/includes/news_uk.xml",
    # GDELT finds older articles once they have dropped off the feeds
    "https://api.gdeltproject.org/api/v2/doc/doc?query=%D0%9C%D1%96%D0%BD%D0%B0%D0%B3%D1%80%D0%BE%D0%BF%D0%BE%D0%BB%D1%96%D1%82%D0%B8%D0%BA%D0%B8%20%D0%B5%D0%BA%D1%81%D0%BF%D0%BE%D1%80%D1%82&mode=artlist&format=json&sort=datedesc&maxrecords=50&timespan=21d",
]
FIELDS = ["date", "total_kt", "yoy", "wheat_kt", "corn_kt", "barley_kt", "mtd_kt", "ly_mtd_kt", "source", "fetched"]

MONTHS = {"січня": 1, "лютого": 2, "березня": 3, "квітня": 4, "травня": 5, "червня": 6, "липня": 7,
          "серпня": 8, "вересня": 9, "жовтня": 10, "листопада": 11, "грудня": 12}
MONTHS_IN = {"січні": 1, "лютому": 2, "березні": 3, "квітні": 4, "травні": 5, "червні": 6, "липні": 7,
             "серпні": 8, "вересні": 9, "жовтні": 10, "листопаді": 11, "грудні": 12}
NUM = r"(\d+(?:[.,]\d+)?)"
MLN = r"(?:млн\.?|мільйон\w*)"
TYS = r"(?:тис\.?|тисяч\w*)"
AMOUNT = re.compile(rf"{NUM}\s*{MLN}(?:\s*(\d{{1,3}})\s*{TYS})?|{NUM}\s*{TYS}", re.I)
CROPS = {"wheat_kt": "пшениц", "corn_kt": "кукурудз", "barley_kt": "ячм"}


def _f(x):
    return float(x.replace(",", "."))


def amount_kt(m):
    """Thousand tonnes from an AMOUNT match: '8 млн 434 тис.', '8,46 млн', '187 тис.'."""
    if m.group(1):
        kt = _f(m.group(1)) * 1000
        if m.group(2):
            kt += int(m.group(2))
        return round(kt, 1)
    return round(_f(m.group(3)), 1)


def html_text(page):
    page = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", page)
    page = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>", ". ", page)
    page = re.sub(r"<[^>]+>", " ", page)
    page = html.unescape(page).replace("\xa0", " ").replace(" ", " ")
    return re.sub(r"\s+", " ", page)


LY_WORDS = re.compile(r"торік|минул|проти|аналогічн|тоді як|попередн", re.I)
MTD_WORDS = re.compile(r"(?:у|в)\s+(?:" + "|".join(MONTHS_IN) + r")|на початок місяця|за місяць", re.I)
STEMS = re.compile("|".join(CROPS.values()), re.I)
GOODS = re.compile(r"пшениц|кукурудз|ячм|жит|борошн|горох|сорго|вівс|просо|гречк", re.I)


DATE_RE = r"станом на (?:(\d{1,2})(?:-?го)?|кінець)\s+(" + "|".join(MONTHS) + r")"


def _date(m, text, today):
    month = MONTHS[m.group(2).lower()]
    day = int(m.group(1)) if m.group(1) else None  # "станом на кінець листопада" = the month's last day
    season = re.search(r"(20\d\d)\s*/\s*(?:20)?\d\d\s*(?:МР|маркетинг)", text)
    if season:
        start = int(season.group(1))
        year = start if month >= 7 else start + 1
    else:  # the most recent such date that is not in the future
        year = today.year if (month, day) <= (today.month, today.day) else today.year - 1
    try:
        return date(year, month, day or calendar.monthrange(year, month)[1])
    except ValueError:
        return None


def _floor(when):
    """Smallest believable season total: Ukraine ships at least ~100 kt a month even under blockade."""
    start = date(when.year if when.month >= 7 else when.year - 1, 7, 1)
    return 100 * (when - start).days / 30.4


SEASON_WORDS = re.compile(r"з початку|\bМР\b|маркетинг|сезон|з липня", re.I)
SENT_END = re.compile(r"[.!?;]\s+(?=[А-ЯІЇЄҐA-Z])")


def _sentences(text):
    """(start, end) spans of sentences; 'тис. тонн' does not end one (lower case follows)."""
    spans, last = [], 0
    for b in SENT_END.finditer(text):
        spans.append((last, b.start() + 1))
        last = b.end()
    spans.append((last, len(text)))
    return spans


def _crop(text, stem_match):
    """Tonnage for one crop: '4,524 млн тонн кукурудзи' (amount right before) or 'пшениці — 4,65 млн'."""
    before = text[max(0, stem_match.start() - 60): stem_match.start()]
    bs = list(AMOUNT.finditer(before))
    if bs and re.fullmatch(r"\s*(?:тонн\w*)?\s*(?:українськ\w*\s*)?", before[bs[-1].end():]):
        return amount_kt(bs[-1])
    after = text[stem_match.end(): stem_match.end() + 90]
    a = AMOUNT.search(after)
    if a and a.start() < 50:
        between, tail = after[: a.start()], after[a.end(): a.end() + 22]
        owned_by_next = re.match(r"\s*(?:тонн\w*)?\s*(?:" + GOODS.pattern + ")", tail, re.I)
        if not STEMS.search(between) and not re.search(r"\bна\s*$", between) and not owned_by_next:
            return amount_kt(a)
    before = text[max(0, stem_match.start() - 60): stem_match.start()]
    bs = list(AMOUNT.finditer(before))
    if bs and not STEMS.search(before[bs[-1].end():]) and len(before) - bs[-1].end() < 25:
        return amount_kt(bs[-1])
    return None


def _amount_before(text, pos, reach=70):
    xs = list(AMOUNT.finditer(text, max(0, pos - reach), pos))
    return xs[-1] if xs else None


def parse(text, today=None):
    """Read the season-to-date export figures out of an article's text. None if not found."""
    today = today or date.today()
    dates = []
    for m in re.finditer(DATE_RE, text, re.I):
        when = _date(m, text, today)
        if when and when <= today + timedelta(days=1) and not re.match(r"[^.]{0,25}минулого", text[m.end():]):
            dates.append((m, when))
    if not dates:
        return None

    cands = []  # (score, -distance, kt, when, amount match, date match)
    for lo, hi in _sentences(text):
        sent = text[lo:hi]
        here = [(m, w) for m, w in dates if lo <= m.start() < hi]
        season = bool(SEASON_WORDS.search(sent))
        if not here and not season:
            continue
        if not here:  # a season sentence without its own date: use the nearest date before (or just after) it
            prior = [(m, w) for m, w in dates if m.start() < lo] or [(m, w) for m, w in dates if m.start() - hi < 400]
            if not prior:
                continue
            here = [prior[-1] if prior[0][0].start() < lo else prior[0]]
        m, when = here[0]
        for a in AMOUNT.finditer(text, lo, hi):
            near = (text[a.end(): a.end() + 70] + " " + text[max(lo, a.start() - 60): a.start()]).lower()
            before = text[max(lo, a.start() - 90): a.start()]
            other = re.search(r"олі|шрот|соняшник|соя|ріпак|м.яс|молок|цукр", text[a.end(): a.end() + 45], re.I)
            if not ("зерн" in near or "експорт" in near) or other or LY_WORDS.search(before) or MTD_WORDS.search(before[-60:]):
                continue
            if re.search(r"\bна\s*$", before):  # "на 4,4 млн тонн менше" is a difference
                continue
            kt = amount_kt(a)
            if not (_floor(when) <= kt <= 70000):
                continue
            if re.match(r"\s*(?:тонн\w*)?\s*(?:" + GOODS.pattern + ")", text[a.end(): a.end() + 30], re.I):
                continue  # "575 тис. тонн ячменю" is one crop, not the total
            cands.append((2 * int(season) + int(lo <= m.start() < hi), -abs(a.start() - m.start()), kt, when, a, m))
            break
    if not cands:
        return None
    cands.sort(key=lambda c: (c[0], c[3], c[2]), reverse=True)  # best context, latest date, then the larger figure
    _, _, total, when, a, m = cands[0]
    rec = {"date": when.isoformat(), "total_kt": total}

    # change on last season, near the total: "на 34,2% менше", or the last-year total
    seg = text[a.end(): a.end() + 260]
    pc = re.search(r"на\s*(\d+(?:[.,]\d+)?)\s*%\s*(менше|більше)", seg, re.I)
    if pc:
        rec["yoy"] = round((-1 if pc.group(2).lower() == "менше" else 1) * _f(pc.group(1)) / 100, 4)
    else:
        ly = re.search(r"проти|аналогічн\w* період\w*|станом на[^.]{0,30}?минулого року", seg, re.I)
        b = AMOUNT.search(seg, ly.end()) if ly else None
        if b and amount_kt(b) > total * 0.3:
            rec["yoy"] = round(total / amount_kt(b) - 1, 4)

    # crops, from the text after the date with bracketed last-year figures removed
    first = min(m.start(), a.start())
    body = re.sub(r"\([^)]{0,90}\)", " ", text[first: first + 2500])
    for key, stem in CROPS.items():
        for c in re.finditer(stem, body, re.I):
            v = _crop(body, c)
            if v is not None:
                rec[key] = v
                break
    if sum(rec.get(k) or 0 for k in CROPS) > total * 1.08:  # something was misread: keep the total only
        for k in CROPS:
            rec.pop(k, None)

    # month to date: "у грудні ... відвантажено 70 тис." or "становив 187 тис. тонн, тоді як ... 452 тис."
    floor = _floor(when)
    for t in re.finditer(r"тоді як", text):
        x = _amount_before(text, t.start(), 60)
        y = AMOUNT.search(text, t.end(), t.end() + 110)
        if x and y and amount_kt(x) < floor:
            rec["mtd_kt"], rec["ly_mtd_kt"] = amount_kt(x), amount_kt(y)
            break
    if "mtd_kt" not in rec:
        cur = re.search(r"з яких\s*" + AMOUNT.pattern.replace("(", "(?:").replace("(?:?:", "(?:") + r"[^.]{0,40}?(?:поточному місяці|у\s+(?:" + "|".join(MONTHS_IN) + "))", text, re.I)
        if cur:
            x = AMOUNT.search(text, cur.start())
            if x and amount_kt(x) < total:
                rec["mtd_kt"] = amount_kt(x)
                y = re.search(r"у т\.?\s*ч\.?\s*(?:в|у)\s+(?:" + "|".join(MONTHS_IN) + r")\s*[–—-]\s*", text[x.end(): x.end() + 400], re.I)
                if y:
                    z = AMOUNT.match(text, x.end() + y.end())
                    if z:
                        rec["ly_mtd_kt"] = amount_kt(z)
    if "mtd_kt" not in rec:
        mt = re.search(r"(?:у|в)\s+(" + "|".join(MONTHS_IN) + r")\b[^.]{0,90}?(?:відвантажено|експортовано|пішло|відправлено)\s*", text, re.I)
        if mt:
            x = AMOUNT.match(text, mt.end())
            if x and amount_kt(x) < max(floor, 1):
                rec["mtd_kt"] = amount_kt(x)
                ly = re.search(r"(?:у|в)\s+" + mt.group(1) + r"\s*[–—-]\s*", text[x.end(): x.end() + 400], re.I)
                y = AMOUNT.match(text, x.end() + ly.end()) if ly else None
                if y:
                    rec["ly_mtd_kt"] = amount_kt(y)
    return rec


# --- finding the articles ------------------------------------------------------------
def candidates(page, base):
    """(title, url) pairs from an RSS feed or an HTML listing page."""
    out = []
    if page.lstrip().startswith("{"):  # GDELT
        try:
            return [(a.get("title", ""), a.get("url", "")) for a in json.loads(page).get("articles", [])]
        except ValueError:
            return []
    items = re.findall(r"(?is)<item\b.*?</item>", page)
    if items:
        for it in items:
            t = re.search(r"(?is)<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", it)
            ln = re.search(r"(?is)<link>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</link>", it)
            if t and ln:
                out.append((html.unescape(re.sub(r"<[^>]+>", "", t.group(1))).strip(), ln.group(1).strip()))
    else:
        root = re.match(r"https?://[^/]+", base).group(0)
        for href, inner in re.findall(r'(?is)<a\b[^>]*href="([^"#]+)"[^>]*>(.*?)</a>', page):
            title = html.unescape(re.sub(r"<[^>]+>", " ", inner)).strip()
            if href.startswith("/"):
                href = root + href
            if href.startswith("http"):
                out.append((re.sub(r"\s+", " ", title), href))
    return out


def relevant(title):
    t = title.lower()
    return "експорт" in t and ("зерн" in t or "пшениц" in t or "кукурудз" in t)


def fetch(sess, today=None, log=print, max_articles=12):
    """The most recent export record found online (or None), with the source page."""
    today = date.fromisoformat(today) if isinstance(today, str) else (today or date.today())
    links, seen = [], set()
    for src in SOURCES:
        try:
            r = sess.get(src, timeout=40)
            r.raise_for_status()
            found = [(t, u) for t, u in candidates(r.text, src) if relevant(t)]
            log(f"minagro source {src}: {len(found)} export headlines")
        except Exception as e:
            log(f"minagro source {src}: {e!r}"[:200])
            continue
        for t, u in found:
            if u not in seen:
                seen.add(u)
                links.append(u)
    recs = []
    for u in links[:max_articles]:
        try:
            r = sess.get(u, timeout=40)
            r.raise_for_status()
            rec = parse(html_text(r.text), today)
        except Exception as e:
            log(f"minagro article {u}: {e!r}"[:200])
            continue
        if rec:
            rec["source"] = u
            recs.append(rec)
    if not recs:
        return None
    recs.sort(key=lambda x: (x["date"], len(x)), reverse=True)
    return recs


# --- history --------------------------------------------------------------------------
def read_history(path):
    path = Path(path)
    if not path.exists():
        return []
    out = []
    for row in csv.DictReader(path.open()):
        rec = {"date": row["date"], "source": row.get("source", ""), "fetched": row.get("fetched", "")}
        for k in FIELDS:
            if k not in rec and row.get(k) not in (None, ""):
                rec[k] = float(row[k])
        out.append(rec)
    return sorted(out, key=lambda r: r["date"])


def add_records(path, recs, fetched):
    """Append records for dates not yet in the history. Returns the full history."""
    hist = read_history(path)
    have = {r["date"] for r in hist}
    new = []
    for r in recs or []:
        if r["date"] in have:
            continue
        prev = [h for h in hist if h["date"] < r["date"]]
        if prev and r["total_kt"] < prev[-1]["total_kt"] - 50:  # season totals only go up
            continue
        have.add(r["date"])
        new.append(dict(r, fetched=fetched))
    if new:
        path = Path(path)
        exists = path.exists()
        with path.open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
            if not exists:
                w.writeheader()
            for r in new:
                w.writerow(r)
    return read_history(path)
