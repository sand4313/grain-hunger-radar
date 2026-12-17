"""Builds templates/static/geo.json once: the dot grid for the world map and a point inside each country.

The site colours the dots by each morning's food-risk scores and pins stories to places, so neither
needs map libraries on GitHub's servers. Run again only if the projection or the shapes change:
    pip install shapely && python scripts/make_geo.py
"""
import json
from pathlib import Path

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
PROJ = {"lon0": -170, "lon1": 190, "lat0": -56, "lat1": 80, "step": 1.35}

topo = json.load(open(ROOT / "templates" / "vendor" / "countries-110m.json"))
sc, tr = topo["transform"]["scale"], topo["transform"]["translate"]
arcs = []
for a in topo["arcs"]:
    x = y = 0
    pts = []
    for dx, dy in a:
        x += dx
        y += dy
        pts.append((x * sc[0] + tr[0], y * sc[1] + tr[1]))
    arcs.append(pts)


def ring(idx):
    out = []
    for i in idx:
        seg = arcs[i] if i >= 0 else arcs[~i][::-1]
        out += seg if not out else seg[1:]
    xs = [p[0] for p in out]
    if max(xs) - min(xs) > 180:  # crosses the dateline: unwrap to 0..360
        out = [((p[0] + 360 if p[0] < 0 else p[0]), p[1]) for p in out]
    return out


shapes = []
for g in topo["objects"]["countries"]["geometries"]:
    polys = []
    if g["type"] == "Polygon":
        polys = [Polygon(ring(g["arcs"][0]), [ring(h) for h in g["arcs"][1:]])]
    elif g["type"] == "MultiPolygon":
        polys = [Polygon(ring(p[0]), [ring(h) for h in p[1:]]) for p in g["arcs"]]
    if not polys:
        continue
    geom = unary_union([p if p.is_valid else p.buffer(0) for p in polys])
    num = str(g.get("id", "")).zfill(3)
    shapes.append((geom, geom.bounds, num, g.get("properties", {}).get("name", "")))

dots = []
s = PROJ["step"]
j = 0
lat = PROJ["lat1"] - s / 2
while lat > PROJ["lat0"]:
    i = 0
    lon = PROJ["lon0"] + s / 2
    while lon < PROJ["lon1"]:
        L = lon - 360 if lon > 180 else lon
        for geom, b, num, _ in shapes:
            x0 = L if b[2] <= 180 else (L + 360 if L < 0 else L)
            if b[0] <= x0 <= b[2] and b[1] <= lat <= b[3] and geom.contains(Point(x0, lat)):
                dots.append([i, j, num])
                break
        lon += s
        i += 1
    lat -= s
    j += 1

centroids = {}
for geom, _, num, name in shapes:
    parts = list(geom.geoms) if hasattr(geom, "geoms") else [geom]
    big = max(parts, key=lambda p: p.area)
    pt = big.representative_point()
    lon = pt.x - 360 if pt.x > 180 else pt.x
    centroids[num] = [round(lon, 2), round(pt.y, 2), name]

out = {"proj": PROJ, "cols": i, "rows": j, "dots": dots, "countries": centroids}
dest = ROOT / "templates" / "static" / "geo.json"
dest.parent.mkdir(parents=True, exist_ok=True)
dest.write_text(json.dumps(out, separators=(",", ":")))
print(f"{len(dots)} dots, {len(centroids)} countries, {dest.stat().st_size // 1024} KB")
