"""Black Sea news headlines from the GDELT DOC API (free, no key).

Headlines only: title, outlet, date and link to the original article.
GDELT allows about one request every five seconds per address and GitHub's runners
share addresses, so it is asked a few times with pauses.
"""
import re
import time

import requests
URL = "https://api.gdeltproject.org/api/v2/doc/doc"
# A headline is kept if it names a Black Sea place, or pairs a shipping word with a country of the region.
LOC = re.compile(r"black sea|odes+a|chornomorsk|pivdennyi|izmail|\breni\b|danube|bosp[ho]+rus|istanbul strait|"
                 r"novorossiysk|tuapse|azov|crimea|sevastopol|kerch|constan[tț]a|varna|burgas|batumi|\bpoti\b|mykolaiv|"
                 r"sulina|suez|red sea|mandeb|houthi|hormuz|panama canal|gibraltar|ust-luga|vysotsk|klaip[eė]da|"
                 r"giurgiule|ukrainian grain|grain corridor", re.I)
SEA = re.compile(r"\b(ports?|ships?|shipping|vessels?|tankers?|cargo|grain|corridor|seafarers?|maritime|usvs?|"
                 r"sea drones?|naval|navy|freighters?|bulk carriers?|insur\w*)\b", re.I)
REGION = re.compile(r"ukrain|russia|turk|bulgaria|romania|georgia|belarus|poland|polish|hungar|slovak|moldov|"
                    r"lithuania|latvia|iran|yemen|egypt|saudi", re.I)


def relevant(title):
    return bool(LOC.search(title) or (SEA.search(title) and REGION.search(title)))
QUERY_CORRIDORS = ('("Suez Canal" OR "Red Sea" OR "Bab el-Mandeb" OR Houthi OR Hormuz OR "Panama Canal" OR Sulina '
                   'OR Izmail OR Danube OR "Ust-Luga" OR Klaipeda OR "Ukrainian grain" OR "grain transit") '
                   '(ship OR shipping OR vessel OR grain OR transit OR port OR attack) sourcelang:english')
QUERY = ('("Black Sea" OR Odesa OR Odessa OR Chornomorsk OR Izmail OR Bosphorus OR "grain corridor") '
         '(port OR ship OR vessel OR attack OR drone OR grain OR shipping) sourcelang:english')


def _one(sess, query, timespan):
    params = {"query": query, "mode": "artlist", "format": "json", "sort": "datedesc",
              "maxrecords": 75, "timespan": timespan}
    why = ""
    for i in range(5):
        if i:
            time.sleep(12 * i)
        try:
            r = requests.get(URL, params=params, timeout=60, headers=sess.headers)
        except requests.RequestException as e:
            why = repr(e)[:150]
            continue
        if r.status_code != 200:
            why = f"HTTP {r.status_code}"
            continue
        try:
            return r.json().get("articles", [])
        except ValueError:  # GDELT answers in plain text when it is busy
            why = r.text[:120]
    raise RuntimeError(f"GDELT: {why}")


def fetch(sess, limit=24, timespan="14d", queries=None):
    arts, errors = [], []
    for i, q in enumerate(queries or (QUERY, QUERY_CORRIDORS)):
        if i:
            time.sleep(6)  # GDELT asks for one request every five seconds
        try:
            got = _one(sess, q, timespan)
            arts += got
            print(f"GDELT query {i + 1}: {len(got)} articles")
        except RuntimeError as e:
            errors.append(str(e))
            print(f"GDELT query {i + 1}: {e}")
    if not arts and errors:
        raise RuntimeError("; ".join(errors))
    out, seen = [], set()
    for a in sorted(arts, key=lambda a: a.get("seendate") or "", reverse=True):
        title = re.split(r"\s+\|\s+", (a.get("title") or "").strip())[0].strip()  # drop " | Outlet name"
        key = re.sub(r"\W+", " ", title.lower())[:70]
        url = a.get("url") or ""
        if not title or key in seen or not url.startswith("https://") or not relevant(title):
            continue
        seen.add(key)
        d = a.get("seendate") or ""
        out.append({"title": title, "url": url, "source": a.get("domain", ""),
                    "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) >= 8 else ""})
        if len(out) >= limit:
            break
    return out
