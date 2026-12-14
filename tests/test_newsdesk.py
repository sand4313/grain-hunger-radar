from datetime import datetime, timezone

from radar import newsdesk as nd
from radar.sources import feeds

NOW = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)


def s(title, source, hours_ago=1, weight=1.0, hint=None, lang="en", teaser="", url=None):
    t = NOW.timestamp() - hours_ago * 3600
    return {"title": title, "url": url or f"https://{source.replace(' ', '').lower()}.example/{abs(hash(title))}",
            "teaser": teaser, "time": datetime.fromtimestamp(t, timezone.utc).strftime(nd.ISO), "source": source,
            "feed": source.lower(), "weight": weight, "desk_hint": hint, "lang": lang}


STORIES = [
    s("India bans wheat exports to cool record domestic prices", "BBC", 2, 1.4),
    s("India halts wheat exports as domestic prices hit record", "Bloomberg", 3, 1.5),
    s("Wheat futures jump after India export ban", "Nasdaq", 1, 1.0, "markets"),
    s("Russia confirms Christmas and New Year ceasefires in Ukraine", "BBC", 1, 1.4),
    s("Kremlin confirms holiday ceasefire with Ukraine", "DW", 2, 1.2),
    s("Drone attack damages grain terminal at Izmail port on the Danube", "Ukrinform", 4, 1.0),
    s("Baltic Dry Index falls to 3239, down 8 points", "Hellenic Shipping News", 3, 1.0, "blacksea"),
    s("Gold drifts lower on hawkish Fed signals", "Nasdaq", 2, 1.0, "markets"),
    s("Celebrity chef opens new restaurant in London", "The Guardian", 2, 1.3),
    s("Drought cuts Argentina soybean harvest outlook", "Grain Central", 5, 1.0, "markets"),
    s("Union avec LFI : Les Écologistes, sauvés ou enterrés ?", "Politico Europe", 1, 1.2),
    s("Чому господарство на Полтавщині відмовилося від кукурудзи", "AgroTimes", 1, 0.9, "blacksea", lang="uk"),
    s("EU and Mercosur sign trade deal despite farmer protests", "Politico Europe", 6, 1.2),
    s("Old wheat story from last week", "BBC", 60, 1.4),
]


def test_tidy_title_drops_outlet_tail():
    assert nd.tidy_title("Wheat prices jump - Reuters", "reuters.com") == "Wheat prices jump"
    assert nd.tidy_title("Grain deal | Financial Times", "Financial Times") == "Grain deal"
    assert nd.tidy_title("Russia-Ukraine talks resume", "BBC") == "Russia-Ukraine talks resume"


def test_tokens_merge_word_forms():
    assert {"wheat", "export", "india"} <= nd.tokens("India's wheat exports")
    assert "corn" in nd.tokens("Maize prices")


def test_classify_and_filter():
    sc = nd.classify("India bans wheat exports")
    assert sc["markets"] >= 3 and sc["politics"] >= 3
    for text, hint in [("Gold drifts lower on hawkish Fed signals", "markets"),
                       ("Celebrity chef opens new restaurant in London", None),
                       ("Grab a bar napkin: 5 key numbers for any farm business", "markets"),
                       ("Opinion: Reflections on World Soil Day 2026", "markets"),
                       ("Hapag-Lloyd sweetens $4.2bn ZIM deal with German state backing", "blacksea")]:
        assert not nd.relevant(text, "", nd.classify(text, "", hint), hint), text
    text = "UK cereal output hits lowest level in four decades"
    assert nd.relevant(text, "", nd.classify(text, "", "markets"), "markets")
    assert nd.pick_desk(nd.classify("Drone attack damages grain terminal at Izmail port on the Danube")) == "blacksea"
    sc = nd.classify("Pakistan holds rates, sees inflation returning to target", "Food inflation eased in November.")
    assert sc["food"] < 3


def test_build_groups_ranks_and_filters():
    ed = nd.build(STORIES, NOW)
    by_head = {r["headline"]: r for r in ed["ranked"]}
    india = [r for r in ed["ranked"] if "India" in r["headline"]]
    assert len(india) == 1 and india[0]["n_sources"] == 3
    cease = [r for r in ed["ranked"] if "ceasefire" in r["headline"].lower()]
    assert len(cease) == 1 and cease[0]["n_sources"] == 2
    assert not any("Gold" in h or "Celebrity" in h or "Écologistes" in h or "Old wheat" in h for h in by_head)
    top = [next(r for r in ed["ranked"] if r["id"] == i) for i in ed["top"]]
    assert top[0]["headline"] == india[0]["headline"]
    shown = set(ed["top"]) | {i for v in ed["desks"].values() for i in v}
    assert not any(r["lang"] == "uk" and r["id"] in shown for r in ed["ranked"])  # untranslated stories wait


def test_written_text_is_kept_through_the_day():
    ed = nd.build(STORIES, NOW)
    r = ed["ranked"][0]
    r["what"], r["why"], r["ai_headline"] = "What happened.", "Why it matters.", "Clear headline"
    later = nd.build(STORIES + [s("Indian wheat export ban lifts Black Sea prices", "Financial Times", 0.5, 1.4)], NOW, prev=ed)
    same = next(x for x in later["ranked"] if set(x["urls"]) & set(r["urls"]))
    assert same["what"] == "What happened." and same["ai_headline"] == "Clear headline"


def test_week_rewards_stories_that_stay_in_the_news():
    d1 = nd.build(STORIES, NOW)
    d1["date"] = "2026-12-13"
    d2 = nd.build(STORIES, NOW)
    wk = nd.week([d2, d1])
    india = next(r for r in wk["top"] if "India" in r["headline"])
    assert india["days"] == ["2026-12-13", "2026-12-14"]
    assert wk["top"][0] is india


def test_feed_parser_keeps_only_links_and_teasers():
    rss = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>
    <item><title>Wheat &amp; corn rally</title><link>https://ex.com/a</link><pubDate>Mon, 14 Dec 2026 10:00:00 GMT</pubDate>
    <description>&lt;p&gt;Prices rose &lt;b&gt;sharply&lt;/b&gt; on Monday.&lt;/p&gt;</description></item>
    <item><title></title><link>https://ex.com/b</link></item></channel></rss>"""
    out = feeds.parse(rss, {"id": "x", "name": "X", "weight": 1.2}, now=NOW)
    assert len(out) == 1
    assert out[0]["title"] == "Wheat & corn rally" and out[0]["teaser"] == "Prices rose sharply on Monday."
    assert out[0]["time"] == "2026-12-14T10:00:00Z"
