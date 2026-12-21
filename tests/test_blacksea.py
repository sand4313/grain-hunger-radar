"""Black Sea monitor: PortWatch parsing, 7-day vs 90-day maths, alerts. No network needed."""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from radar import score
from radar.sources import portwatch as pw

END = date(2026, 12, 7)

PORTS_DB = [
    {"portid": "port1", "portname": "Odesa", "ISO3": "UKR", "lat": 46.49, "lon": 30.74},
    {"portid": "port2", "portname": "Izmail", "ISO3": "UKR", "lat": 45.34, "lon": 28.84},
    {"portid": "port3", "portname": "Novorossiysk", "ISO3": "RUS", "lat": 44.72, "lon": 37.79},
    {"portid": "port4", "portname": "Constanta", "ISO3": "ROU", "lat": 44.17, "lon": 28.66},
    {"portid": "port5", "portname": "St Petersburg", "ISO3": "RUS", "lat": 59.93, "lon": 30.2},  # Baltic: out
    {"portid": "port6", "portname": "Mersin", "ISO3": "TUR", "lat": 36.8, "lon": 34.6},  # not watched
]


def trade(days=500, odesa_drop=False):
    recs = []
    for i in range(days):
        d = END - timedelta(days=i)
        for pid, calls, exp in (("port1", 4, 60000), ("port2", 2, 15000), ("port3", 6, 120000), ("port4", 5, 50000)):
            c = calls
            if pid == "port1" and odesa_drop and i < 7:
                c = 1
            recs.append({"date": int(1000 * (d - date(1970, 1, 1)).total_seconds() // 1),
                         "portid": pid, "portcalls_dry_bulk": c, "portcalls_tanker": 1, "portcalls": c + 1,
                         "export_dry_bulk": exp * c / calls, "export_tanker": 1000, "export": exp * c / calls + 1000,
                         "import": 5000})
    return recs


def choke(days=500):
    return [{"year": (END - timedelta(days=i)).year, "month": (END - timedelta(days=i)).month,
             "day": (END - timedelta(days=i)).day, "portname": "Bosporus Strait",
             "n_dry_bulk": 40 if i >= 7 else 28, "n_tanker": 25, "n_total": 120,
             "capacity_dry_bulk": 1.5e6, "capacity_tanker": 1e6} for i in range(days)]


def test_port_filter_and_groups():
    ports = pw.black_sea_ports(PORTS_DB)
    assert [p["name"] for p in ports] == ["Odesa", "Izmail", "Novorossiysk", "Constanta"]
    assert {p["name"]: p["group"] for p in ports} == {
        "Odesa": "ua_sea", "Izmail": "ua_danube", "Novorossiysk": "ru", "Constanta": "ro"}


def test_day_of_formats():
    assert pw.day_of({"date": 1765065600000}) == "2025-12-07"
    assert pw.day_of({"Date": "2026-12-07T00:00:00"}) == "2026-12-07"
    assert pw.day_of({"year": 2026, "month": 1, "day": 3}) == "2026-01-03"


def test_summarize_counts_missing_days_as_zero():
    s = {"2026-12-07": {"x": 7.0}}  # one ship in the last 7 days... all others zero
    r = pw.summarize(s, "x")
    assert r["last7"] == 1.0 and r["base90"] == 0 and r["vs_base"] is None and len(r["spark"]) == 120


def test_build_steady_no_alert():
    out = pw.build(pw.black_sea_ports(PORTS_DB), trade(), choke()[:0], [])
    g = {x["key"]: x for x in out["groups"]}
    assert set(g) == {"ua_sea", "ua_danube", "ru", "ro"}
    assert g["ua_sea"]["dry_bulk_calls"]["vs_base"] == 0 and g["ua_sea"]["dry_bulk_calls"]["vs_last_year"] == 0
    assert g["ua_sea"]["export_t"]["last7"] == 61000
    assert out["latest"] == "2026-12-07" and out["alerts"] == []


def test_build_drop_raises_alerts():
    out = pw.build(pw.black_sea_ports(PORTS_DB), trade(odesa_drop=True), choke(), ["Bosporus Strait"])
    g = {x["key"]: x for x in out["groups"]}
    assert g["ua_sea"]["dry_bulk_calls"]["vs_base"] == -0.75
    bos = out["chokepoints"][0]
    assert bos["name"] == "Bosporus Strait" and bos["dry_bulk"]["vs_base"] == -0.3
    who = [a["country"] for a in out["alerts"]]
    assert who == ["Greater Odesa ports (Ukraine)", "Bosporus Strait"]
    assert out["alerts"][0]["text"].startswith("grain-ship calls -75%")
    port = next(p for p in out["ports"] if p["name"] == "Odesa")
    assert port["dry_bulk_vs_base"] == -0.75


def test_exporter_scored_on_hunger_and_currency_only():
    psd = {"wheat": {"production": 23000, "consumption": 9600, "ending_stocks": 400, "imports": 50, "exports": 15500,
                     "stocks_to_use": 0.04, "import_dependence": 0.005}}
    c = {"role": "exporter", "fx_change_30d": 0.02, "psd": psd}
    s, parts = score.risk(c)
    assert set(parts) - {"coverage", "confidence"} == {"fx"} and parts["coverage"] == "1/4"
    assert score.tender_signal(c) == "Exporter"


def test_occupied_ports_are_ukraine_not_russia():
    rows = [{"portid": "a", "portname": "Sevastopol", "ISO3": "RUS", "lat": "44.62", "lon": "33.53"},
            {"portid": "b", "portname": "Mariupol", "ISO3": "UKR", "lat": "47.1", "lon": "37.55"},
            {"portid": "c", "portname": "Mykolaiv", "ISO3": "UKR", "lat": "46.95", "lon": "31.99"},
            {"portid": "d", "portname": "Chornomorsk", "ISO3": "UKR", "lat": "46.30", "lon": "30.66"},
            {"portid": "e", "portname": "Reni", "ISO3": "UKR", "lat": "45.45", "lon": "28.28"},
            {"portid": "f", "portname": "Tuapse", "ISO3": "RUS", "lat": "44.09", "lon": "39.07"},
            {"portid": "g", "portname": "Kherson", "ISO3": "UKR", "lat": "46.63", "lon": "32.60"}]
    g = {p["name"]: p["group"] for p in pw.black_sea_ports(rows)}
    assert g == {"Sevastopol": "ua_occupied", "Mariupol": "ua_occupied", "Mykolaiv": "ua_south",
                 "Chornomorsk": "ua_sea", "Reni": "ua_danube", "Tuapse": "ru", "Kherson": "ua_south"}
    out = pw.build(pw.black_sea_ports(rows), [{"portid": "a", "date": "2026-12-01", "portcalls_dry_bulk": "2"}], [], [])
    assert out["ports"][0]["iso3"] == "UKR" and out["groups"][0]["key"] == "ua_occupied"


class FakeResp:
    def __init__(self, data=None, text=None, status=200):
        self._d, self.text, self.status_code, self.encoding = data, text, status, "utf-8"

    def json(self):
        return self._d

    def raise_for_status(self):
        pass

    def iter_lines(self, decode_unicode=True):
        return iter(self.text.splitlines())


class FakeSess:
    """HDX answers from memory; the ArcGIS strait service is 'busy'."""
    def __init__(self):
        self.headers = {}
        ports = "portid,portname,ISO3,lat,lon\n#x,#y,#z,#a,#b\nport1,Odesa,UKR,46.49,30.74\nport3,Novorossiysk,RUS,44.72,37.79\n"
        days = "\n".join(f"{(END - timedelta(days=i)).isoformat()},port1,Odesa,{4 if i >= 7 else 1},90000"
                         for i in range(400))
        self.files = {"ports.csv": ports, "choke.csv": "date,portname,n_dry_bulk\n2026-12-07,Dover Strait,50\n",
                      "ukr.csv": "date,portid,portname,portcalls_dry_bulk,export\n#date,#id,#n,#c,#e\n" + days
                      + "\n2026-12-07,port9,Elsewhere,1,90000,overflow-cell"}

    def get(self, url, params=None, timeout=None, stream=False):
        params = params or {}
        if url.endswith("package_show"):
            f = "ports.csv" if params["id"] == "ports" else "choke.csv"
            return FakeResp({"result": {"resources": [{"format": "CSV", "url": f"https://x/{f}"}]}})
        if url.endswith("package_search"):
            iso = params["fq"].split("groups:")[1]
            res = [{"name": f"{iso}-daily-port-activity-data-and-shipment-estimates",
                    "resources": [{"format": "CSV", "url": f"https://x/{iso}.csv"}]}] if iso == "ukr" else []
            return FakeResp({"result": {"results": res}})
        if url.startswith("https://x/"):
            return FakeResp(text=self.files[url.split("/")[-1]])
        raise RuntimeError("busy")  # ArcGIS


def test_fetch_from_hdx_with_cached_straits():
    cached = {"fetched": "2026-12-01", "chokepoints": [{"name": "Bosporus Strait",
              "dry_bulk": {"last7": 30, "base90": 40, "vs_base": -0.25, "latest": "2026-11-24"}}]}
    logs = []
    out = pw.fetch(FakeSess(), "2026-12-14", cached, log=logs.append)
    g = out["groups"][0]
    assert g["key"] == "ua_sea" and g["dry_bulk_calls"]["vs_base"] == -0.75 and out["latest"] == "2026-12-07"
    assert out["chokepoints_from"] == "2026-12-01" and out["choke_note"] == "busy"
    assert [a["country"] for a in out["alerts"]] == ["Greater Odesa ports (Ukraine)", "Bosporus Strait"]
    assert any("straits" in m for m in logs)


def test_straits_from_hdx_file():
    s = FakeSess()
    s.files["choke.csv"] = "date,portname,n_dry_bulk,n_tanker,n_total\n" + "\n".join(
        f"{(END - timedelta(days=i)).isoformat()},{n},40,20,100" for i in range(400) for n in ("Bosporus Strait", "Suez Canal", "Dover Strait"))
    out = pw.fetch(s, "2026-12-14", None, log=lambda m: None)
    assert [c["name"] for c in out["chokepoints"]] == ["Bosporus Strait", "Suez Canal"] and out["choke_note"] is None
    assert out["chokepoints"][0]["dry_bulk"]["last7"] == 40


def test_headline_filter():
    from radar.sources import news
    keep = ["Traffic at Sea of Azov Ports Has Collapsed Due to Ukrainian Strikes",
            "Ambrey Warns of Hazard from Drifting USVs and More Ukrainian Attacks",
            "Bulgaria Proceeds with Salvage Plan After Tanker Owners Failed to Respond",
            "Drone hits grain ship near Odesa"]
    drop = ["Kyiv car bomb kills a senior Ukrainian commander",
            "UN Security Council prepares 11th vote to choose Guterres successor",
            "Moment cargo ship crew are pulled to safety by rope",
            "Peoria-based nonprofit delivers 124th emergency vehicle to Ukraine",
            "Ukraine support package agreed"]
    assert all(news.relevant(t) for t in keep) and not any(news.relevant(t) for t in drop)


def test_headlines_deduplicated_across_outlets():
    from radar.sources import news

    class R:
        status_code = 200
        def json(self):
            t = "Weak Australian dollar and Black Sea issues buoy grain prices"
            return {"articles": [{"title": f"{t} | The Land", "url": "https://a/1", "domain": "a", "seendate": "20261201T000000Z"},
                                 {"title": f"{t} | North Queensland Register", "url": "https://b/1", "domain": "b", "seendate": "20261201T000000Z"}]}
    news.requests.get, real = (lambda *a, **k: R()), news.requests.get
    try:
        out = news.fetch(type("S", (), {"headers": {}})(), queries=["q"])
    finally:
        news.requests.get = real
    assert len(out) == 1 and out[0]["title"].endswith("grain prices")


def test_no_signal_group_flagged():
    out = pw.build(pw.black_sea_ports(PORTS_DB), trade(), [], [])
    assert all(not g["no_signal"] for g in out["groups"])
    rows = [{"portid": "port1", "date": (END - timedelta(days=i)).isoformat(), "portcalls": 0} for i in range(400)]
    rows += [{"portid": "port3", "date": (END - timedelta(days=i)).isoformat(), "portcalls": 5 if i > 300 else 0} for i in range(400)]
    g = {x["key"]: x for x in pw.build(pw.black_sea_ports(PORTS_DB), rows, [], [])["groups"]}
    assert g["ua_sea"]["no_signal"] and not g["ru"]["no_signal"] and g["ru"]["fading"]


def test_port_with_other_ships_but_no_grain_ships_is_missing_data():
    # the Danube case: tugs and tankers are tracked, grain ships never are, so zero grain calls means no signal
    rows = [{"portid": "port1", "date": (END - timedelta(days=i)).isoformat(), "portcalls": 1, "portcalls_dry_bulk": 0}
            for i in range(400)]
    g = {x["key"]: x for x in pw.build(pw.black_sea_ports(PORTS_DB), rows, [], [])["groups"]}
    assert g["ua_sea"]["no_signal"]
