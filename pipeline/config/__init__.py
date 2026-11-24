"""Loaders for `countries.yaml` and `keywords.yaml`.

TODO: per-country keyword overrides (e.g. "fiesta" for MX, "quermesse" for BR).
TODO: validate YAML against a JSON schema in CI.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).parent
SUPPORTED_LANGS = ("en", "es", "pt", "de", "fr", "it")


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    region: str
    langs: tuple[str, ...]
    aliases: tuple[str, ...] = ()


@cache
def load_countries(path: Path | None = None) -> dict[str, Country]:
    data = yaml.safe_load((path or CONFIG_DIR / "countries.yaml").read_text(encoding="utf-8"))
    countries: dict[str, Country] = {}
    for region, entries in data["regions"].items():
        for raw_code, spec in entries.items():
            code = str(raw_code).upper()
            if len(code) != 2:
                raise ValueError(f"countries.yaml: {raw_code!r} is not an ISO-3166 alpha-2 code")
            langs = tuple(spec.get("langs") or ["en"])
            unknown = set(langs) - set(SUPPORTED_LANGS)
            if unknown:
                raise ValueError(f"countries.yaml: {code} uses unsupported langs {unknown}")
            countries[code] = Country(
                code=code,
                name=spec["name"],
                region=region,
                langs=langs,
                aliases=tuple(spec.get("aliases") or ()),
            )
    return countries


@cache
def load_keywords(path: Path | None = None) -> dict[str, tuple[str, ...]]:
    data = yaml.safe_load((path or CONFIG_DIR / "keywords.yaml").read_text(encoding="utf-8"))
    return {str(lang): tuple(words) for lang, words in data["keywords"].items()}


def country_name(code: str) -> str:
    country = load_countries().get(code.upper())
    return country.name if country else code


def region_for(code: str) -> str | None:
    country = load_countries().get(code.upper())
    return country.region if country else None
