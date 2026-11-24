# cleaner/data

`cities.csv` is a small, hand-curated subset of [GeoNames](https://www.geonames.org) used to
resolve city names (including names in other languages) to an ISO country code. It holds the
largest cities in each market in `config/countries.yaml`. Population figures are approximate.
They are only used to choose between cities with the same name, such as Valencia (ES or VE) or
Córdoba (ES or AR).

GeoNames data is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Attribution is required in any product built on this data.

Columns: `name,ascii_name,country_code,population,alternate_names` (alternate names are separated by `|`).

**TODO:** replace this file with the full `cities15000` dump filtered to the markets we cover:

```bash
uv run --project pipeline python -m pipeline.scripts.build_geonames
```
