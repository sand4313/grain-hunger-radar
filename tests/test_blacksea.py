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
