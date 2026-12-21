"""Black Sea shipping monitor, from IMF PortWatch (satellite AIS data, free, no key).

Port figures come from PortWatch's per-country daily files on HDX (data.humdata.org),
which are static downloads with no rate limit. Strait transits come from the PortWatch
ArcGIS service, which caps requests per minute for all its users together and is often
busy; the caller keeps the last good copy for those days.

What it watches, every day:
  - Ukrainian sea ports (Odesa, Chornomorsk, Pivdennyi) and Danube ports (Izmail, Reni...)
  - Russian Black Sea and Azov ports, Romanian ports (Constanta, Danube), other Black Sea ports
  - transits through the Bosphorus (and any other Black Sea chokepoint PortWatch lists)

For each group it compares the last 7 days with the 90 days before and with the same
week last year. Dry-bulk ships are the ones that carry grain.

PortWatch usually lags real time by about a week; the latest date is always shown.
Citation required by the source: "Sources: UN Global Platform; IMF PortWatch (portwatch.imf.org)".
"""
import csv
import time
from datetime import date, datetime, timedelta, timezone

BASE = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services"
PORTS_DB = f"{BASE}/PortWatch_ports_database/FeatureServer/0/query"
TRADE = f"{BASE}/Daily_Trade_Data/FeatureServer/0/query"
CHOKE = f"{BASE}/Daily_Chokepoints_Data/FeatureServer/0/query"

# Black Sea, Sea of Azov and the lower Danube
BOX = {"lat": (40.5, 48.0), "lon": (27.0, 42.5)}
COUNTRIES = ("UKR", "RUS", "ROU", "BGR", "GEO")
CHOKEPOINT_WORDS = ("bosporus", "bosphorus", "kerch", "dardanelles", "suez", "mandeb", "hormuz", "gibraltar", "panama")

HDX = "https://data.humdata.org/api/3/action"
HDX_CHOKEPOINTS = "daily-chokepoint-transit-calls-and-shipment-volume-estimates"

GROUPS = [  # order = order on the dashboard
    ("ua_sea", "Greater Odesa ports (Ukraine)"),
    ("ua_danube", "Danube ports (Ukraine)"),
    ("ua_south", "Mykolaiv & Kherson ports (Ukraine)"),
    ("ua_occupied", "Ports in occupied Ukraine (Crimea & Azov)"),
    ("ru", "Black Sea & Azov ports (Russia)"),
    ("ro", "Constanța & Danube ports (Romania)"),
    ("other", "Bulgarian & Georgian ports"),
]

PORT_FIELDS = ("portcalls_dry_bulk", "portcalls_tanker", "portcalls",
               "export_dry_bulk", "export_tanker", "export", "import")
CHOKE_FIELDS = ("n_dry_bulk", "n_tanker", "n_total", "capacity_dry_bulk", "capacity_tanker")

DROP_ALERT = -0.30      # Ukrainian ports: dry-bulk calls 30%+ below their 90-day norm
BOSPHORUS_ALERT = -0.20  # Bosphorus dry-bulk transits 20%+ below norm


def _get(d, *names):
    """Case-insensitive field getter (ArcGIS field names vary in case)."""
    low = {k.lower(): v for k, v in d.items() if isinstance(k, str)}  # csv puts overflow cells under None
    for n in names:
        if n.lower() in low and low[n.lower()] is not None:
            return low[n.lower()]
    return None


class Throttled(RuntimeError):
    pass


def _call(sess, url, params, tries=7):
    """GET with patience: the PortWatch service caps requests per minute and answers 429 inside the JSON."""
    for i in range(tries):
        r = sess.get(url, params=params, timeout=120)
        j = r.json() if r.status_code in (200, 429) else None
        err = (j or {}).get("error") if isinstance(j, dict) else None
        if r.status_code == 429 or (err and err.get("code") == 429):
            time.sleep(60.5 - time.time() % 60)  # the cap is per minute: try again just after it resets
            continue
        r.raise_for_status()
        if err:
            raise RuntimeError(f"PortWatch: {err}")
        return j
    raise Throttled("PortWatch kept answering 'too many requests'")


def fields_of(sess, url):
    """{field name: esri type} for a layer (url ends in /query)."""
    j = _call(sess, url.rsplit("/", 1)[0], {"f": "json"})
    return {f["name"]: f.get("type", "") for f in j.get("fields", [])}


def query(sess, url, where, out_fields="*", page=2000, cap=60000):
    out, off = [], 0
    while True:
        j = _call(sess, url, {"where": where, "outFields": out_fields, "returnGeometry": "false",
                              "resultOffset": off, "resultRecordCount": page, "f": "json"})
        feats = [f.get("attributes", {}) for f in j.get("features", [])]
        out += feats
        if not feats or (not j.get("exceededTransferLimit") and len(feats) < page) or len(out) >= cap:
            return out
        off += len(feats)
        time.sleep(1)


def date_where(fields, start, end):
    """WHERE clause for start <= day <= end, whatever type the layer's date field has."""
    name = next((n for n in fields if n.lower() == "date"), None)
    if name and "Date" in fields[name]:
        return f"{name} >= DATE '{start}' AND {name} <= DATE '{end}'"
    if name and "String" in fields[name]:
        return f"{name} >= '{start}' AND {name} <= '{end}T23:59:59'"
    y = next((n for n in fields if n.lower() == "year"), "year")
    return f"{y} >= {start[:4]} AND {y} <= {end[:4]}"  # coarse; extra days are ignored later


def day_of(rec):
    """A record's date as YYYY-MM-DD (epoch ms, ISO text, or year/month/day fields); None if unreadable."""
    try:
        y, m, d = _get(rec, "year"), _get(rec, "month"), _get(rec, "day")
        if y and m and d:
            return f"{int(float(y)):04d}-{int(float(m)):02d}-{int(float(d)):02d}"
        v = _get(rec, "date")
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / 1000, tz=timezone.utc).date().isoformat()
        v = str(v or "")[:10].replace("/", "-")
        date.fromisoformat(v)
        return v
    except (TypeError, ValueError):
        return None


def occupied(lat, lon):
    """Crimea, and the occupied Azov coast (Mariupol, Berdiansk, Henichesk...)."""
    crimea = 44.3 <= lat <= 46.25 and 32.4 <= lon <= 36.7
    azov = 46.2 <= lat <= 47.3 and 34.8 <= lon <= 38.25
    return crimea or azov


def group_of(port):
    iso, lat, lon = port["iso3"], port["lat"], port["lon"]
    if iso in ("UKR", "RUS") and occupied(lat, lon):
        return "ua_occupied"  # shown as Ukraine (occupied), whatever country the source files it under
    if iso == "UKR":
        if lon < 29.9:
            return "ua_danube"
        return "ua_sea" if lon <= 31.2 else "ua_south"
    return {"RUS": "ru", "ROU": "ro"}.get(iso, "other")


def _float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def black_sea_ports(rows):
    """Pick Black Sea / Azov / lower Danube ports out of the PortWatch ports database."""
    out = []
    for p in rows:
        iso = (_get(p, "ISO3", "iso3") or "").upper()
        lat, lon = _float(_get(p, "lat", "latitude")), _float(_get(p, "lon", "longitude"))
        if iso not in COUNTRIES or lat is None or lon is None:
            continue
        if not (BOX["lat"][0] <= lat <= BOX["lat"][1] and BOX["lon"][0] <= lon <= BOX["lon"][1]):
            continue
        port = {"portid": _get(p, "portid"), "name": _get(p, "portname", "fullname"), "iso3": iso,
                "lat": round(lat, 3), "lon": round(lon, 3)}
        port["group"] = group_of(port)
        out.append(port)
    return out


def daily(records, fields):
    """{date: {field: total}} summed over all records of that day."""
    out = {}
    for rec in records:
        d = day_of(rec)
        if not d:
            continue
        row = out.setdefault(d, {f: 0.0 for f in fields})
        for f in fields:
            row[f] += float(_get(rec, f) or 0)
    return out


def summarize(series, field, end=None):
    """Last 7 days vs the 90 days before and vs the same 7 days a year earlier.
    `series` = {date: {field: value}}; missing days count as zero (no ship that day)."""
    if not series:
        return None
    end = date.fromisoformat(end or max(series))

    def mean(a, b):  # days a..b inclusive, offsets back from end
        vals = [(series.get((end - timedelta(days=i)).isoformat()) or {}).get(field, 0.0) for i in range(a, b + 1)]
        return sum(vals) / len(vals)

    last7, base = mean(0, 6), mean(7, 96)
    ly_days = [(end - timedelta(days=364 + i)).isoformat() for i in range(7)]
    last_year = mean(364, 370) if any(d in series for d in ly_days) else None
    spark = []
    for i in range(119, -1, -1):  # 7-day rolling average over the last 120 days
        vals = [(series.get((end - timedelta(days=i + k)).isoformat()) or {}).get(field, 0.0) for k in range(7)]
        spark.append(round(sum(vals) / 7, 2))
    return {
        "latest": end.isoformat(),
        "last7": round(last7, 2),
        "base90": round(base, 2),
        "vs_base": round(last7 / base - 1, 3) if base else None,
        "last_year": round(last_year, 2) if last_year is not None else None,
        "vs_last_year": round(last7 / last_year - 1, 3) if last_year else None,
        "spark": spark,
    }


def build(ports, trade_records, choke_records, choke_names):
    """Pure function: turn raw PortWatch rows into the dashboard's Black Sea block."""
    by_port = {}
    for rec in trade_records:
        by_port.setdefault(_get(rec, "portid"), []).append(rec)
    latest = max((day_of(r) for r in trade_records if day_of(r)), default=None)

    groups, port_rows = [], []
    for key, label in GROUPS:
        members = [p for p in ports if p["group"] == key]
        recs = [r for p in members for r in by_port.get(p["portid"], [])]
        if not recs:
            continue
        s = daily(recs, PORT_FIELDS)
        calls = summarize(s, "portcalls", latest)
        dry = summarize(s, "portcalls_dry_bulk", latest)
        groups.append({
            "key": key, "label": label, "ports": [p["name"] for p in members if by_port.get(p["portid"])],
            "dry_bulk_calls": dry,
            "calls": calls,
            # nothing tracked for months, or other ships tracked but never a grain-type one (the Danube):
            # grain ships here sail with AIS off, so this is missing data, not zero traffic
            "no_signal": (not calls["base90"] and not calls["last_year"])
                         or (bool(calls["base90"]) and not dry["base90"] and not dry["last_year"]),
            "fading": bool(calls["last_year"]) and calls["base90"] < 0.25 * calls["last_year"],
            "export_t": summarize(s, "export", latest),
            "export_dry_bulk_t": summarize(s, "export_dry_bulk", latest),
        })
        for p in members:
            pr = by_port.get(p["portid"])
            if not pr:
                continue
            ps = daily(pr, PORT_FIELDS)
            db, ex = summarize(ps, "portcalls_dry_bulk", latest), summarize(ps, "export", latest)
            port_rows.append({"name": p["name"], "iso3": "UKR" if key == "ua_occupied" else p["iso3"], "group": key,
                              "dry_bulk_calls_7d": db["last7"], "dry_bulk_vs_base": db["vs_base"],
                              "export_t_7d": ex["last7"], "export_vs_base": ex["vs_base"]})

    chokes = []
    for name in choke_names:
        recs = [r for r in choke_records if (_get(r, "portname") or "") == name]
        if not recs:
            continue
        s = daily(recs, CHOKE_FIELDS)
        tot = summarize(s, "n_total")
        chokes.append({"name": name,
                       "fading": bool(tot and tot["last_year"]) and tot["base90"] < 0.25 * tot["last_year"],
                       "dry_bulk": summarize(s, "n_dry_bulk"),
                       "tanker": summarize(s, "n_tanker"),
                       "total": summarize(s, "n_total"),
                       "dry_bulk_t": summarize(s, "capacity_dry_bulk")})

    return {"latest": latest, "groups": groups, "ports": port_rows, "chokepoints": chokes,
            "alerts": alerts(groups, chokes),
            "source": "UN Global Platform; IMF PortWatch (portwatch.imf.org)"}


def alerts(groups, chokes):
    out = []
    for g in groups:
        s = g.get("dry_bulk_calls") or {}
        if g["key"] in ("ua_sea", "ua_danube") and s.get("vs_base") is not None and s["vs_base"] <= DROP_ALERT and s["base90"] >= 1:
            out.append({"iso3": "UKR", "country": g["label"], "kind": "blacksea",
                        "text": f"grain-ship calls {s['vs_base'] * 100:+.0f}% against the 90-day norm (week to {s['latest']})"})
    for c in chokes:
        s = c.get("dry_bulk") or {}
        if "bospor" not in c["name"].lower():
            continue  # other straits are tracked on the corridors page
        if s.get("vs_base") is not None and s["vs_base"] <= BOSPHORUS_ALERT and s["base90"] >= 1:
            out.append({"iso3": "TUR", "country": c["name"], "kind": "blacksea",
                        "text": f"dry-bulk transits {s['vs_base'] * 100:+.0f}% against the 90-day norm (week to {s['latest']})"})
    return out


# --- HDX downloads ---------------------------------------------------------------
def hdx_csv(sess, name=None, iso3=None):
    """Download URL of a PortWatch CSV on HDX, by dataset name or by country."""
    if name:
        res = sess.get(f"{HDX}/package_show", params={"id": name}, timeout=60).json()["result"]
        pkgs = [res]
    else:
        q = {"fq": f"organization:portwatch AND groups:{iso3.lower()}", "rows": 50}
        pkgs = [p for p in sess.get(f"{HDX}/package_search", params=q, timeout=60).json()["result"]["results"]
                if "daily-port-activity" in p["name"]]
    for p in pkgs:
        for r in p.get("resources", []):
            if (r.get("format") or "").upper() == "CSV" or (r.get("url") or "").lower().endswith(".csv"):
                return r.get("download_url") or r["url"]
    raise RuntimeError(f"HDX: no PortWatch CSV for {name or iso3}")


def read_csv(sess, url, keep=lambda row: True):
    r = sess.get(url, timeout=300, stream=True)
    r.raise_for_status()
    r.encoding = r.encoding or "utf-8"
    rows = csv.DictReader(line for line in r.iter_lines(decode_unicode=True) if line is not None)
    return [row for row in rows if keep(row)]


def windows_for(today):
    """The days the maths needs: the last ~170 days, and the same weeks a year earlier."""
    return [((today - timedelta(days=170)).isoformat(), today.isoformat()),
            ((today - timedelta(days=390)).isoformat(), (today - timedelta(days=355)).isoformat())]


def fetch_chokepoints(sess, today):
    """Strait transits: HDX file first (no rate limit), the ArcGIS service if that fails."""
    wins = windows_for(today)

    def keep(row):
        name = (_get(row, "portname") or "").lower()
        if not any(w in name for w in CHOKEPOINT_WORDS):
            return False
        d = day_of(row)
        return bool(d) and any(a <= d <= b for a, b in wins)

    try:
        choke = read_csv(sess, hdx_csv(sess, name=HDX_CHOKEPOINTS), keep)
    except Exception:
        choke = []
    if not choke:
        cf = fields_of(sess, CHOKE)
        want = ("date", "year", "month", "day", "portid", "portname") + CHOKE_FIELDS
        c_out = ",".join(n for n in cf if n.lower() in want) or "*"
        like = " OR ".join(f"portname LIKE '%{w[:6].capitalize()}%'" for w in CHOKEPOINT_WORDS)
        for a, b in wins:
            choke += query(sess, CHOKE, f"({like}) AND {date_where(cf, a, b)}", c_out)
    return choke, sorted({_get(r, "portname") for r in choke if _get(r, "portname")})


def fetch(sess, today=None, cached=None, log=print):
    today = date.fromisoformat(today) if today else date.today()
    ports = black_sea_ports(read_csv(sess, hdx_csv(sess, name="ports")))
    if not ports:
        raise RuntimeError("PortWatch: no Black Sea ports found in the ports database")
    ids = {p["portid"] for p in ports}
    wins = windows_for(today)

    def keep(row):
        if _get(row, "portid") not in ids:
            return False
        d = day_of(row)
        return bool(d) and any(a <= d <= b for a, b in wins)

    trade, fields = [], set()
    for iso in COUNTRIES:
        try:
            rows = read_csv(sess, hdx_csv(sess, iso3=iso), keep)
        except Exception as e:  # one missing country should not sink the rest
            log(f"PortWatch {iso}: {e!r}"[:300])
            continue
        trade += rows
        fields |= set(rows[0]) if rows else set()

    try:
        choke, names = fetch_chokepoints(sess, today)
        choke_note = None
    except Exception as e:
        log(f"PortWatch straits: {e!r}"[:300])
        choke, names, choke_note = [], [], "busy"

    out = build(ports, trade, choke, names)
    if not out["chokepoints"] and (cached or {}).get("chokepoints"):
        out["chokepoints"] = cached["chokepoints"]
        out["chokepoints_from"] = cached.get("chokepoints_from") or cached.get("fetched")
        out["alerts"] = alerts(out["groups"], out["chokepoints"])
    out["n_ports"] = len(ports)
    out["fields_seen"] = sorted(fields)
    out["choke_note"] = choke_note
    return out
