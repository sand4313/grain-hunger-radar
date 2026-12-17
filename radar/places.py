"""Finds where a story happens, so it can be pinned on the map and listed on a country's page.

Ports, rivers and sea lanes win over countries, and a place named in the headline wins over one named
only in the outlet's teaser. Country points come from templates/static/geo.json (scripts/make_geo.py).
"""
import json
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Specific places first: (pattern, display name, lon, lat, iso3 or None)
SPOTS = [
    (r"\bOdes+a\b|\bChornomorsk\b|\bPivdennyi\b|\bYuzhny\b", "Odesa, Ukraine", 30.73, 46.48, "UKR"),
    (r"\bIzmail\b|\bReni\b|\bDanube\b", "Danube ports", 28.83, 45.35, "UKR"),
    (r"\bMykolaiv\b|\bNikolaev\b", "Mykolaiv, Ukraine", 31.99, 46.97, "UKR"),
    (r"\bConstan[tț]a\b", "Constanța, Romania", 28.65, 44.17, "ROU"),
    (r"\bBosp(?:h)?or(?:u)?s\b|\bTurkish Straits\b", "Bosphorus", 29.05, 41.12, "TUR"),
    (r"\bKerch\b", "Kerch Strait", 36.5, 45.3, None),
    (r"\bAzov\b", "Sea of Azov", 36.5, 46.1, None),
    (r"\bNovorossiysk\b", "Novorossiysk, Russia", 37.77, 44.72, "RUS"),
    (r"\bBlack Sea\b", "Black Sea", 34.0, 43.4, None),
    (r"\bHormuz\b", "Strait of Hormuz", 56.3, 26.6, None),
    (r"\bBab[ -]el[ -]Mandeb\b|\bHouthis?\b", "Bab el-Mandeb", 43.3, 12.6, None),
    (r"\bRed Sea\b", "Red Sea", 38.5, 20.0, None),
    (r"\bSuez\b", "Suez Canal", 32.35, 30.5, "EGY"),
    (r"\bPanama Canal\b", "Panama Canal", -79.7, 9.1, "PAN"),
    (r"\bMalacca\b", "Strait of Malacca", 100.5, 3.0, None),
    (r"\bGibraltar\b", "Gibraltar", -5.6, 35.95, None),
    (r"\bMississippi\b", "Mississippi River", -90.6, 33.0, "USA"),
    (r"\bGaza\b", "Gaza", 34.4, 31.4, None),
    (r"\bEuropean Union\b|\bEU\b|\bBrussels\b|\bEurozone\b", "European Union", 4.35, 50.85, None),
    (r"\bG20\b|\bG7\b|\bCOP\d\d\b|\bWTO\b", None, None, None, None),  # summits: no single place
]

# Other names people use for a country: name in geo.json -> extra patterns
ALIASES = {
    "United States of America": (r"\bU\.?S\.?A?\b(?!\$)|\bUnited States\b|(?<!Latin )(?<!South )(?<!Central )(?<!North )"
                                 r"\bAmerican?s?\b|\bWashington\b|\bTrump\b|\bUSDA\b"),
    "United Kingdom": r"\bU\.?K\.?\b(?! Maritime)|\bBritain\b|\bBritish\b|\bEngland\b|\bScotland\b|\bWales\b|\bLondon\b",
    "Russia": r"\bRussian?s?\b|\bMoscow\b|\bKremlin\b|\bPutin\b",
    "Ukraine": r"\bUkrainian?s?\b|\bKyiv\b|\bKiev\b|\bZelensky\b",
    "China": r"\bChinese\b|\bBeijing\b|\bCOFCO\b|\bSinograin\b",
    "India": r"\bIndian\b(?! Ocean)|\bModi\b|\bNew Delhi\b",
    "Turkey": r"\bT[üu]rkiye\b|\bTurkish\b|\bAnkara\b|\bIstanbul\b",
    "Egypt": r"\bEgyptian\b|\bCairo\b|\bMostakbal Misr\b",
    "Brazil": r"\bBrazilian\b",
    "Argentina": r"\bArgentin(?:e|ian)\b|\bBuenos Aires\b",
    "Australia": r"\bAustralian\b|\bASX\b",
    "Canada": r"\bCanadian\b|\bOttawa\b",
    "France": r"\bFrench\b|\bParis\b",
    "Germany": r"\bGerman\b|\bBerlin\b",
    "Poland": r"\bPolish\b|\bWarsaw\b",
    "Romania": r"\bRomanian\b|\bBucharest\b",
    "Bulgaria": r"\bBulgarian\b|\bVarna\b|\bBurgas\b",
    "Hungary": r"\bHungarian\b|\bBudapest\b",
    "Slovakia": r"\bSlovak\b",
    "Moldova": r"\bMoldovan\b",
    "Belarus": r"\bBelarusian\b|\bMinsk\b",
    "Japan": r"\bJapanese\b|\bTokyo\b",
    "South Korea": r"\bSouth Korean?\b|\bSeoul\b",
    "Indonesia": r"\bIndonesian\b|\bJakarta\b",
    "Malaysia": r"\bMalaysian\b",
    "Vietnam": r"\bVietnamese\b|\bViet Nam\b",
    "Thailand": r"\bThai\b",
    "Philippines": r"\bPhilippine\b|\bFilipino\b|\bManila\b",
    "Pakistan": r"\bPakistani\b",
    "Bangladesh": r"\bBangladeshi\b",
    "Iran": r"\bIranian\b|\bTehran\b",
    "Iraq": r"\bIraqi\b",
    "Israel": r"\bIsraeli\b",
    "Saudi Arabia": r"\bSaudi\b|\bRiyadh\b",
    "Qatar": r"\bQatari\b",
    "United Arab Emirates": r"\bUAE\b|\bEmirati\b",
    "Nigeria": r"\bNigerian\b",
    "Kenya": r"\bKenyan\b",
    "Ethiopia": r"\bEthiopian\b",
    "Sudan": r"\bSudanese\b",
    "S. Sudan": r"\bSouth Sudan(?:ese)?\b",
    "Morocco": r"\bMoroccan\b",
    "Algeria": r"\bAlgerian\b",
    "Tunisia": r"\bTunisian\b",
    "Mexico": r"\bMexican\b",
    "Syria": r"\bSyrian\b",
    "Lebanon": r"\bLebanese\b",
    "Yemen": r"\bYemeni\b",
    "Kazakhstan": r"\bKazakh(?:stani)?\b",
    "Dem. Rep. Congo": r"\bDR ?Congo\b|\bDemocratic Republic of (?:the )?Congo\b",
    "Central African Rep.": r"\bCentral African Republic\b",
    "Dominican Rep.": r"\bDominican Republic\b",
    "Bosnia and Herz.": r"\bBosnia\b",
    "Côte d'Ivoire": r"\bIvory Coast\b|\bC[oô]te d.Ivoire\b",
    "Czechia": r"\bCzech\b",
    "New Zealand": r"\bNew Zealand\b|\bKiwi\b",
}
# Names that are also everyday words or people's names: only the aliases above count for these
SKIP_NAME = {"Chad", "Jordan", "Georgia", "Turkey", "Guinea", "Niger", "W. Sahara", "Fr. S. Antarctic Lands"}
# A country name followed by one of these words is about a food or a person, not the place
NOT_PLACE = r"(?!\s+(?:prices?|meat|farmers?|growers?|production|sales|dinner|breast|hens?))"


@lru_cache(maxsize=1)
def _geo():
    return json.load(open(ROOT / "templates" / "static" / "geo.json", encoding="utf-8"))


@lru_cache(maxsize=1)
def _iso3():
    try:
        import pycountry
    except ImportError:
        return {}
    out = {}
    for num in _geo()["countries"]:
        c = pycountry.countries.get(numeric=num)
        if c:
            out[num] = c.alpha_3
    return out


@lru_cache(maxsize=1)
def _rules():
    rules = []
    for pat, name, lon, lat, iso in SPOTS:
        rules.append((re.compile(pat), name, lon, lat, iso, 0))
    iso = _iso3()
    # big countries are pinned at their capital rather than the middle of the map
    capital = {"Russia": (37.62, 55.75), "Canada": (-75.7, 45.4), "China": (116.4, 39.9), "Brazil": (-47.9, -15.8),
               "Australia": (149.1, -35.3), "Kazakhstan": (71.4, 51.2), "Indonesia": (106.8, -6.2)}
    for num, (lon, lat, name) in _geo()["countries"].items():
        lon, lat = capital.get(name, (lon, lat))
        pats = []
        if name not in SKIP_NAME:
            pats.append(r"\b" + re.escape(name) + r"\b" + NOT_PLACE)
        if name in ALIASES:
            pats.append(ALIASES[name])
        if not pats:
            continue
        display = {"United States of America": "United States", "S. Sudan": "South Sudan",
                   "Dem. Rep. Congo": "DR Congo", "Central African Rep.": "Central African Republic",
                   "Dominican Rep.": "Dominican Republic", "Bosnia and Herz.": "Bosnia and Herzegovina"}.get(name, name)
        rules.append((re.compile("|".join(pats)), display, lon, lat, iso.get(num), 1))
    # longer names first, so "South Sudan" is found before "Sudan"
    rules.sort(key=lambda r: (r[5], -len(r[1] or "")))
    return rules


def find(headline, teaser=""):
    """Places in a story, best first: [{"name", "lon", "lat", "iso3"}]."""
    found, seen = [], set()
    for text, weight in ((headline or "", 0), (teaser or "", 2)):
        taken = []
        for rx, name, lon, lat, iso, kind in _rules():
            for m in rx.finditer(text):
                span = (m.start(), m.end())
                if any(a < span[1] and span[0] < b for a, b in taken):
                    continue
                taken.append(span)
                if name and name not in seen:
                    seen.add(name)
                    found.append((weight + kind, m.start(), {"name": name, "lon": lon, "lat": lat, "iso3": iso}))
                break
    found.sort(key=lambda f: (f[0], f[1]))
    return [f[2] for f in found]


def countries(headline, teaser=""):
    """ISO3 codes of the countries a story is about (ports count for their country)."""
    out = []
    for p in find(headline, teaser):
        if p["iso3"] and p["iso3"] not in out:
            out.append(p["iso3"])
    return out
