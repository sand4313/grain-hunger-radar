"""Black Sea news headlines from the GDELT DOC API (free, no key).

Headlines only: title, outlet, date and link to the original article.
GDELT allows about one request every five seconds per address and GitHub's runners
share addresses, so it is asked a few times with pauses.
"""
import time

import requests
URL = "https://api.gdeltproject.org/api/v2/doc/doc"
QUERY = ('("Black Sea" OR Odesa OR Odessa OR Chornomorsk OR Izmail OR Bosphorus OR "grain corridor") '
         '(port OR ship OR vessel OR attack OR drone OR grain OR shipping) sourcelang:english')


def fetch(sess, limit=12, timespan="14d"):
    params = {"query": QUERY, "mode": "artlist", "format": "json", "sort": "datedesc",
              "maxrecords": 50, "timespan": timespan}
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
        title = (a.get("title") or "").strip()
        key = title.lower()[:70]
        url = a.get("url") or ""
        if not title or key in seen or not url.startswith("https://"):
            continue
        seen.add(key)
        d = a.get("seendate") or ""
        out.append({"title": title, "url": url, "source": a.get("domain", ""),
                    "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) >= 8 else ""})
        if len(out) >= limit:
            break
    return out
