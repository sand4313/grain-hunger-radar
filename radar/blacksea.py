"""Daily Black Sea read: one status, a few key numbers and a short written analysis.

Everything here is computed from the data the radar already holds:
  - Ukraine's official grain exports (ministry / customs, about twice a week)
  - alternative Black Sea origins: Romanian, Bulgarian and Georgian ports (PortWatch)
  - grain ships through the Bosphorus (PortWatch)
  - competing exporters' season forecasts (USDA PSD)
  - natural Black Sea buyers that look likely to buy soon (the radar's tender signal)
  - world prices (World Bank)
No sentence is written unless the number behind it exists.
"""
import csv
from datetime import date, datetime
from pathlib import Path

from . import corridors, offers

EXPORTERS = [  # (USDA code, name, route to the Middle East and North Africa)
    ("RS", "Russia", "Black Sea and Baltic"),
    ("E4", "European Union", "Black Sea and Europe"),
    ("KZ", "Kazakhstan", "Overland and Caspian"),
    ("US", "United States", "Long haul"),
    ("CA", "Canada", "Long haul"),
    ("AR", "Argentina", "Long haul"),
    ("AS", "Australia", "Long haul"),
    ("BR", "Brazil", "Long haul"),
]
LEVELS = ["Normal", "Below normal", "Disrupted", "Severely disrupted"]
HISTORY_FIELDS = ["date", "status", "level", "ua_total_kt", "ua_yoy", "ua_pace_ratio", "ua_data_date",
                  "bosphorus_dry_7d", "bosphorus_vs_ly", "ro_export_kt_7d", "ro_vs_base"]


def exporters(psd_all, names=None):
    """Season export forecasts for the main competitors of Ukrainian grain."""
    out = []
    for code, name, route in EXPORTERS + [("UP", "Ukraine", "Black Sea")]:
        crops = psd_all.get(code) or {}
        w, c = crops.get("wheat") or {}, crops.get("corn") or {}
        if not (w.get("exports") or c.get("exports")):
            continue
        out.append({"code": code, "name": name, "route": route, "market_year": w.get("market_year") or c.get("market_year"),
                    "wheat_kt": w.get("exports"), "wheat_vs_avg": w.get("exports_vs_avg"),
                    "corn_kt": c.get("exports"), "corn_vs_avg": c.get("exports_vs_avg"),
                    "wheat_stocks_kt": w.get("ending_stocks"), "harvest_vs_avg": w.get("production_vs_avg")})
    return out


# --- Ukraine's pace -----------------------------------------------------------------------
def ukraine_pace(hist):
    """Latest official figures and how the recent pace compares with last season."""
    if not hist:
        return None
    last = hist[-1]
    out = {"date": last["date"], "total_kt": last["total_kt"], "yoy": last.get("yoy"),
           "wheat_kt": last.get("wheat_kt"), "corn_kt": last.get("corn_kt"), "barley_kt": last.get("barley_kt"),
           "mtd_kt": last.get("mtd_kt"), "ly_mtd_kt": last.get("ly_mtd_kt"), "source": last.get("source")}
    if last.get("yoy") is not None:
        out["ly_total_kt"] = round(last["total_kt"] / (1 + last["yoy"]))
    d_last = date.fromisoformat(last["date"])
    prev = [h for h in hist if 5 <= (d_last - date.fromisoformat(h["date"])).days <= 14 and h.get("yoy") is not None]
    if prev and last.get("yoy") is not None:
        p = prev[-1]
        days = (d_last - date.fromisoformat(p["date"])).days
        shipped = last["total_kt"] - p["total_kt"]
        ly_shipped = last["total_kt"] / (1 + last["yoy"]) - p["total_kt"] / (1 + p["yoy"])
        out.update(pace_kt_week=round(shipped / days * 7), pace_days=days, pace_from=p["date"])
        if ly_shipped > 0:
            out["ratio"], out["ratio_basis"] = round(shipped / ly_shipped, 2), "week"
    # the last full month, from a month-end release ("станом на кінець листопада")
    import calendar
    ends = [h for h in hist if h.get("mtd_kt") and h.get("ly_mtd_kt") and h["date"] < last["date"]
            and date.fromisoformat(h["date"]).day == calendar.monthrange(*map(int, h["date"][:7].split("-")))[1]]
    if ends:
        e = ends[-1]
        out["last_month"] = {"month": date.fromisoformat(e["date"]).strftime("%B"), "kt": e["mtd_kt"], "ly_kt": e["ly_mtd_kt"],
                             "ratio": round(e["mtd_kt"] / e["ly_mtd_kt"], 2)}
    if "ratio" not in out and out.get("last_month") and d_last.day < 10:  # a few days of a month is too noisy
        out["ratio"], out["ratio_basis"] = out["last_month"]["ratio"], "last month"
    if "ratio" not in out and last.get("mtd_kt") and last.get("ly_mtd_kt") and d_last.day >= 4:
        out["ratio"], out["ratio_basis"] = round(last["mtd_kt"] / last["ly_mtd_kt"], 2), "month"
    if "ratio" not in out and last.get("yoy") is not None:
        out["ratio"], out["ratio_basis"] = round(1 + last["yoy"], 2), "season"
    return out


def level_of(ratio):
    if ratio is None:
        return None
    # last season was itself weak, so half its pace is already a severe shortfall
    return 3 if ratio < 0.6 else 2 if ratio < 0.8 else 1 if ratio < 0.92 else 0


# --- helpers ------------------------------------------------------------------------------
def _pct(x):
    return f"{x * 100:+.0f}%" if x is not None else "n/a"


def _mt(kt):
    return f"{kt / 1000:.2f} Mt" if kt >= 1000 else f"{kt:,.0f} kt"


def _names(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _group(bs, key):
    return next((g for g in bs.get("groups") or [] if g["key"] == key), None)


def _choke(bs, word):
    return next((c for c in bs.get("chokepoints") or [] if word in c["name"].lower()), None)


def buyers_to_watch(rows, n=6):
    out = []
    for r in rows:
        if r["iso3"] not in offers.BLACK_SEA_MARKETS or not str(r.get("tender", "")).startswith(("High", "Medium")):
            continue
        psd = r.get("psd") or {}
        vol = sum((psd.get(k) or {}).get("imports", 0) or 0 for k in ("wheat", "corn"))
        if vol < 500:
            continue
        out.append({"iso3": r["iso3"], "name": r["name"], "tender": r["tender"], "imports_kt": round(vol),
                    "buyer": r.get("buyer", ""), "fx_change_30d": r.get("fx_change_30d"), "risk": r.get("risk")})
    out.sort(key=lambda x: (not x["tender"].startswith("High"), -x["imports_kt"]))
    return out[:n]


# --- the read -----------------------------------------------------------------------------
def _corr(corr, cid):
    return next((c for c in (corr or {}).get("corridors") or [] if c["id"] == cid), None)


def _low(s):
    return s[0].lower() + s[1:] if s else s


def _first_days(iso):
    """'The first four days of December', so a figure never reads as newer than it is."""
    try:
        d = datetime.strptime(iso[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return "The first days of the month"
    words = ["", "first day", "first two days", "first three days", "first four days", "first five days", "first six days",
             "first seven days", "first eight days", "first nine days", "first ten days"]
    n = d.day
    return f"The {words[n] if n < len(words) else f'first {n} days'} of {d.strftime('%B')}"


def assess(bs, ua_hist, exp, rows, prices, as_of, note=None, corr=None):
    ua = ukraine_pace(ua_hist)
    lvl = level_of((ua or {}).get("ratio"))
    para, keys = [], []

    # 1. Ukraine
    if ua:
        status = LEVELS[lvl] if lvl is not None else "Unknown"
        s = ""
        if ua.get("ratio_basis") == "week":
            s = (f"In the {ua['pace_days']} days to {ua['date']} Ukraine shipped {ua['pace_kt_week']:,} kt of grain a week, "
                 f"{ua['ratio'] * 100:.0f}% of last season's pace at the same time.")
        elif ua.get("ratio_basis") == "last month":
            lm = ua["last_month"]
            s = (f"In {lm['month']} Ukraine shipped {_mt(lm['kt'])} of grain, against {_mt(lm['ly_kt'])} a year earlier "
                 f"({lm['ratio'] * 100:.0f}%).")
            if ua.get("mtd_kt") is not None and ua.get("ly_mtd_kt"):
                span = _first_days(ua["date"])
                s += f" {span} look no better: {ua['mtd_kt']:,.0f} kt against {ua['ly_mtd_kt']:,.0f} kt." \
                    if ua["mtd_kt"] / ua["ly_mtd_kt"] <= lm["ratio"] + 0.1 else \
                    f" {span} are a little better: {ua['mtd_kt']:,.0f} kt against {ua['ly_mtd_kt']:,.0f} kt."
        elif ua.get("ratio_basis") == "month":
            s = (f"{_first_days(ua['date'])}, Ukraine shipped {ua['mtd_kt']:,.0f} kt of grain, against {ua['ly_mtd_kt']:,.0f} kt "
                 f"by the same point last year ({ua['ratio'] * 100:.0f}%).")
        if ua.get("yoy") is not None:
            s += f" Since July: {_mt(ua['total_kt'])} of grain and pulses, {_pct(ua['yoy'])} on last season (customs data to {ua['date']})."
        else:
            s += f" Since July: {_mt(ua['total_kt'])} of grain and pulses (customs data to {ua['date']})."
        para.append(s.strip())
        keys.append({"label": "Ukraine's grain exports since July", "value": _mt(ua["total_kt"]),
                     "sub": f"{_pct(ua.get('yoy'))} on last season, to {ua['date']}", "bad": (ua.get("yoy") or 0) < -0.15})
        if ua.get("ratio") is not None and ua.get("ratio_basis") != "season":
            keys.append({"label": "Current shipping pace", "value": f"{ua['ratio'] * 100:.0f}%",
                         "sub": "of last season's pace", "bad": ua["ratio"] < 0.8})
        routes = corridors.summary_sentence(corr)
        if routes:
            para.append(routes)
        else:
            sea = _group(bs, "ua_sea")
            if sea and sea.get("no_signal"):
                para.append("Satellite tracking cannot confirm sailings from the Odesa ports, because ships there keep their "
                            "tracking switched off; the customs figures above are the reliable measure.")
    else:
        status = "Unknown"
        para.append("Ukraine's official export figures have not loaded yet.")

    # 2. alternative Black Sea origins
    ro, other = _group(bs, "ro"), _group(bs, "other")
    alt = []
    if ro and ro.get("export_t") and not ro.get("no_signal"):
        e = ro["export_t"]
        alt.append(f"Romanian ports (Constanța and the Danube) shipped {e['last7'] * 7 / 1000:,.0f} kt in the week to "
                   f"{e['latest']}, {_pct(e['vs_base'])} against their 90-day norm")
        keys.append({"label": "Romanian ports, exports in the week", "value": f"{e['last7'] * 7 / 1000:,.0f} kt",
                     "sub": f"{_pct(e['vs_base'])} against the 90-day norm", "bad": (e["vs_base"] or 0) < -0.15})
    if other and other.get("export_t") and not other.get("no_signal"):
        e = other["export_t"]
        alt.append(f"Bulgarian and Georgian ports {e['last7'] * 7 / 1000:,.0f} kt ({_pct(e['vs_base'])})")
    if alt:
        s = _names(alt) + "."
        rv = ((ro or {}).get("export_t") or {}).get("vs_base")
        if rv is not None and rv <= -0.15 and lvl is not None and lvl >= 2:
            s += (" Romania is not making up for Ukraine: part of Constanța's grain is Ukrainian cargo brought down "
                  "the Danube, so it falls when Ukraine's exports fall.")
        elif rv is not None and rv >= 0.15:
            s += " Romanian ports are busier than normal, a sign that buyers are switching to Romanian origin."
        para.append(s)

    # 3. the Bosphorus
    bos = _choke(bs, "bospor")
    if bos and bos.get("dry_bulk"):
        d = bos["dry_bulk"]
        s = f"Grain-type (dry-bulk) ships through the Bosphorus: {d['last7'] * 7:,.0f} in the week to {d['latest']}"
        if d.get("vs_last_year") is not None:
            s += f", {_pct(d['vs_last_year'])} on a year ago"
        s += "."
        if (d.get("vs_last_year") or 0) <= -0.3:
            s += " The whole Black Sea is shipping much less grain, not only Ukraine."
        para.append(s)
        keys.append({"label": "Dry-bulk ships through the Bosphorus", "value": f"{d['last7'] * 7:,.0f} a week",
                     "sub": f"{_pct(d.get('vs_last_year'))} on a year ago", "bad": (d.get("vs_last_year") or 0) < -0.15})

    # 4. who fills the gap
    rivals = [e for e in exp if e["code"] != "UP" and e.get("wheat_kt")]
    if rivals:
        top = sorted(rivals, key=lambda e: -(e["wheat_kt"] or 0))[:4]
        s = "Biggest wheat sellers this season (USDA): " + _names(
            [f"{e['name']} {e['wheat_kt'] / 1000:.1f} Mt ({_pct((e['wheat_vs_avg'] or 1) - 1)} on their 5-year average)" for e in top]) + "."
        up = [e["name"] for e in rivals if (e.get("wheat_vs_avg") or 0) >= 1.05]
        if up:
            s += f" Selling more than usual: {_names(up)}."
        ru, rub = _corr(corr, "ru_black_sea"), _corr(corr, "ru_baltic")
        if ru and ru["status"] in ("stopped", "closed", "disrupted"):
            s += f" Russia is no easy substitute. Its Black Sea ports: {_low(ru['status_note'])}"
            s += f"; its Baltic route: {_low(rub['status_note'])}." if rub else "."
        para.append(s)

    # 5. buyers to watch
    buyers = buyers_to_watch(rows)
    if buyers:
        ru = _corr(corr, "ru_black_sea")
        alt = "EU, Romanian and long-haul origins" if ru and ru["status"] in ("stopped", "closed") else "Russian, EU or Romanian origin, or longer-haul grain"
        para.append("Buyers to watch: " + _names([b["name"] for b in buyers]) + ". They normally buy Black Sea grain and "
                    "the radar expects them to import more than usual; with Black Sea supply short they are likely to turn "
                    f"to {alt}, at a higher delivered cost.")
    lanes = [(_corr(corr, k), n) for k, n in (("hormuz", "Hormuz"), ("suez_red_sea", "Suez and the Red Sea"), ("panama", "Panama"))]
    lanes = [f"{n}: {_low(c['status_note'])}." for c, n in lanes if c]
    if lanes:
        para.append("Sea lanes. " + " ".join(lanes))

    # 6. prices
    w = (prices or {}).get("Wheat, US HRW") or []
    if len(w) >= 2:
        a, b = w[-2]["value"], w[-1]["value"]
        para.append(f"World wheat (US HRW) averaged ${b:,.0f}/t in {w[-1]['month']}, {_pct(b / a - 1)} on the month.")

    head = {3: "Ukrainian grain exports are severely disrupted",
            2: "Ukrainian grain exports are disrupted",
            1: "Ukrainian grain exports are running below normal",
            0: "Ukrainian grain exports are running normally"}.get(lvl, "Black Sea grain trade")
    return {"as_of": as_of, "status": status, "level": lvl, "headline": head, "paragraphs": para,
            "key_numbers": keys[:4], "ukraine": ua, "buyers": buyers, "note": note or None}


# --- history and alerts ---------------------------------------------------------------------
def record(path, read, bs):
    """Append today's read to the history file (one row a day). Returns (history, alert or None)."""
    path = Path(path)
    rows = list(csv.DictReader(path.open())) if path.exists() else []
    ua = read.get("ukraine") or {}
    bos = (_choke(bs, "bospor") or {}).get("dry_bulk") or {}
    ro = ((_group(bs, "ro") or {}).get("export_t")) or {}
    today = {"date": read["as_of"], "status": read["status"], "level": read["level"],
             "ua_total_kt": ua.get("total_kt"), "ua_yoy": ua.get("yoy"), "ua_pace_ratio": ua.get("ratio"),
             "ua_data_date": ua.get("date"),
             "bosphorus_dry_7d": round(bos["last7"] * 7) if bos else None, "bosphorus_vs_ly": bos.get("vs_last_year"),
             "ro_export_kt_7d": round(ro["last7"] * 7 / 1000) if ro else None, "ro_vs_base": ro.get("vs_base")}
    prev = [r for r in rows if r["date"] < today["date"]]
    rows = prev + [today]
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HISTORY_FIELDS)
        w.writeheader()
        w.writerows(rows)
    alert = None
    if prev and prev[-1]["status"] != today["status"] and today["status"] != "Unknown":
        alert = {"iso3": "UKR", "country": "Ukraine's grain exports", "kind": "blacksea",
                 "text": f"status changed from {prev[-1]['status'].lower()} to {today['status'].lower()}"}
    return rows, alert
