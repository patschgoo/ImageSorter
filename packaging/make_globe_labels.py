"""Build src/imagesorter/ui/labels.json, the names on the globe: country names and the cities a map shows
first (Natural Earth, with the zoom each belongs to), then smaller towns for close views (GeoNames).

    python packaging/make_globe_labels.py ne_50m_admin_0_countries.geojson ne_10m_populated_places.geojson \
        places.tsv.gz src/imagesorter/ui/labels.json 5000

The two Natural Earth files: https://github.com/nvkelso/natural-earth-vector/tree/master/geojson (public
domain). places.tsv.gz: the towns table that packaging/make_places.py reads from GeoNames (CC BY 4.0).
The last number: the fewest people a town has to be on the globe.
"""
import gzip, json, sys
ne, pp, places, out, minpop = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
countries = []
for f in json.load(open(ne, encoding="utf-8"))["features"]:
    p = f["properties"]
    if p.get("LABEL_X") is None or p.get("MIN_LABEL") is None:
        continue
    countries.append([p.get("NAME_EN") or p["NAME"], p.get("NAME_DE") or p.get("NAME_EN") or p["NAME"],
                      round(p["LABEL_Y"], 2), round(p["LABEL_X"], 2), p["MIN_LABEL"], p.get("MAX_LABEL") or 8, int(p.get("POP_EST") or 0)])
countries.sort(key=lambda c: (c[4], -c[6]))
countries = [c[:6] for c in countries]
cities, near = [], {}
for f in json.load(open(pp, encoding="utf-8"))["features"]:
    p = f["properties"]
    lon, lat = f["geometry"]["coordinates"]
    cc = p.get("ISO_A2") if p.get("ISO_A2") not in (None, "-99") else ""
    cities.append([p["NAME"], p.get("NAME_DE") or p["NAME"], round(lat, 3), round(lon, 3), p.get("MIN_ZOOM") or 8,
                   1 if p.get("ADM0CAP") else 0, int(p.get("POP_MAX") or 0), cc])
    near.setdefault((round(lat * 4), round(lon * 4)), []).append((lat, lon, p["NAME"], p.get("NAMEASCII")))
cities.sort(key=lambda c: (c[4] - 0.6 * c[5], -c[6]))
towns = []
for line in gzip.open(places, "rt", encoding="utf-8"):
    if line.startswith("#"):
        continue
    r = line.rstrip("\n").split("\t")
    pop, lat, lon = int(r[7] or 0), float(r[5]), float(r[6])
    if pop < minpop:
        continue
    dup = False
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            for a, b, n1, n2 in near.get((round(lat * 4) + i, round(lon * 4) + j), ()):
                d = abs(a - lat) + abs(b - lon)
                if d < 0.06 or (d < 0.35 and r[1] in (n1, n2)):
                    dup = True
    if not dup:
        towns.append([r[1], round(lat, 3), round(lon, 3), pop, r[4]])
towns.sort(key=lambda t: -t[3])
json.dump({"source": "Countries and cities: Natural Earth (public domain). Towns: GeoNames (CC BY 4.0).",
           "countries": countries, "cities": cities, "towns": towns},
          open(out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(len(countries), len(cities), len(towns))
