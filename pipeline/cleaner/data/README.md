# cleaner/data

`cities.csv` resolves city names (including names in other languages) to an ISO country code.
It is generated: `cities_curated.csv` (hand-curated, authoritative) plus every other
[GeoNames](https://www.geonames.org) city of at least 50,000 people in our markets, without
city districts. Population figures choose between cities with the same name, such as
Valencia (ES or VE). Rebuild with:

```bash
uv run --project pipeline python -m pipeline.scripts.build_geonames
```

GeoNames data is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Attribution is required in any product built on this data.

Columns: `name,ascii_name,country_code,population,alternate_names` (alternate names are separated by `|`).
