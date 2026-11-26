"""Rebuild cleaner/data/cities.csv from the GeoNames cities15000 dump.

    uv run --project pipeline python -m pipeline.scripts.build_geonames [--min-population 50000]

Downloads https://download.geonames.org/export/dump/cities15000.zip (~3 MB, CC BY 4.0) and
keeps cities in the countries listed in config/countries.yaml. Rows in cities_curated.csv win
(local names such as München); GeoNames only adds cities missing there. City districts
(feature code PPLX) are dropped.

TODO: the GeoNames alternate-names column mixes all languages and airport codes; filter to
      our six languages using alternateNamesV2 if false positives show up.
"""

from __future__ import annotations

import argparse
import csv
import io
import zipfile

import httpx

from pipeline.cleaner.normalize import CITIES_CSV
from pipeline.config import load_countries
from pipeline.textutils import fold

# Boroughs GeoNames classes as cities; searching them separately wastes credits.
BOROUGHS = {"Brooklyn", "Queens", "Manhattan", "The Bronx", "Staten Island", "Iztapalapa"}
CURATED_CSV = CITIES_CSV.with_name("cities_curated.csv")

DUMP_URL = "https://download.geonames.org/export/dump/cities15000.zip"
# https://download.geonames.org/export/dump/readme.txt (tab separated, no header)
COL_NAME, COL_ASCII, COL_ALT, COL_FEATURE, COL_COUNTRY, COL_POPULATION = 1, 2, 3, 7, 8, 14


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min-population", type=int, default=50_000)
    args = parser.parse_args()

    countries = set(load_countries())
    response = httpx.get(DUMP_URL, timeout=120, follow_redirects=True)
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        text = zf.read("cities15000.txt").decode("utf-8")

    with CURATED_CSV.open(encoding="utf-8", newline="") as fh:
        rows = [
            [r["name"], r["ascii_name"], r["country_code"], int(r["population"] or 0),
             r["alternate_names"]]
            for r in csv.DictReader(fh)
        ]  # fmt: skip
    known = {(r[2], fold(n)) for r in rows for n in (r[0], r[1], *r[4].split("|")) if n}
    for line in text.splitlines():
        cols = line.split("\t")
        population = int(cols[COL_POPULATION] or 0)
        if cols[COL_FEATURE] == "PPLX" or cols[COL_NAME] in BOROUGHS:
            continue
        names = (cols[COL_NAME], cols[COL_ASCII], *cols[COL_ALT].split(","))
        if any((cols[COL_COUNTRY], fold(n)) in known for n in names if n):
            continue
        if cols[COL_COUNTRY] in countries and population >= args.min_population:
            alt = "|".join(a for a in cols[COL_ALT].split(",") if a and not a.isupper())
            rows.append([cols[COL_NAME], cols[COL_ASCII], cols[COL_COUNTRY], population, alt])

    rows.sort(key=lambda r: (r[2], -r[3]))
    with CITIES_CSV.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["name", "ascii_name", "country_code", "population", "alternate_names"])
        writer.writerows(rows)
    print(f"wrote {len(rows)} cities to {CITIES_CSV}")


if __name__ == "__main__":
    main()
