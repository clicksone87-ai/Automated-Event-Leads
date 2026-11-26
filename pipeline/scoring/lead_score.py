"""Lead score 0-100 = weighted sum of four signals (each normalised to 0..1):

  events     events per organiser (more events -> recurring design work), capped at 5
  website    has an own website (contactable, established); see needs for the opposite pitch
  proximity  days until the next event: sweet spot 15-90 days (time to design + promote)
  needs      number of tagged needs / 4, capped

The breakdown is stored on the lead so the dashboard can explain every score.

TODO: learn weights from outcomes (leads.status = replied/closed) once there is data.
TODO: add a "has_contact" signal once contact coverage is measured.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from pipeline.scoring.needs_tagger import ALL_NEEDS, EventLike, OrganizerLike
from pipeline.textutils import classify_link

WEIGHTS: dict[str, float] = {"events": 30.0, "website": 15.0, "proximity": 35.0, "needs": 20.0}
EVENTS_CAP = 5
NEEDS_CAP = 4


@dataclass(frozen=True)
class ScoreResult:
    score: float
    breakdown: dict[str, float]


def proximity_factor(days_until: int | None) -> float:
    if days_until is None or days_until < 0:
        return 0.0
    if days_until < 15:
        return 0.5  # probably too late for new design work
    if days_until <= 90:
        return 1.0
    if days_until <= 180:
        return 0.7
    return 0.4


def score_lead(
    organizer: OrganizerLike, events: Sequence[EventLike], needs: Sequence[str], today: date
) -> ScoreResult:
    upcoming = sorted(e.start_date for e in events if e.start_date and e.start_date >= today)
    days_until = (upcoming[0] - today).days if upcoming else None
    factors = {
        "events": min(len(events), EVENTS_CAP) / EVENTS_CAP,
        "website": 1.0 if classify_link(organizer.website) == "website" else 0.0,
        "proximity": proximity_factor(days_until),
        "needs": min(len(set(needs) & set(ALL_NEEDS)) / NEEDS_CAP, 1.0),
    }
    breakdown = {k: round(WEIGHTS[k] * v, 2) for k, v in factors.items()}
    return ScoreResult(score=round(sum(breakdown.values()), 2), breakdown=breakdown)
