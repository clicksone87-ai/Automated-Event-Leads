"""Collector registry. Add a new source by subclassing `Collector` and listing it here.

TODO: run collectors concurrently (one thread per source) once per-host throttling exists.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from pipeline.collectors.apify import ApifyFacebookCollector, ApifyInstagramCollector
from pipeline.collectors.base import Collector, CollectorError, HttpFetcher, RawEvent
from pipeline.collectors.city_events import HelsinkiEvents, ParisEvents
from pipeline.collectors.eventbrite import EventbriteCollector
from pipeline.collectors.luma import LumaCollector
from pipeline.collectors.mock import MockCollector
from pipeline.collectors.reddit import RedditCollector
from pipeline.collectors.serpapi_google import SerpApiGoogleCollector
from pipeline.collectors.serpapi_web import SerpApiWebCollector
from pipeline.collectors.web_search import SocialSearchCollector, WebSearchCollector
from pipeline.settings import Settings

log = logging.getLogger(__name__)

REGISTRY: dict[str, type[Collector]] = {
    cls.name: cls
    for cls in (
        MockCollector,
        ParisEvents,
        HelsinkiEvents,
        SerpApiGoogleCollector,
        SerpApiWebCollector,
        WebSearchCollector,
        SocialSearchCollector,
        ApifyFacebookCollector,
        ApifyInstagramCollector,
        RedditCollector,
        EventbriteCollector,
        LumaCollector,
    )
}


def build_collectors(names: Iterable[str], settings: Settings) -> list[Collector]:
    """Instantiate collectors by name, skipping (with a warning) those missing credentials."""
    collectors: list[Collector] = []
    for name in names:
        cls = REGISTRY.get(name)
        if cls is None:
            raise ValueError(f"unknown collector {name!r}; known: {sorted(REGISTRY)}")
        collector = cls(settings)
        if not collector.is_configured():
            log.warning("skipping collector %s: missing %s", name, collector.missing_settings())
            continue
        collectors.append(collector)
    return collectors


__all__ = [
    "REGISTRY",
    "Collector",
    "CollectorError",
    "HttpFetcher",
    "RawEvent",
    "build_collectors",
]
