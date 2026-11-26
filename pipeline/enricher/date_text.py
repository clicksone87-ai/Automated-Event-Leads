"""Find an event's dates in free text ("2-3 March 2027", "del 4 al 6 de mayo de 2027").

Deliberately strict: a wrong date is worse than none, because it decides who gets contacted.
Only future dates with a day, a month name and a year count, and dates that follow words such
as "deadline" or "registration" are ignored.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from pipeline.textutils import fold

# accent-folded; en, es, pt, de, fr, it, ar
MONTHS: dict[str, int] = {}
for _number, _names in enumerate(
    (
        "january jan enero ene janeiro januar janner janvier gennaio gen يناير",
        "february feb febrero fevereiro fev februar fevrier febbraio فبراير",
        "march mar marzo marco marz mars مارس",
        "april apr abril abr avril aprile ابريل",
        "may mayo maio mai maggio mag مايو",
        "june jun junio junho juni juin giugno giu يونيو",
        "july jul julio julho juli juillet luglio lug يوليو",
        "august aug agosto ago aout اغسطس",
        "september sept sep septiembre setiembre setembro set septembre settembre سبتمبر",
        "october oct octubre outubro out oktober okt octobre ottobre ott اكتوبر",
        "november nov noviembre novembro novembre نوفمبر",
        "december dec diciembre dic dezembro dez dezember decembre dicembre ديسمبر",
    ),
    start=1,
):
    for _name in _names.split():
        MONTHS[_name] = _number

_M = r"(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\b\.?"
_D = r"\d{1,2}(?:st|nd|rd|th|er|º|ª|\.)?"
_TO = r"\s*(?:-|to|through|until|al|a|ao|bis|au|and|e|y|et|und|الى)\s*(?:the\s+|el\s+|le\s+)?"
_OF = r"\s*(?:de\s+|of\s+|di\s+)?"
_SEP = r"(?:\s*,\s*|\s+(?:de\s+|del\s+)?)"
_YEAR = r"(?P<y>20\d{2})\b"

_PATTERNS = (
    # July 30 - August 1, 2027 | Apr 14 - 18, 2027 | May 20, 2027
    rf"\b(?P<m1>{_M})\s*(?P<d1>{_D})(?:\s*,?\s*(?P<y1>20\d{{2}}))?"
    rf"(?:{_TO}(?:(?P<m2>{_M})\s*)?(?P<d2>{_D}))?{_SEP}{_YEAR}",
    # 30 May - 1 June 2027 | del 4 al 6 de mayo de 2027 | 5. Mai 2027
    rf"\b(?P<d1>{_D})(?:{_OF}(?P<m0>{_M}))?(?:{_TO}(?P<d2>{_D}))?{_OF}(?P<m1>{_M}){_SEP}{_YEAR}",
    r"\b(?P<y>20\d{2})-(?P<iso_m>\d{2})-(?P<iso_d>\d{2})\b",
)
_REGEXES = tuple(re.compile(p) for p in _PATTERNS)
_NOT_EVENT = re.compile(
    r"(deadline|registration|register|submi\w*|early bird|abstract\w*|posted|published|updated|"
    r"copyright|on sale|presale|applications?|closes?|inscripci\w*|inscri\w*|plazo|publicad\w*|"
    r"anmeld\w*|frist|einreich\w*|publie\w*|limite|scadenza|iscrizion\w*|prazo)\W+(?:\w+\W+){0,2}$"
)
_MAX_AHEAD = timedelta(days=3 * 365)
_MAX_SPAN = timedelta(days=120)


def _day(text: str) -> int:
    return int(re.match(r"\d+", text).group())  # type: ignore[union-attr]


def _month(text: str) -> int:
    return MONTHS[text.rstrip(".")]


def _build(m: re.Match[str]) -> tuple[date, date | None]:
    g = m.groupdict()
    year = int(g["y"])
    if g.get("iso_m"):
        return date(year, int(g["iso_m"]), int(g["iso_d"])), None
    last_month = _month(g["m1"])
    if "m0" in g:  # day first: the month after the range belongs to the end
        first_month, end_month = (_month(g["m0"]) if g["m0"] else last_month), last_month
    else:
        first_month = last_month
        end_month = _month(g["m2"]) if g["m2"] else last_month
    end = date(year, end_month, _day(g["d2"])) if g["d2"] else None
    start = date(year, first_month, _day(g["d1"]))
    if end and start > end:  # Dec 30 - Jan 2, 2027
        start = start.replace(year=year - 1)
    if end and end - start > _MAX_SPAN:
        end = None
    return start, end


def find_dates(text: str, *, today: date) -> list[tuple[date, date | None]]:
    """Distinct plausible (start, end) pairs in order of appearance."""
    folded = re.sub(r"[‐‑‒–—―]", "-", fold(text))
    hits: list[tuple[int, int, date, date | None]] = []
    for regex in _REGEXES:
        for m in regex.finditer(folded):
            try:
                start, end = _build(m)
            except ValueError:  # 31 June
                continue
            if not today <= start <= today + _MAX_AHEAD:
                continue
            if _NOT_EVENT.search(folded[max(0, m.start() - 45) : m.start()]):
                continue
            hits.append((m.start(), m.end(), start, end))
    out: list[tuple[date, date | None]] = []
    covered = -1
    for begin, stop, start, end in sorted(hits, key=lambda h: (h[0], -h[1])):
        if begin < covered:  # inside an earlier, longer match
            continue
        covered = stop
        if (start, end) not in out:
            out.append((start, end))
    return out


def date_from_snippet(text: str, *, today: date) -> tuple[date, date | None] | None:
    """First date of a title + search snippet. Several different dates in one snippet that are
    far apart mean a listing, not an event."""
    found = find_dates(text, today=today)
    if not found or max(s for s, _ in found) - min(s for s, _ in found) > timedelta(days=60):
        return None
    return found[0]


def date_from_page(text: str, *, today: date) -> tuple[date, date | None] | None:
    """Date of an event page: only when the page's opening text agrees on one period."""
    found = find_dates(text[:4000], today=today)
    if not found or max(s for s, _ in found) - min(s for s, _ in found) > timedelta(days=7):
        return None
    return found[0]
