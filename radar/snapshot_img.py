"""Saves daily share images of the dashboard (site/og/*.png) for the beehiiv site and social posts.

Run after the site is built:  python -m radar.snapshot_img
Needs Playwright with Chromium (installed in the GitHub workflow). Never fails the run.
"""
import functools
import http.server
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
# Sticky bars would sit on top of an element screenshot once the page scrolls to it.
UNSTICK = "nav.tabs,th{position:static!important}"


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("playwright not installed; skipping images")
        return 0
    (SITE / "og").mkdir(exist_ok=True)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": 1280, "height": 900}, device_scale_factor=2)
            pg.emulate_media(color_scheme="light")
            pg.goto(url + "traders.html", wait_until="networkidle")
            pg.wait_for_selector("#map path.c", timeout=20000)
            pg.add_style_tag(content=UNSTICK)
            pg.locator(".mapbox").screenshot(path=str(SITE / "og" / "map.png"))
            pg.locator(".hero").screenshot(path=str(SITE / "og" / "overview.png"))
            bs = pg.locator("#bsbanner")
            if bs.count() and bs.is_visible():
                bs.screenshot(path=str(SITE / "og" / "blacksea.png"))
            pg.click("[data-tab=opps]")
            pg.locator("#opps").screenshot(path=str(SITE / "og" / "opportunities.png"))
            saved = ["map", "overview", "opportunities"] + (["blacksea"] if (SITE / "og" / "blacksea.png").exists() else [])
            if (SITE / "corridors.html").exists():
                pg.goto(url + "corridors.html", wait_until="networkidle")
                pg.wait_for_selector("#map path", timeout=20000)
                pg.add_style_tag(content=UNSTICK + ".mapbar{display:none}")
                pg.wait_for_timeout(500)
                pg.locator(".grid").first.screenshot(path=str(SITE / "og" / "corridors.png"))
                pg.locator("#mapbox").screenshot(path=str(SITE / "og" / "corridors-map.png"))
                saved += ["corridors", "corridors-map"]
            pg.goto(url, wait_until="networkidle")
            pg.wait_for_timeout(800)
            pg.locator(".live").screenshot(path=str(SITE / "og" / "today.png"))
            saved.append("today")
            b.close()
        print("saved " + ", ".join(f"site/og/{n}.png" for n in saved))
    except Exception as e:  # images are a nice-to-have; never break the daily run
        print(f"image capture failed: {e}", file=sys.stderr)
    finally:
        srv.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
