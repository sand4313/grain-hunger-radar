"""Grain & Hunger Radar pipeline.

  python run.py              # live run: pull every source, score, build site + brief
  python run.py --offline    # use tests/fixtures (no network) to test the whole chain

Keys come from environment variables (GitHub Actions secrets). Any source whose
key is missing or that fails is skipped and reported; the rest still run.
"""
import argparse
import json
import os
import sys
import traceback
from datetime import date
from pathlib import Path

import pycountry
import yaml

from radar import backtest, blacksea, brief, changes, corridors, dashboard, offers, score, store, universe
from radar.http import session
from radar.sources import enso, fao, fx, hapi, minagro, news, portwatch, reliefweb, usda, wbincome, worldbank

ROOT = Path(__file__).resolve().parent
FIX = ROOT / "tests" / "fixtures"


def load_config():
    return yaml.safe_load((ROOT / "config" / "countries.yaml").read_text())


def fixture(name):
    return json.loads((FIX / f"{name}.json").read_text())


class Log:
    def __init__(self):
        self.status = {}

    def run(self, key, fn):
        try:
            res = fn()
            self.status.setdefault(key, "ok")
            return res
        except Exception as e:  # keep the pipeline alive; report the failure
            self.status[key] = f"failed: {type(e).__name__}: {e}"[:200]
            traceback.print_exc(file=sys.stderr)
            return None

    def skip(self, key, why):
        self.status[key] = f"skipped: {why}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()

    cfg = load_config()
    log = Log()
    sess = session()
    as_of = os.environ.get("RADAR_DATE") or store.today()
    year = int(as_of[:4])

    out = ROOT
    if args.offline:
        # keep test output away from the real data, and seed 30+ days of FX history
        out = ROOT / "sample_output"
        store.use_dir(out)
        store.FX_HIST.parent.mkdir(parents=True, exist_ok=True)
        store.FX_HIST.write_text((FIX / "fx_history.csv").read_text())
        as_of = "2026-11-02"
        year = 2026
        (store.DATA / "snapshots").mkdir(parents=True, exist_ok=True)
        (store.DATA / "snapshots" / "2026-10-26.json").write_text((FIX / "prev_snapshot.json").read_text())

    # --- who to watch: core list + every big importer + every IPC country ----
    hapi_id = os.environ.get("HAPI_APP_IDENTIFIER")
    rw_app = os.environ.get("RELIEFWEB_APPNAME")
    fix_c = fixture("countries") if args.offline else {}
    if args.offline:
        countries, unmatched = cfg["countries"], []
        psd_all, ipc_all, psd_hist, psd_names = {}, {}, {}, {}
    else:
        bulk = log.run("usda_bulk", lambda: usda.fetch_bulk(sess, cfg["commodities"])) or ({}, {}, {})
        psd_all, psd_names, psd_hist = bulk
        if hapi_id:
            ipc_all = log.run("hapi", lambda: hapi.fetch_all(sess, hapi_id)) or {}
        else:
            ipc_all = {}
            log.skip("hapi", "HAPI_APP_IDENTIFIER not set")
        countries, unmatched = universe.build(cfg, psd_all, psd_names, ipc_all)
        income = log.run("wb_income", lambda: wbincome.fetch(sess)) or {}
        for c in countries:
            c["income"] = income.get(c["iso3"]) or {"TWN": "HIC"}.get(c["iso3"])  # not in WB list
        if not rw_app:
            log.skip("reliefweb", "RELIEFWEB_APPNAME not set")

    # --- global feeds -----------------------------------------------------
    if args.offline:
        g_fx = fixture("fx")
        g_enso, g_wb, g_fao = fixture("enso"), fixture("worldbank"), fixture("fao")
        for k in ("fx", "enso", "worldbank", "fao"):
            log.status[k] = "ok (fixture)"
    else:
        g_fx = log.run("fx", lambda: fx.fetch(sess, [c for c in countries if c.get("fx")]))
        g_enso = log.run("enso", lambda: enso.fetch(sess))
        g_wb = log.run("worldbank", lambda: worldbank.fetch(sess, cfg["global_prices"]))
        g_fao = log.run("fao", lambda: fao.fetch(sess))

    # --- Black Sea: ports, Bosphorus transits, news ---------------------------
    # PortWatch publishes weekly and is often throttled, GDELT often refuses shared
    # addresses: keep the last good copy and show it, with its own date, when a fetch fails.
    if args.offline:
        black_sea = fixture("black_sea")
        log.status["portwatch"] = log.status["news"] = "ok (fixture)"
    else:
        bs_cache = store.DATA / "blacksea.json"
        cached = json.loads(bs_cache.read_text()) if bs_cache.exists() else {}
        black_sea = log.run("portwatch", lambda: portwatch.fetch(sess, as_of, cached))
        if black_sea:
            print("PortWatch fields:", black_sea.pop("fields_seen", None))
            black_sea["fetched"] = as_of
        else:
            black_sea = {k: v for k, v in cached.items() if k != "news"}
            if black_sea.get("fetched"):
                log.status["portwatch"] += f" (showing the copy fetched {black_sea['fetched']})"
        heads = log.run("news", lambda: news.fetch(sess))
        if heads:
            black_sea["news"], black_sea["news_fetched"] = heads, as_of
        else:
            black_sea["news"], black_sea["news_fetched"] = cached.get("news", []), cached.get("news_fetched")
        bs_cache.write_text(json.dumps(black_sea, separators=(",", ":")))
        print(f"Black Sea: {black_sea.get('n_ports')} ports, latest day {black_sea.get('latest')}, "
              f"groups {[g['key'] for g in black_sea.get('groups', [])]}, "
              f"chokepoints {[c['name'] for c in black_sea.get('chokepoints', [])]}, "
              f"{len(black_sea['news'])} headlines")

    # --- Ukraine's official grain exports (ministry / customs) ---------------------
    if args.offline:
        ua_hist = minagro.read_history(FIX / "ukraine_exports.csv")
        log.status["minagro"] = "ok (fixture)"
    else:
        ua_recs = log.run("minagro", lambda: minagro.fetch(sess, as_of, log=print))
        ua_hist = minagro.add_records(store.DATA / "ukraine_exports.csv", ua_recs, as_of)
        if not ua_recs:
            log.status["minagro"] = (log.status.get("minagro") or "") + f" (showing figures to {ua_hist[-1]['date'] if ua_hist else 'none'})"
        print("Ukraine exports:", ua_hist[-1] if ua_hist else None)
    exp = fixture("exporters") if args.offline else blacksea.exporters(psd_all, psd_names)

    if g_fx:
        store.append_fx(as_of, g_fx["rates"])
        if not args.offline:  # fill any missing days of the last 5 weeks so 7/30-day moves work
            have = {r["date"] for r in store.read_fx(store.FX_ALT)} - {as_of}  # refresh today
            days = log.run("fx_history", lambda: fx.backfill(sess, list(g_fx["rates"]), have, as_of))
            if days:
                store.add_fx_days(days)

    # --- score every country ----------------------------------------------
    rows = []
    for c in countries:
        iso = c["iso3"]
        row = dict(c)
        if not row.get("num"):
            pc = pycountry.countries.get(alpha_3=iso)
            row["num"] = pc.numeric if pc else None
        if args.offline:
            row.update(fix_c.get(iso, {}))
        else:
            row["ipc"] = (ipc_all.get(iso) or {}).get("ipc")
            row["psd"] = psd_all.get(c.get("fas")) if c.get("fas") else None
        ipc = row.get("ipc")
        if ipc and (ipc.get("period_start") or "")[:10] < f"{year - 2}{as_of[4:]}":
            row["ipc_stale"] = ipc  # keep it visible in the data, but do not score on it
            row["ipc"] = None
        row["fx_rate"] = (g_fx or {}).get("rates", {}).get(c.get("fx"))
        row["fx_change_30d"] = store.fx_change(c["fx"], as_of) if c.get("fx") else None
        row["fx_change_7d"] = store.fx_change(c["fx"], as_of, days=7) if c.get("fx") else None
        row["risk"], row["risk_parts"] = score.risk(row)
        row["confidence"] = row["risk_parts"].get("confidence")
        row["risk_band"] = score.band(row["risk"])
        row["grain"] = score.grain_totals(row.get("psd"))
        row["tender"] = score.tender_signal(row)
        row["tender_detail"] = score.tender_detail(row)
        rows.append(row)

    rows.sort(key=lambda r: (r["risk"] is None, -(r["risk"] or 0)))

    # ReliefWeb reports for every country at Elevated risk or worse, or with a High tender
    # signal (one call each, capped at 60 to stay polite)
    if rw_app and not args.offline:
        pick = [r for r in rows if (r["risk"] or 0) >= 45 or r["tender"].startswith("High")
                or r.get("role") == "exporter"][:60]
        for r in pick:
            r["reports"] = log.run("reliefweb", lambda iso=r["iso3"]: reliefweb.fetch(sess, iso, rw_app))

    # --- what changed, who to sell to, tender log ----------------------------
    snaps = changes.load_snapshots(store.DATA / "snapshots")
    alerts, movers, base_date = changes.apply(rows, snaps, as_of)
    bs_cfg = yaml.safe_load((ROOT / "config" / "blacksea.yaml").read_text()) or {}
    note = {"text": bs_cfg["note"], "date": bs_cfg.get("note_date")} if bs_cfg.get("note") else None
    corr = corridors.build(yaml.safe_load((ROOT / "config" / "corridors.yaml").read_text()), black_sea, as_of)
    corr_alerts = corridors.record(store.DATA / "corridors_history.csv", corr)
    read = blacksea.assess(black_sea, ua_hist, exp, rows, (g_wb or {}).get("series", {}), as_of, note, corr)
    bs_hist, status_alert = blacksea.record(store.DATA / "blacksea_history.csv", read, black_sea)
    black_sea.update(read=read, exporters=exp, ukraine_history=ua_hist[-40:], status_history=bs_hist[-120:])
    alerts = ([status_alert] if status_alert else []) + corr_alerts + (black_sea.get("alerts") or []) + alerts  # Black Sea first
    hist = changes.history(snaps, rows, as_of)
    opps = offers.rank(rows)
    tenders = store.read_tenders(ROOT / "config" / "tenders.csv")
    bt = None
    if psd_hist:
        bt = log.run("backtest", lambda: backtest.run(psd_hist, psd_names))
        (store.DATA / "backtest.json").write_text(json.dumps(bt, indent=2))
        hist_file = store.DATA / "history" / "psd.json"  # compact copy, for audits and offline tuning
        recent = {cc: {k: {y: v for y, v in ys.items() if y >= 2000} for k, ys in crops.items()}
                  for cc, crops in psd_hist.items()}
        hist_file.write_text(json.dumps({"names": psd_names, "years": recent}, separators=(",", ":")))
    elif (store.DATA / "backtest.json").exists():
        bt = json.loads((store.DATA / "backtest.json").read_text())
    elif args.offline and (FIX / "backtest.json").exists():
        bt = fixture("backtest")

    snap = {
        "as_of": as_of,
        "mode": "offline-sample" if args.offline else "live",
        "sources": log.status,
        "enso": g_enso,
        "global_prices": (g_wb or {}).get("series", {}),
        "fao_index": (g_fao or {}).get("series", []),
        "countries": rows,
        "unmatched_names": unmatched,
        "alerts": alerts,
        "movers": movers,
        "compared_with": base_date,
        "opportunities": opps,
        "tenders": tenders,
        "black_sea": black_sea,
        "corridors": corr,
        "backtest": bt,
        "sanity": backtest.sanity(rows),
    }
    store.write_snapshot(snap)
    dashboard.build(snap, out, history=hist)
    brief.build(snap, out)
    if not args.offline:
        try:  # the dashboard build clears the site folder; put the latest news page back with today's Radar box
            from radar import newsout
            newsout.rebuild_from_disk()
        except Exception as e:
            print(f"news page not rebuilt: {e}")

    print(json.dumps(log.status, indent=2))
    print(f"Wrote {out.name}/data/latest.json, {out.name}/site/index.html, {out.name}/briefs/{as_of}.md")


if __name__ == "__main__":
    main()
