"""Build src/imagesorter/data/places.tsv.gz, zones.tsv.gz and countries.tsv from GeoNames.

Run once in a while (place data changes slowly):

    uv run --with babel python packaging/make_places.py

GeoNames data is CC BY 4.0 (https://www.geonames.org); country names in other
languages come from the Unicode CLDR (via Babel, Unicode licence).
"""

from __future__ import annotations

import csv
import gzip
import io
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

DUMP = "https://download.geonames.org/export/dump/"
OUT = Path(__file__).resolve().parent.parent / "src" / "imagesorter" / "data"
KEEP = {"PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLA5", "PPLC", "PPLG", "PPLS", "PPLF", "PPLL", "PPLR", "STLMT"}
ALT_FROM_POP = 100_000      # other-language names only for bigger cities (München, Lissabon, Rom)
LANGS = ("de", "fr", "es", "it", "nl", "pt", "pl", "sv", "da", "tr")
LATIN = re.compile(r"^[A-Za-zÀ-ɏḀ-ỿ' .\-]+$")


def fetch(name: str, cache: Path | None) -> bytes:
    if cache and (cache / name).is_file():
        return (cache / name).read_bytes()
    with urllib.request.urlopen(DUMP + name, timeout=120) as r:
        return r.read()


def main(cache: Path | None = None) -> None:
    with zipfile.ZipFile(io.BytesIO(fetch("cities1000.zip", cache))) as z:
        cities = z.read("cities1000.txt").decode("utf-8")
    admin1 = {}
    for line in fetch("admin1CodesASCII.txt", cache).decode("utf-8").splitlines():
        code, name, _ascii, _id = line.split("\t")
        admin1[code] = name

    rows = []
    zones = {}
    for line in cities.splitlines():
        f = line.split("\t")
        if f[7] not in KEEP:
            continue
        gid, name, ascii_name, alts = f[0], f[1], f[2], f[3]
        lat, lon, cc, a1, pop = float(f[4]), float(f[5]), f[8], f[10], int(f[14] or 0)
        names = []
        if ascii_name != name:
            names.append(ascii_name)
        if pop >= ALT_FROM_POP:
            for a in alts.split(","):
                a = a.strip()
                if 2 < len(a) <= 30 and LATIN.match(a) and a.lower() not in {n.lower() for n in [name, *names]}:
                    names.append(a)
                if len(names) >= 60:
                    break
        rows.append((gid, name, "|".join(names), admin1.get(f"{cc}.{a1}", ""), cc, f"{lat:.4f}", f"{lon:.4f}", str(pop)))
        if f[17]:
            zones[gid] = f[17]
    rows.sort(key=lambda r: (r[4], -int(r[7])))
    OUT.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT / "places.tsv.gz", "wt", encoding="utf-8", newline="", compresslevel=9) as out:
        out.write("# GeoNames cities1000 (CC BY 4.0, https://www.geonames.org): id, name, other names, region, country, lat, lon, population\n")
        w = csv.writer(out, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE, escapechar="\\")
        w.writerows(rows)
    write_zones(zones, [r[0] for r in rows])

    from babel import Locale

    locales = [Locale(lang) for lang in LANGS]
    with open(OUT / "countries.tsv", "w", encoding="utf-8", newline="") as out:
        out.write("# Country code, English name (GeoNames), names in other languages (Unicode CLDR via Babel)\n")
        for line in fetch("countryInfo.txt", cache).decode("utf-8").splitlines():
            if line.startswith("#") or not line.strip():
                continue
            f = line.split("\t")
            cc, name = f[0], f[4]
            other = []
            for loc in locales:
                n = loc.territories.get(cc)
                if n and n.lower() != name.lower() and n.lower() not in {o.lower() for o in other}:
                    other.append(n)
            out.write(f"{cc}\t{name}\t{'|'.join(other)}\n")
    print("places:", len(rows), (OUT / "places.tsv.gz").stat().st_size, "bytes")


def write_zones(zones: dict[str, str], order: list[str]) -> None:
    """The time zone of each town (for GPS logs, places.Gazetteer.zone_of), one line per line of
    places.tsv.gz in the same order; empty where it is the same as the line before (the towns
    are sorted by country, so most lines are empty), "-" where GeoNames gives none."""
    with gzip.open(OUT / "zones.tsv.gz", "wt", encoding="utf-8", newline="", compresslevel=9) as out:
        out.write(f"# GeoNames cities1000 (CC BY 4.0): the IANA time zone of each town in places.tsv.gz, {len(order)} lines\n")
        last = None
        for gid in order:
            z = zones.get(gid) or "-"
            out.write(("" if z == last else z) + "\n")
            last = z


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
