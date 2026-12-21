"""Builds the static site: the reader pages (radar/site.py), the trader dashboard, one page per country, data.json."""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TPL = ROOT / "templates"


def _embed(obj):
    return json.dumps(obj, default=str).replace("</", "<\\/")  # safe inside <script>


def build(snap, out=ROOT, history=None):
    history = history or {}
    site = Path(out) / "site"
    if site.exists():
        shutil.rmtree(site)
    (site / "c").mkdir(parents=True)
    shutil.copytree(TPL / "vendor", site / "vendor")
    shutil.copy(TPL / "style.css", site / "style.css")

    from radar import site as reader
    view = snap
    try:  # the trader page's Black Sea headlines come from the news desk, which runs every 3 hours
        ed, _ = reader.load_news()
        bsn = [s for s in reader.ordered_stories(ed, reader._desk_names()) if reader.is_black_sea(s)][:8]
        if bsn and snap.get("black_sea"):
            view = {**snap, "black_sea": {**snap["black_sea"], "news": [
                {"title": s["head"], "url": s["url"], "source": s["src"], "date": s["time"][:10]} for s in bsn]}}
    except Exception as err:
        print(f"trader headlines from the news desk not used: {err}")
    traders = (TPL / "dashboard.html").read_text().replace("__DATA__", _embed(view))
    traders = traders.replace("<title>", "<title>For traders: ", 1)
    (site / "traders.html").write_text(reader.retrofit(traders, "traders"))
    (site / "data.json").write_text(json.dumps(snap, indent=2, default=str))
    if snap.get("corridors"):
        cor = (TPL / "corridors.html").read_text().replace("__DATA__", _embed(snap["corridors"]))
        (site / "corridors.html").write_text(reader.retrofit(cor, "map"))

    ctpl = (TPL / "country.html").read_text()
    for c in snap["countries"]:
        page = {"as_of": snap["as_of"], "mode": snap["mode"], "country": c,
                "history": history.get(c["iso3"], []), "summary": reader.country_summary(c)}
        if c["iso3"] == "UKR" and snap.get("black_sea"):
            bs = snap["black_sea"]
            page["black_sea"] = {"latest": bs.get("latest"), "chokepoints": bs.get("chokepoints", []),
                                 "groups": [g for g in bs.get("groups", []) if g["key"].startswith("ua")],
                                 "alerts": bs.get("alerts", []), "read": bs.get("read")}
        html = ctpl.replace("__NAME__", c["name"].replace("<", "")).replace("__DATA__", _embed(page))
        (site / "c" / f"{c['iso3']}.html").write_text(reader.retrofit(html, "countries", depth=1))
    reader.build(snap, site)  # Today, News, Map, Black Sea, Prices, Countries
    if Path(out).resolve() == ROOT:
        reader.write_stale_report(snap)  # data/recheck.md and the run's summary page
    (site / ".nojekyll").write_text("")
    return site / "index.html"
