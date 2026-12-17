"""The reader site: place finding, the daily quiz, tidy numbers, and a full build of every page."""
import json
import re
from pathlib import Path

from radar import places, site

ROOT = Path(__file__).resolve().parent.parent


def snap():
    corr = [{"id": "ua_odesa_sea", "name": "Greater Odesa sea corridor", "country": "Ukraine", "status": "stopped",
             "label": "All but stopped", "level": 3, "status_note": "All but stopped since late July", "verified": "2026-12-14"},
            {"id": "ua_danube", "name": "Danube ports", "country": "Ukraine", "status": "disrupted", "label": "Disrupted",
             "level": 2, "status_note": "Working, under attack", "verified": "2026-12-14"},
            {"id": "hormuz", "name": "Strait of Hormuz", "country": "", "status": "closed", "label": "Closed", "level": 3,
             "status_note": "Effectively closed to normal traffic.", "verified": "2026-12-14"}]
    countries = [
        {"name": "Egypt", "iso3": "EGY", "num": "818", "risk": 52, "risk_band": "Elevated", "risk_change": 1, "fx": "EGP",
         "fx_change_30d": 0.009, "grain": {"stocks_to_use": 0.142, "import_dependence": 0.535, "imports": 23700},
         "risk_parts": {"fx": 9, "stocks": 86, "imports": 54}},
        {"name": "Sudan", "iso3": "SDN", "num": "729", "risk": 78, "risk_band": "Severe", "risk_change": 0},
        {"name": "Ukraine", "iso3": "UKR", "num": "804", "risk": None, "risk_band": "No data", "role": "exporter",
         "psd": {"wheat": {"exports": 10500, "exports_vs_avg": 0.62, "production": 26500, "production_vs_avg": 1.06}}},
    ]
    months = [f"2026-{m:02d}" for m in range(1, 12)]
    return {
        "as_of": "2026-12-16", "mode": "live", "countries": countries,
        "global_prices": {"Wheat, US HRW": [{"month": m, "value": 300 + i} for i, m in enumerate(months[:-1])] + [{"month": "2026-11", "value": 281}]},
        "fao_index": [{"month": "2026-10", "food": 133.7, "cereals": 116.8, "oils": 199.2},
                      {"month": "2026-11", "food": 132.0, "cereals": 113.6, "oils": 198.3}],
        "enso": {"latest": {"season": "SON", "year": 2026, "anom": 2.73}, "phase": "Strong El Nino"},
        "corridors": {"corridors": corr},
        "black_sea": {"read": {"as_of": "2026-12-16", "status": "Severely disrupted", "level": 3,
                               "headline": "Ukrainian grain exports are severely disrupted",
                               "paragraphs": ["In November Ukraine shipped 1.31 Mt of grain, against 2.76 Mt (to 2026-12-04)."],
                               "key_numbers": [{"label": "Romanian ports, exports in the week", "value": "620 kt", "sub": "+18% against the norm"}],
                               "ukraine": {"total_kt": 8434, "yoy": -0.342, "ratio": 0.48, "date": "2026-12-04",
                                           "last_month": {"month": "November", "kt": 1313, "ly_kt": 2758, "ratio": 0.48}},
                               "buyers": [{"iso3": "SDN", "name": "Sudan", "tender": "High", "imports_kt": 2700, "risk": 78}]},
                      "exporters": [{"name": n, "route": "x", "wheat_kt": w, "wheat_vs_avg": 1.0, "corn_kt": 1000}
                                    for n, w in (("Russia", 38000), ("European Union", 32500), ("Canada", 30500), ("Australia", 24500))]},
    }


def edition():
    def r(i, head, desk, teaser="", rank=5.0):
        return {"id": i, "headline": head, "url": f"https://example.com/{i}", "source": "BBC", "sources": ["BBC", "DW", "FT"],
                "n_sources": 3, "time": "2026-12-17T01:00:00Z", "desk": desk, "rank": rank, "teaser": teaser}
    ranked = [r("a", "India and EU sign trade deal", "politics", rank=20),
              r("b", "Odesa port hit by drones as grain ships wait", "blacksea", rank=8),
              r("c", "Iran attacks tankers near Hormuz", "blacksea", rank=15)]
    return {"date": "2026-12-17", "updated": "2026-12-17T01:29:28Z", "lead": [], "top": ["a", "c"],
            "desks": {"politics": ["a"], "blacksea": ["b", "c"]}, "ranked": ranked,
            "stats": {"stories": 3, "outlets": 3}, "feeds_ok": 40}


def test_places_ports_before_countries_and_headline_first():
    p = places.find("Russian drones hit Odesa port", "Ukraine says grain terminals were damaged")
    assert p[0]["name"] == "Odesa, Ukraine" and p[0]["iso3"] == "UKR"
    assert places.find("Turkey prices climb before the holidays") == []
    assert "SSD" in places.countries("Fighting in South Sudan cuts food supplies")
    assert "SDN" not in places.countries("Fighting in South Sudan cuts food supplies")
    assert "USA" not in places.countries("Latin American coffee growers")
    assert "GBR" not in places.countries("Tanker sinks", "UK Maritime Trade Operations said a tanker sank")


def test_quiz_is_the_same_all_day_and_answer_is_right():
    s = snap()
    q1, q2 = site.quiz_of_day(s, "2026-12-17"), site.quiz_of_day(s, "2026-12-17")
    assert q1 == q2 and 0 <= q1["a"] < len(q1["opts"])
    for q in site.quiz_bank(s):
        assert q["opts"][q["a"]] and len(set(q["opts"])) == len(q["opts"])


def test_tidy_dates_and_minus():
    assert site.tidy("to 2026-12-04, -34% on 2026-11; 90-day") == "to 4 December, −34% on November 2026; 90-day"


def test_ukraine_and_black_sea_lead():
    st = site.ordered_stories(edition(), site._desk_names())
    assert st[0]["id"] == "b"
    pins = site.pins(snap(), st)
    assert pins[0]["place"] == "Odesa, Ukraine" and pins[0]["own"]


def test_country_summary_plain_words():
    s = snap()
    eg = site.country_summary(s["countries"][0])
    assert "Egypt is at elevated food risk: 52 out of 100" in eg["line"] and len(eg["tiles"]) == 4
    ua = site.country_summary(s["countries"][2])
    assert "watched for supply" in ua["line"] and ua["tiles"][0]["v"] == "10.5 Mt"


def test_build_writes_every_page(tmp_path):
    s, ed = snap(), edition()
    (tmp_path / "style.css").write_text("")
    names = site.build(s, tmp_path, ed=ed, wk={"from": "2026-12-11", "to": "2026-12-17", "top": [], "desks": {}})
    assert set(names) == {"index.html", "news.html", "map.html", "blacksea.html", "prices.html", "countries.html"}
    for n in names:
        html = (tmp_path / n).read_text()
        assert html.startswith("<!doctype html>") and 'class="tabbar"' in html and "Agro" not in html
        assert not re.search(r"__[A-Z]+__", html)
    today = (tmp_path / "index.html").read_text()
    data = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', today, re.S).group(1))
    assert data["pins"][0]["place"] == "Odesa, Ukraine" and data["quiz"]
    assert "From Odesa to your plate" in today and "Grain route board" in today
    assert (tmp_path / "static" / "geo.json").exists()


def test_retrofit_swaps_masthead_and_adds_tabs():
    old = '<body><header class="mast"><div>old</div></header><main></main></body>'
    new = site.retrofit(old, "traders", depth=1)
    assert "old" not in new and 'href="../traders.html" aria-current=page' in new and 'class="tabbar"' in new


def test_old_figures_say_their_date():
    from radar.blacksea import _first_days
    assert _first_days("2026-12-04") == "The first four days of December"
    s = snap()
    s["corridors"]["corridors"][0]["fresh"] = False
    board = site._board(s)
    assert "As of 14 Dec: " in board
    chain = site._chain(s)
    assert "<b>14 Dec:</b>" in chain and "Now:" not in chain
    items = site.stale_report({**s, "as_of": "2026-12-30"})
    assert any("export figures are" in i for i in items)
