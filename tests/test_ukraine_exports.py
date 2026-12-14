"""Ukraine's official export figures: parsing real article formats, history, pace and the daily read."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from radar import blacksea
from radar.sources import minagro as mg

T = date(2026, 12, 14)
texts = {
"agrotimes": "Експорт зерна майже досягнув 8,5 млн тонн. Станом на 4 грудня у 2026/2027 МР Україна експортувала 8 млн 434 тис. тонн зернових та зернобобових культур, що на 4 млн 402 тис. тонн або на 34,2% менше, ніж торік. Про це повідомляється на сайті Міністерства аграрної політики та продовольства України. Станом на 4 грудня експорт української пшениці становить 4 млн 651 тис. тонн, що на 2 млн 798 тис. тонн або майже на 37,5% менше, ніж торік. З початку нового маркетингового року українські агровиробники експортували 1,7 тис. тонн жита, також станом на 4 грудня за кордон відвантажили 575 тис. тонн ячменю – на 620 тис. тонн або на 51,8% менше, ніж торік. Експорт української кукурудзи становить 2 млн 970 тис. тонн.",
"myua_dec2": "Станом на 2 грудня Україна з початку 2026/27 МР експортувала 8,317 млн тонн зернових і зернобобових культур, з яких у грудні було відвантажено 70 тис. Про це повідомила пресслужба Мінагрополітики з посиланням на оперативні дані Державної митної служби України. При цьому уточнюється, що станом на 5 грудня минулого року загальний показник відвантажень становив 12,836 млн тонн, у т.ч. в грудні – 452 тис. У розрізі культур із початку поточного сезону було експортовано: пшениці – 4,604 млн тонн (у 2025/26 МР – 7,09 млн тонн); ячменю – 574 тис.",
"renews": "Обсяг експорту зерна з України скоротився на 4,4 млн тонн у порівнянні з минулим роком. Станом на 4 грудня експорт зернових і зернобобових становив 187 тис. тонн, тоді як 5 грудня минулого року цей показник складав 452 тис. З початку маркетингового року 2026/27, який триває з липня до червня, Україна експортувала 8,46 млн тонн зерна, зернобобових культур і борошна станом на 4 грудня. Це на 34,29% менше, ніж за той самий період попереднього року.",
"epravda2025": "Станом на 11 грудня на експорт було відвантажено 1,137 млн тонн зернових і зернобобових культур. Між тим, станом на 13 грудня минулого року показник відвантажень становив 984 тис. тонн. Загалом з початку 2025/26 маркетингового року Україна експортувала 13,521 млн тонн зернових і зернобобових культур, повідомляє інформагентство. Станом на 13 грудня минулого року загальний показник відвантажень становив 19,359 млн тонн. З початку поточного сезону було експортовано 7,569 млн тонн (у 2024/25 МР – 9,175 млн тонн) пшениці, 1,22 млн тонн ячменю (1,898 млн тонн минулого сезону), 4,524 млн тонн (7,969 млн тонн) кукурудзи, а також 0,2 тис. тонн жита",
"apostrophe": "З липня по грудень 2026 року Україна експортувала 8,46 млн тонн зернових, зернобобових та борошна, що на 34,29% менше, ніж за аналогічний період минулого року. Станом на 4 грудня загальний показник експорту становить 8,46 млн тонн проти 12,87 млн тонн за аналогічний період торік. пшениця — 4,65 млн тонн; кукурудза — 2,97 млн тонн; ячмінь — 575 тис. тонн; борошно — 19,6 тис. тонн",
"oil_noise": "Станом на 4 грудня Україна експортувала 1,2 млн тонн соняшникової олії.",
}


def test_parse_real_formats():
    assert mg.parse(texts["agrotimes"], T) == {"date": "2026-12-04", "total_kt": 8434.0, "yoy": -0.342,
                                               "wheat_kt": 4651.0, "corn_kt": 2970.0, "barley_kt": 575.0}
    assert mg.parse(texts["myua_dec2"], T) == {"date": "2026-12-02", "total_kt": 8317.0, "wheat_kt": 4604.0,
                                               "barley_kt": 574.0, "mtd_kt": 70.0, "ly_mtd_kt": 452.0}
    r = mg.parse(texts["renews"], T)
    assert (r["total_kt"], r["yoy"], r["mtd_kt"], r["ly_mtd_kt"]) == (8460.0, -0.3429, 187.0, 452.0)
    r = mg.parse(texts["epravda2025"], date(2025, 12, 14))
    assert (r["date"], r["total_kt"], r["wheat_kt"], r["corn_kt"], r["barley_kt"]) == ("2025-12-11", 13521.0, 7569.0, 4524.0, 1220.0)
    assert round(r["yoy"], 2) == -0.30
    r = mg.parse(texts["apostrophe"], T)
    assert (r["total_kt"], r["wheat_kt"], r["corn_kt"]) == (8460.0, 4650.0, 2970.0)
    assert mg.parse(texts["oil_noise"], T) is None
    eom = ("Станом на кінець листопада Україна з початку 2026/27 МР експортувала 8,075 млн тонн зернових і зернобобових культур, "
           "з яких 1,313 млн тонн було відвантажено в поточному місяці. При цьому уточнюється, що станом на 28 листопада минулого "
           "року загальний показник відвантажень становив 12,138 млн тонн, у т. ч. в листопаді – 2,758 млн тонн.")
    r = mg.parse(eom, T)
    assert (r["date"], r["total_kt"], r["mtd_kt"], r["ly_mtd_kt"]) == ("2026-11-30", 8075.0, 1313.0, 2758.0)
    assert round(r["yoy"], 3) == -0.335


def test_html_and_feed_parsing():
    page = '<html><script>x=1</script><p>Станом на 4&nbsp;грудня у 2026/2027 МР Україна експортувала 8 млн 434 тис. тонн зернових</p></html>'
    assert mg.parse(mg.html_text(page), T)["total_kt"] == 8434.0
    rss = "<rss><item><title><![CDATA[Експорт зерна майже досягнув 8,5 млн тонн]]></title><link>https://a.ua/x</link></item>" \
          "<item><title>Ціни на соняшник</title><link>https://a.ua/y</link></item></rss>"
    got = [u for t, u in mg.candidates(rss, "https://a.ua/feed") if mg.relevant(t)]
    assert got == ["https://a.ua/x"]


def test_history_only_moves_forward(tmp_path):
    f = tmp_path / "ua.csv"
    h = mg.add_records(f, [{"date": "2026-12-02", "total_kt": 8317.0}], "2026-12-14")
    h = mg.add_records(f, [{"date": "2026-12-04", "total_kt": 8434.0, "yoy": -0.342},
                           {"date": "2026-12-03", "total_kt": 4400.0}], "2026-12-14")  # misread: total went down
    assert [r["date"] for r in h] == ["2026-12-02", "2026-12-04"]


def test_pace_and_status():
    hist = [{"date": "2026-11-27", "total_kt": 7900.0, "yoy": -0.33},
            {"date": "2026-12-04", "total_kt": 8100.0, "yoy": -0.36}]
    p = blacksea.ukraine_pace(hist)
    # this year 200 kt in 7 days; last year 8100/0.64 - 7900/0.67 = 865 kt
    assert p["ratio_basis"] == "week" and p["pace_kt_week"] == 200 and p["ratio"] == 0.23
    assert blacksea.level_of(p["ratio"]) == 3 and blacksea.level_of(0.8) == 1 and blacksea.level_of(1.0) == 0
    m = blacksea.ukraine_pace([{"date": "2026-12-04", "total_kt": 8434.0, "yoy": -0.342, "mtd_kt": 187.0, "ly_mtd_kt": 452.0}])
    assert m["ratio_basis"] == "month" and m["ratio"] == 0.41
    n = blacksea.ukraine_pace([{"date": "2026-11-30", "total_kt": 8075.0, "yoy": -0.3347, "mtd_kt": 1313.0, "ly_mtd_kt": 2758.0},
                               {"date": "2026-12-04", "total_kt": 8434.0, "yoy": -0.342, "mtd_kt": 187.0, "ly_mtd_kt": 452.0}])
    assert n["ratio_basis"] == "last month" and n["ratio"] == 0.48 and n["last_month"]["month"] == "November"


def test_read_and_status_alert(tmp_path):
    hist = [{"date": "2026-12-04", "total_kt": 8434.0, "yoy": -0.342, "mtd_kt": 187.0, "ly_mtd_kt": 452.0}]
    bs = {"groups": [{"key": "ua_sea", "no_signal": True},
                     {"key": "ro", "export_t": {"last7": 36600, "vs_base": -0.54, "latest": "2026-12-04"}}],
          "chokepoints": [{"name": "Bosporus Strait", "dry_bulk": {"last7": 8.1, "vs_last_year": -0.61, "latest": "2026-12-04"}}]}
    exp = [{"code": "RS", "name": "Russia", "wheat_kt": 38000, "wheat_vs_avg": 0.97},
           {"code": "E4", "name": "European Union", "wheat_kt": 33000, "wheat_vs_avg": 1.08}]
    rows = [{"iso3": "EGY", "name": "Egypt", "tender": "High", "psd": {"wheat": {"imports": 13000}}},
            {"iso3": "FRA", "name": "France", "tender": "High", "psd": {"wheat": {"imports": 900}}}]
    r = blacksea.assess(bs, hist, exp, rows, {"Wheat, US HRW": [{"month": "2026-10", "value": 220}, {"month": "2026-11", "value": 231}]}, "2026-12-14")
    text = " ".join(r["paragraphs"])
    assert r["status"] == "Severely disrupted" and r["level"] == 3
    assert "187 kt" in text and "-34%" in text and "Romania is not making up for Ukraine" in text
    assert "-61% on a year ago" in text and "Selling more than usual: European Union" in text
    assert [b["name"] for b in r["buyers"]] == ["Egypt"]  # France is not a natural Black Sea buyer
    assert "+5% on the month" in text
    f = tmp_path / "h.csv"
    blacksea.record(f, dict(r, as_of="2026-12-13", status="Disrupted", level=2), bs)
    _, alert = blacksea.record(f, r, bs)
    assert alert["text"] == "status changed from disrupted to severely disrupted"
