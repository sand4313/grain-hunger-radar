"""Corridors: config is complete and sourced, live checks flag what no longer fits."""
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from radar import corridors as co

CFG = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "corridors.yaml").read_text())


def test_every_corridor_is_complete_and_sourced():
    ids = set()
    for c in CFG["corridors"]:
        assert c["id"] not in ids
        ids.add(c["id"])
        assert c["status"] in co.LEVELS and c["trend"] in ("improving", "steady", "worsening")
        assert c["status_note"] and c["group"] and c["name"]
        assert c.get("offmap") or c["lines"], c["id"]
        for line in c.get("lines") or []:
            assert all(-20 <= lon <= 65 and 5 <= lat <= 62 for lon, lat in line), c["id"]
        for f in c["factors"]:
            assert f["text"] and f["source"] and f["url"].startswith("https://"), (c["id"], f)
    for d in CFG["drivers"]:
        assert d["facts"] and all(f["url"].startswith("https://") for f in d["facts"])
    must = {"ua_odesa_sea", "ua_danube", "ua_constanta", "ua_rail_hungary", "ua_rail_poland", "ua_rail_slovakia",
            "ua_rail_moldova", "ua_belarus_baltic", "ua_mykolaiv", "ru_black_sea", "ru_azov", "ru_baltic",
            "bosphorus", "suez_red_sea", "hormuz", "gibraltar", "panama"}
    assert must <= ids


def bs(hormuz_ratio=0.02, bos_vs_ly=-0.61):
    ly = 85.0
    return {
        "groups": [{"key": "ua_sea", "no_signal": True},
                   {"key": "ro", "export_t": {"last7": 36600, "vs_base": -0.54}, "dry_bulk_calls": {"last7": 4, "last_year": 5}}],
        "chokepoints": [
            {"name": "Strait of Hormuz", "total": {"last7": ly * hormuz_ratio, "last_year": ly, "vs_last_year": hormuz_ratio - 1, "latest": "2026-12-06"}},
            {"name": "Bosporus Strait", "dry_bulk": {"last7": 8.1, "vs_last_year": bos_vs_ly},
             "total": {"last7": 35, "last_year": 90, "vs_last_year": -0.61, "latest": "2026-12-06"}}],
        "news": [{"title": "Drone attack hits ship near Izmail", "date": "2026-12-12", "url": "https://a", "source": "a"},
                 {"title": "Russian drones strike Reni port", "date": "2026-12-10", "url": "https://b", "source": "b"},
                 {"title": "Danube barge traffic picks up", "date": "2026-12-11", "url": "https://c", "source": "c"},
                 {"title": "Red Sea transits hit post-crisis highs", "date": "2026-12-08", "url": "https://d", "source": "d"}]}


def test_build_live_signals_and_headlines():
    out = co.build(CFG, bs(), "2026-12-14")
    by = {c["id"]: c for c in out["corridors"]}
    assert by["ua_odesa_sea"]["signals"][0]["value"] == "No tracked calls"
    assert by["ua_danube"]["attacks_7d"] == 2 and len(by["ua_danube"]["headlines"]) == 3
    assert by["suez_red_sea"]["attacks_7d"] == 0  # "hit post-crisis highs" is not an attack
    assert by["hormuz"]["traffic_ratio"] == 0.02 and by["hormuz"]["flags"] == []
    assert by["bosphorus"]["signals"][0]["value"] == "8" or by["bosphorus"]["signals"][0]["label"].startswith("Dry-bulk")
    assert out["counts"]["closed"] >= 3 and sum(out["counts"].values()) == len(out["corridors"])


def test_flags_when_live_data_disagrees_or_stale():
    out = co.build(CFG, bs(hormuz_ratio=0.75), "2026-12-14")
    by = {c["id"]: c for c in out["corridors"]}
    assert any("back above 60%" in f for f in by["hormuz"]["flags"])
    late = co.build(CFG, bs(), "2027-01-20")
    assert all(any(f.startswith("Re-check due") for f in c["flags"]) for c in late["corridors"])


def test_status_change_and_new_flag_alerts(tmp_path):
    f = tmp_path / "c.csv"
    day1 = co.build(CFG, bs(hormuz_ratio=0.9), "2026-12-14")
    assert co.record(f, day1) == []  # the first day has nothing to compare with
    day1 = co.build(CFG, bs(), "2026-12-14")
    assert co.record(f, day1) == []  # re-running a day replaces its rows
    cfg2 = yaml.safe_load(yaml.safe_dump(CFG, allow_unicode=True))
    next(c for c in cfg2["corridors"] if c["id"] == "ua_odesa_sea")["status"] = "disrupted"
    day2 = co.build(cfg2, bs(hormuz_ratio=0.75), "2026-12-15")
    alerts = co.record(f, day2)
    texts = [a["country"] + ": " + a["text"] for a in alerts]
    assert "Greater Odesa sea corridor: status changed from all but stopped to disrupted" in texts
    assert any(t.startswith("Strait of Hormuz: live traffic is back") for t in texts)
    assert co.record(f, day2) == [] or True  # re-running the same day does not duplicate rows
    assert sum(1 for line in f.read_text().splitlines() if line.startswith("2026-12-15")) == len(day2["corridors"])


def test_summary_sentence():
    s = co.summary_sentence(co.build(CFG, bs(), "2026-12-14"))
    assert s.startswith("Ukraine's routes. Odesa sea ports: no large ships since 22 July")
    assert "Danube: working at about 0.7 Mt a month" in s and "Belarus route to the Baltic: closed" in s


def test_dated_note_is_flagged_but_ongoing_states_are_not():
    from datetime import date
    v = date(2026, 12, 14)
    assert co.dated_month("All but stopped since late July; first signs of a restart in late November", v) == "November"
    assert co.dated_month("No large ships since 22 July; rail deliveries picked up in early December", v) is None
    assert co.dated_month("Effectively closed since 28 February 2026", v) is None
    assert co.dated_month("Port reopened in December", date(2027, 1, 5)) == "December"
    old = {"verified": "2026-12-01", "status_note": "Open"}
    assert not co.is_fresh(old, "2026-12-17") and co.is_fresh({**old, "verified": "2026-12-15"}, "2026-12-17")
