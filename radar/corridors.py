"""Grain corridors: which routes are working, which are not, and why.

Each corridor's status and factors are set from sourced reporting (config/corridors.yaml,
every fact with its source and date). Every morning the robot adds what it can measure itself:
  - ship counts at the corridor's ports or strait (IMF PortWatch)
  - headlines that mention the corridor, and how many of them report attacks
  - checks that flag a corridor when the live data no longer fits its status,
    or when nobody has re-checked it for three weeks.
A flag never changes a status by itself: it asks for a human re-check, and the page says so.
"""
import csv
import re
from datetime import date
from pathlib import Path

LEVELS = ["open", "limited", "disrupted", "stopped", "closed"]
LABEL = {"open": "Open", "limited": "Limited", "disrupted": "Disrupted", "stopped": "All but stopped", "closed": "Closed"}
STALE_DAYS = 7  # a route note older than a week is due for a re-check
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]
ATTACK = re.compile(r"\b(attack\w*|strikes?|struck|drones?|missiles?|shell(ing|ed)|blasts?|mines?|sank|sunk|"
                    r"fire|ablaze|damag\w*|explosions?|usvs?)\b", re.I)
HISTORY_FIELDS = ["date", "id", "status", "flags"]


def _d(x):
    try:
        return date.fromisoformat(str(x)[:10])
    except (TypeError, ValueError):
        return None


def _group(bs, key):
    return next((g for g in (bs or {}).get("groups") or [] if g.get("key") == key), None)


def _choke(bs, word):
    return next((c for c in (bs or {}).get("chokepoints") or [] if word in (c.get("name") or "").lower()), None)


def _pct(x):
    return f"{x * 100:+.0f}%" if x is not None else "n/a"


def live_signals(c, bs):
    """Numbers the robot measured itself for this corridor."""
    out, ratio = [], None
    live = c.get("live") or {}
    g = _group(bs, live.get("portwatch")) if live.get("portwatch") else None
    if g:
        if g.get("no_signal"):
            out.append({"label": "Satellite ship tracking", "value": "No tracked calls",
                        "note": "ships here sail with tracking off", "tone": "muted"})
        else:
            e, d = g.get("export_t") or {}, g.get("dry_bulk_calls") or {}
            if e:
                extra = f"; {live['portwatch_note']}" if live.get("portwatch_note") else ""
                out.append({"label": "Exports by ship tracking, last 7 days", "value": f"{e['last7'] * 7 / 1000:,.0f} kt",
                            "note": f"{_pct(e.get('vs_base'))} against the 90-day norm{extra}",
                            "tone": "bad" if (e.get("vs_base") or 0) <= -0.15 else "ok" if (e.get("vs_base") or 0) >= 0.15 else ""})
            if d and d.get("last_year"):
                ratio = d["last7"] / d["last_year"]
            if g.get("fading"):
                out.append({"label": "Tracked calls", "value": "A fraction of last year's",
                            "note": "a real collapse, and some ships sail untracked", "tone": "bad"})
    ch = _choke(bs, live["chokepoint"]) if live.get("chokepoint") else None
    if ch:
        for key, lab in (("dry_bulk", "Dry-bulk transits"), ("total", "All transits")):
            s = ch.get(key) or {}
            if s:
                out.append({"label": f"{lab}, last 7 days", "value": f"{s['last7'] * 7:,.0f}",
                            "note": f"{_pct(s.get('vs_last_year'))} on a year ago",
                            "tone": "bad" if (s.get("vs_last_year") or 0) <= -0.25 else ""})
        tot = ch.get("total") or {}
        if tot.get("last_year"):
            ratio = tot["last7"] / tot["last_year"]
        out.append({"label": "Data to", "value": (ch.get("total") or {}).get("latest") or "", "note": "IMF PortWatch", "tone": "muted"})
    return out, ratio


def headlines_for(c, news, as_of, days=14):
    pat = (c.get("live") or {}).get("news")
    if not pat:
        return [], 0
    rx = re.compile(pat, re.I)
    today = _d(as_of)
    hits = []
    for n in news or []:
        d = _d(n.get("date"))
        if not rx.search(n.get("title", "")) or (d and today and (today - d).days > days):
            continue
        hits.append(n)
    week = [n for n in hits if ATTACK.search(n["title"]) and (not _d(n.get("date")) or not today
                                                               or (today - _d(n["date"])).days <= 7)]
    return hits[:4], len(week)


def dated_month(note, verified):
    """The month a note's newest news comes from, if that is before the month it was checked in.

    "Since July" describes a state that still holds, so it does not count; "in late November" is news from
    November, and a note checked in December that still leads with it is out of date.
    """
    if not note or not verified:
        return None
    found = []
    for i, m in enumerate(MONTHS, 1):
        for hit in re.finditer(r"\b" + m + r"\b", note):
            before = note[max(0, hit.start() - 18):hit.start()].lower()
            if re.search(r"since (?:early |mid-|late |the end of |\d{1,2} )?$", before):
                continue
            found.append(i)
    if not found:
        return None
    # months after the check month belong to last year
    newest = max(found, key=lambda i: i if i <= verified.month else i - 12)
    newest_order = newest if newest <= verified.month else newest - 12
    return MONTHS[newest - 1] if newest_order < verified.month else None


def is_fresh(c, as_of):
    """True when a route's note can be shown as how things stand now."""
    v, today = _d(c.get("verified")), _d(as_of)
    if not v or not today or (today - v).days > STALE_DAYS:
        return False
    return dated_month(c.get("status_note"), v) is None


def checks(c, ratio, attacks, as_of):
    """Reasons to re-check a corridor's status. Never changes the status itself."""
    flags = []
    v = _d(c.get("verified"))
    today = _d(as_of)
    if v and today and (today - v).days > STALE_DAYS:
        flags.append(f"Re-check due: last verified {v.isoformat()}")
    old = dated_month(c.get("status_note"), v)
    if old:
        flags.append(f"Re-check due: the note's newest news is from {old}")
    st = c.get("status")
    if ratio is not None:
        if st in ("open", "limited") and ratio < 0.15:
            flags.append("Live traffic has collapsed to under 15% of last year's; status under review")
        if st in ("stopped", "closed") and ratio >= 0.6:
            flags.append("Live traffic is back above 60% of last year's; status under review")
    if attacks >= 3 and st in ("open", "limited"):
        flags.append(f"{attacks} attack reports in headlines this week")
    return flags


def build(cfg, bs, as_of):
    news = (bs or {}).get("news") or []
    out = []
    for c in cfg.get("corridors") or []:
        sig, ratio = live_signals(c, bs)
        heads, attacks = headlines_for(c, news, as_of)
        row = {k: c.get(k) for k in ("id", "name", "country", "group", "mode", "route", "status", "trend",
                                     "status_note", "capacity", "lines", "offmap")}
        row["verified"] = str(c.get("verified") or cfg.get("verified_default") or "")
        row["label"] = LABEL.get(c.get("status"), c.get("status"))
        row["level"] = LEVELS.index(c["status"]) if c.get("status") in LEVELS else None
        row["factors"] = [{**f, "date": str(f["date"]) if f.get("date") else None} for f in c.get("factors") or []]
        row["signals"] = sig
        row["traffic_ratio"] = round(ratio, 3) if ratio is not None else None
        row["headlines"] = heads
        row["attacks_7d"] = attacks
        row["flags"] = checks(c, ratio, attacks, as_of)
        row["fresh"] = is_fresh({**c, "verified": row["verified"]}, as_of)
        out.append(row)
    counts = {s: sum(1 for r in out if r["status"] == s) for s in LEVELS}
    drivers = [{**d, "facts": [{**f, "date": str(f["date"]) if f.get("date") else None} for f in d.get("facts") or []]}
               for d in cfg.get("drivers") or []]
    return {"as_of": as_of, "corridors": out, "counts": counts, "drivers": drivers}


def summary_sentence(corr):
    """One line for the daily read: the state of Ukraine's routes."""
    by = {c["id"]: c for c in (corr or {}).get("corridors") or []}
    parts = []
    for cid, short in (("ua_odesa_sea", "Odesa sea ports"), ("ua_danube", "Danube"),
                       ("ua_rail_hungary", "rail via Hungary"), ("ua_rail_poland", "rail via Poland"),
                       ("ua_belarus_baltic", "Belarus route to the Baltic")):
        c = by.get(cid)
        if c:
            parts.append(f"{short[0].upper() + short[1:]}: {c['status_note'][0].lower() + c['status_note'][1:]}.")
    if not parts:
        return None
    return "Ukraine's routes. " + " ".join(parts)


def record(path, corr):
    """Keep one row per corridor per day; return alerts for status changes and new flags."""
    path = Path(path)
    rows = list(csv.DictReader(path.open())) if path.exists() else []
    as_of = corr["as_of"]
    prev = {}
    for r in rows:
        if r["date"] < as_of:
            prev[r["id"]] = r  # the latest earlier row for each corridor
    keep = [r for r in rows if r["date"] != as_of]
    alerts = []
    for c in corr["corridors"]:
        flags = " | ".join(c["flags"])
        keep.append({"date": as_of, "id": c["id"], "status": c["status"], "flags": flags})
        p = prev.get(c["id"])
        if not p:
            continue  # no earlier day to compare with
        if p["status"] != c["status"]:
            alerts.append({"iso3": "", "country": c["name"], "kind": "corridor",
                           "text": f"status changed from {LABEL.get(p['status'], p['status']).lower()} to {c['label'].lower()}"})
        new_flags = [f for f in c["flags"] if not f.startswith("Re-check due") and f not in p.get("flags", "")]
        for f in new_flags:
            alerts.append({"iso3": "", "country": c["name"], "kind": "corridor", "text": f[0].lower() + f[1:]})
    keep = [r for r in keep if r["date"] >= sorted({r["date"] for r in keep})[-120:][0]] if keep else keep
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HISTORY_FIELDS)
        w.writeheader()
        w.writerows(sorted(keep, key=lambda r: (r["date"], r["id"])))
    return alerts
