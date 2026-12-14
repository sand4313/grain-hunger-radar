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
                 r"novorossiysk|tuapse|azov|crimea|sevastopol|kerch|constan[tț]a|varna|burgas|batumi|\bpoti\b|mykolaiv", re.I)
SEA = re.compile(r"\b(ports?|ships?|shipping|vessels?|tankers?|cargo|grain|corridor|seafarers?|maritime|usvs?|"
                 r"sea drones?|naval|navy|freighters?|bulk carriers?|insur\w*)\b", re.I)
REGION = re.compile(r"ukrain|russia|turk|bulgaria|romania|georgia", re.I)


def relevant(title):
    return bool(LOC.search(title) or (SEA.search(title) and REGION.search(title)))
QUERY = ('("Black Sea" OR Odesa OR Odessa OR Chornomorsk OR Izmail OR Bosphorus OR "grain corridor") '
         '(port OR ship OR vessel OR attack OR drone OR grain OR shipping) sourcelang:english')


def fetch(sess, limit=12, timespan="14d"):
    params = {"query": QUERY, "mode": "artlist", "format": "json", "sort": "datedesc",
              "maxrecords": 75, "timespan": timespan}
    arts, why = None, ""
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
            arts = r.json().get("articles", [])
            break
        except ValueError:  # GDELT answers in plain text when it is busy
            why = r.text[:120]
    if arts is None:
        raise RuntimeError(f"GDELT: {why}")
    out, seen = [], set()
    for a in arts:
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
