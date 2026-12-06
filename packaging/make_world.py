"""Build src/imagesorter/ui/world.json, the offline map outlines, from Natural Earth (public domain).

    uv run python packaging/make_world.py

Land and country borders at 1:50m, rounded to 0.01 degrees (about 1 km) and stored as
delta-encoded integers: [[x0, y0, dx1, dy1, dx2, dy2, ...], ...] in hundredths of a degree.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

BASE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
OUT = Path(__file__).resolve().parent.parent / "src" / "imagesorter" / "ui" / "world.json"


def load(name: str, cache: Path | None) -> dict:
    if cache and (cache / name).is_file():
        return json.loads((cache / name).read_text(encoding="utf-8"))
    with urllib.request.urlopen(BASE + name, timeout=120) as r:
        return json.loads(r.read())


def lines_of(geom: dict) -> list[list]:
    t, c = geom["type"], geom["coordinates"]
    if t == "Polygon":
        return c
    if t == "MultiPolygon":
        return [ring for poly in c for ring in poly]
    if t == "LineString":
        return [c]
    if t == "MultiLineString":
        return c
    return []


def encode(line: list) -> list[int] | None:
    out, last = [], None
    for lon, lat in line:
        p = (round(lon * 100), round(lat * 100))
        if p == last:
            continue
        out += [p[0], p[1]] if last is None else [p[0] - last[0], p[1] - last[1]]
        last = p
    return out if len(out) >= 6 else None


def main(cache: Path | None = None) -> None:
    world = {"source": "Natural Earth 1:50m (public domain), naturalearthdata.com", "land": [], "borders": []}
    for key, name in (("land", "ne_50m_land.geojson"), ("borders", "ne_50m_admin_0_boundary_lines_land.geojson")):
        for f in load(name, cache)["features"]:
            for line in lines_of(f["geometry"]):
                enc = encode(line)
                if enc:
                    world[key].append(enc)
    OUT.write_text(json.dumps(world, separators=(",", ":")), encoding="utf-8")
    print(OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
