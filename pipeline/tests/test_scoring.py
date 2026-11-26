"""Needs tagging + lead score. TODO: golden tests from real labelled leads."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from pipeline.scoring.lead_score import proximity_factor, score_lead
from pipeline.scoring.needs_tagger import tag_needs

TODAY = date(2026, 11, 24)


@dataclass
class Org:
    website: str | None = None
    socials: dict = field(default_factory=dict)


@dataclass
class Ev:
    url: str
    start_date: date | None


def test_no_website_and_upcoming_event():
    needs = tag_needs(Org(), [Ev("https://eventbrite.com/e/1", TODAY + timedelta(days=30))], TODAY)
    assert needs == ["poster", "landing_page", "website"]


def test_own_landing_page_and_instagram():
    org = Org("https://org.test", {"instagram": "https://instagram.com/org"})
    events = [Ev("https://org.test/fest", TODAY + timedelta(days=200))]
    assert tag_needs(org, events, TODAY) == ["carousel"]


def test_linktree_is_not_a_website():
    assert "website" in tag_needs(Org("https://linktr.ee/org"), [], TODAY)


def test_proximity_sweet_spot():
    assert proximity_factor(None) == 0 == proximity_factor(-1)
    assert proximity_factor(5) < proximity_factor(45) == 1.0
    assert proximity_factor(120) > proximity_factor(400)


def test_score_bounds_and_breakdown():
    org = Org("https://org.test", {"instagram": "x"})
    events = [Ev(f"https://e.test/{i}", TODAY + timedelta(days=40)) for i in range(6)]
    needs = tag_needs(org, events, TODAY)
    result = score_lead(org, events, needs, TODAY)
    assert 0 <= result.score <= 100
    assert result.score == sum(result.breakdown.values())
    assert result.breakdown["events"] == 30 and result.breakdown["proximity"] == 35

    empty = score_lead(Org(), [], [], TODAY)
    assert empty.score == 0


def test_agency_service_tags_for_upcoming_events():
    @dataclass
    class RichEv:
        url: str
        start_date: date | None
        title: str = ""
        keyword: str = ""
        description: str = ""

    org = Org("https://summit.test", {"instagram": "https://instagram.com/summit"})
    events = [
        RichEv(
            url="https://summit.test/2027",
            start_date=TODAY + timedelta(days=30),
            title="Global Fashion & E-Commerce Conference 2027",
            keyword="conference",
            description="Apparel showcase and digital art exhibition.",
        )
    ]
    needs = tag_needs(org, events, TODAY)
    for expected in (
        "graphic_design",
        "branding",
        "presentation_design",
        "social_media_design",
        "advertising_marketing",
        "ecommerce_design",
        "print_publication",
        "fashion_apparel",
        "email_newsletter",
        "illustration_art",
    ):
        assert expected in needs
