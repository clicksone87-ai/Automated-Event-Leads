"""Find people asking for IT services for their events: websites, apps, ticketing, streaming...

Search results are kept only when the text shows all three of: someone asking, an IT service,
and an event. Agencies advertising, job adverts and "best X" articles are dropped. A person still
has to read each one: the classifier sees a title and a snippet, not the whole page.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from pipeline.budget import BudgetExceeded
from pipeline.collectors.base import CollectorError, HttpFetcher
from pipeline.config import active_countries, country_name, load_countries
from pipeline.db.models import Organizer, ServiceRequest
from pipeline.enricher.contacts import (
    emails_from_html,
    phones_from_html,
    rank_emails,
)
from pipeline.enricher.organizer import organizer_key
from pipeline.privacy import allowed_emails
from pipeline.search import Hit, WebSearch
from pipeline.settings import Settings
from pipeline.textutils import canonical_url, classify_link, fold, host_of, social_platform

log = logging.getLogger(__name__)

TEMPLATES: dict[str, tuple[str, ...]] = {
    "en": (
        '"looking for" web developer OR designer event website {place}',
        '"request for proposals" conference OR festival branding OR website design {place}',
        "site:facebook.com need website OR graphic design OR branding for my event {place}",
        '"issued an RFP" OR "invites proposals" event branding OR website OR app {place}',
        "site:instagram.com looking for designer OR developer event {place}",
        "site:linkedin.com/posts looking for agency event branding OR design OR website {place}",
        '"need help" event motion graphics OR video OR registration website {place}',
    ),
    "es": (
        "busco desarrollador web para evento {place}",
        "licitación desarrollo web congreso evento {place}",
        "site:facebook.com necesito página web para evento {place}",
        "solicitud de propuesta aplicación para eventos {place}",
    ),
    "pt": (
        "procuro desenvolvedor site para evento {place}",
        "licitação desenvolvimento site aplicativo evento {place}",
        "site:facebook.com preciso de site para evento {place}",
    ),
    "de": (
        "suche Webentwickler für Veranstaltung Website {place}",
        "Ausschreibung Website Kongress Messe Entwicklung {place}",
        "Ausschreibung Event App Veranstaltung {place}",
    ),
    "fr": (
        "cherche développeur site web événement {place}",
        "appel d'offres site internet festival salon {place}",
        "appel d'offres application mobile événement {place}",
    ),
    "it": (
        "cerco sviluppatore sito web evento {place}",
        "bando sviluppo sito web festival fiera {place}",
        "gara app evento congresso {place}",
    ),
    "ar": (
        "مطلوب مطور موقع إلكتروني لفعالية الإمارات",
        "مناقصة تصميم موقع إلكتروني مؤتمر معرض الإمارات",
        "نبحث عن شركة تطبيق فعاليات الإمارات",
    ),
}


def _words(*parts: str) -> re.Pattern[str]:
    """Patterns run on accent-folded lower-case text."""
    return re.compile(r"\b(?:" + "|".join(parts) + r")\b")


_FORMAL = (
    "rfps?", "rfqs?", "requests? for (?:proposals?|quotations?|quotes?)",
    "call for (?:bids|tenders)", "invitation to (?:bid|tender)", "tender", r"licitac\w+",
    "solicitud de propuestas?", "ausschreibung", r"appels? d.offres", "bando", "gara",
    "مناقصة", "طلب عروض", "طلب تقديم عروض",
)  # fmt: skip
FORMAL = _words(*_FORMAL)
_PERSONAL = (
    "looking for", "we need", "i need", "in need of", "seeking", "wanted",
    "need(?:s|ed)? (?:a|an|help|someone|to (?:build|create))",
    "can anyone recommend", "recommendations? for",
    "busco", "buscamos", "necesito", "necesitamos", "se busca",
    "procuro", "procuramos", "preciso de", "precisamos",
    "suche", "suchen", "gesucht", "brauchen?",
    "cherche", "cherchons", "recherche un", "besoin d",
    "cerco", "cerchiamo", "cercasi",
    "مطلوب", "نبحث عن", "ابحث عن", "نحتاج",
)  # fmt: skip
DEMAND = _words(*_FORMAL, *_PERSONAL)
SERVICES: dict[str, re.Pattern[str]] = {
    "website": _words(
        "web ?sites?", "web ?page", "landing page",
        "web ?(?:developer|designer|development|design)", "pagina web", "sitio web",
        r"desarroll\w+ web", "site", "sito", "webseite", r"webentwick\w+",
        "developpeur web", "sviluppatore web", "(?:ال)?موقع (?:ال)?الكتروني", "مطور مواقع",
    ),
    "app": _words(
        "apps?", "application mobile", "aplicacion(?:es)?", "aplicativos?", "applicazione",
        "(?:ال|لل|ل)?تطبيق",
    ),
    "ticketing": _words("ticketing", "ticket (?:system|platform)", "billetterie"),
    "registration": _words(
        "registration (?:system|platform|software|site|website|form)", "check-?in system"
    ),
    "streaming": _words(r"live ?stream\w*", "(?:virtual|hybrid) event platform"),
    "software": _words(
        "event management (?:software|system|platform)", r"software develop\w+", "crm",
        "it (?:support|services)",
    ),
    "graphic_design": _words(
        "graphic design(?:er)?", "posters?", "flyers?", "banners?", "visual design",
        "diseno grafico", "design grafico", "grafikdesign", "graphiste", "grafica", "تصميم جرافيك",
    ),
    "branding": _words(
        "branding", "brand identity", "visual identity", "logo design", "rebrand(?:ing)?",
        "identidad de marca", "identidade visual", "markenidentitat", "identite visuelle",
        "هوية بصرية",
    ),
    "ui_ux": _words(
        r"ui\s*/?\s*ux", "ux design(?:er)?", "ui design(?:er)?", "user interface",
        "user experience", "wireframes?", "prototypes?",
    ),
    "presentation_design": _words(
        "presentation design(?:er)?", "pitch deck", "slide deck", "keynote slides?",
        "powerpoint design", "speaker slides?",
    ),
    "social_media_design": _words(
        "social media design(?:er)?", "social media graphics?", "social creatives?",
        "instagram graphics?", "carousel design",
    ),
    "motion_animation": _words(
        "motion graphics?", "animation", "animated video", "2d animation", "3d animation",
        "motion design(?:er)?",
    ),
    "video_multimedia": _words(
        "video edit(?:ing|or)?", "promo video", "event video", "multimedia design",
        "video production", "aftermovie",
    ),
    "illustration_art": _words(
        "illustration", "illustrator", "digital art", "key visual", "custom artwork",
    ),
    "advertising_marketing": _words(
        "advertising design", "marketing design", "ad creatives?", "campaign design",
        "marketing collateral",
    ),
    "ecommerce_design": _words(
        "e-?commerce design", "online store", "merch store", "shopify", "woocommerce",
    ),
    "print_publication": _words(
        "print design", "publication design", "brochures?", "booklets?", "programmes?",
        "event signage", "catalog(?:ue)?",
    ),
    "fashion_apparel": _words(
        "apparel design", "fashion design", "merch(?:andise)? design", "t-shirt design",
        "event merch", "uniforms?",
    ),
    "email_newsletter": _words(
        "email design", "newsletter design", "email template", "edm design",
    ),
}  # fmt: skip
EVENT = _words(
    "events?", "conferences?", "festivals?", "expo", "exhibitions?", "trade ?shows?", "meetups?",
    "summits?", "concerts?", "weddings?", "conventions?", "eventos?", r"congres\w+", "ferias?",
    "feiras?", r"veranstaltung\w*", r"konferenz\w*", r"kongress\w*", r"messe\w*", "evenements?",
    "salon", "eventi", r"convegn\w+", "fier[ae]",
    "(?:ال|لل|ل)?(?:فعالية|فعاليات|موتمر|معرض|مهرجان)",
)  # fmt: skip
SUPPLY = _words(
    r"we (?:offer|provide|build|create|design|speciali\w+)", "our (?:services|clients)",
    "hire us", "contact us for", "get a (?:free )?quote", "free (?:demo|trial)", "portfolio",
    r"(?:top|best) \d+", "best .{0,40}(?:agency|agencies|company|companies|software|tools|apps)",
    "all-in-one", "in minutes", "saas",
    r"(?:es|e|is|ist|est) (?:una?|uma|a|an|eine?|une?) (?:\w+ )?"
    r"(?:platform|plataforma|plattform|plateforme|piattaforma|software)",
   "how to", "guide to", "templates?", "examples", "what is", "pricing", "tutorial",
    "ofrecemos", "nuestros servicios", "oferecemos", "nossos servicos", "wir bieten",
    "unsere leistungen", "nous proposons", "nos services", "offriamo", "i nostri servizi",
    "نقدم", "خدماتنا",
)  # fmt: skip
JOB = _words(
    "salary", "full[- ]time", "part[- ]time", "job description", "apply now",
    "years of experience", r"vacanc\w+", "internship", "careers?", "stellenangebot", "vollzeit",
    "cdi", "empleo", "vaga de emprego", "وظيفة", "وظايف", "راتب",
)  # fmt: skip
# "RFP" alone is mostly vendors writing about RFPs. A real one is issued, or has a deadline.
ISSUED = _words(
    "issued", "issues", "invites?", "inviting",
    r"solicit\w*", r"deadline\w*", r"due (?:date|by|on)",
    "closing date", "closes", r"submi\w+", "responses?", "bidders?", "proposals? (?:must|from|for)",
    "seeking", "seeks", r"plazo\w*", r"prazo\w*", "frist", "date limite", "scadenza",
)  # fmt: skip
PERSONAL = _words(*_PERSONAL)
VENDOR_PATH = re.compile(r"/(?:blog|solutions?|products?|features?|resources|templates?|guides?)/")
JOB_HOSTS = ("indeed.com", "glassdoor.com", "ziprecruiter.com", "monster.com", "infojobs.net")
_YEAR = re.compile(r"\b20[12]\d\b")


@dataclass(frozen=True, slots=True)
class Match:
    services: list[str]
    score: float


def classify(title: str, snippet: str, url: str, *, today: date) -> Match | None:
    text = fold(f"{title}. {snippet}")
    host = host_of(url) or ""
    if any(host == h or host.endswith("." + h) for h in JOB_HOSTS):
        return None
    if SUPPLY.search(text) or JOB.search(text) or VENDOR_PATH.search(url.lower()):
        return None
    english_rfp = re.search(r"\b(?:rfps?|rfqs?|requests? for|tender)\b", text)
    if english_rfp and not (ISSUED.search(text) or PERSONAL.search(text)):
        return None
    services = [name for name, pattern in SERVICES.items() if pattern.search(text)]
    if not services or not DEMAND.search(text) or not EVENT.search(text):
        return None
    years = [int(y) for y in _YEAR.findall(text)]
    if years and max(years) < today.year:
        return None
    score = 50.0 + 10 * min(len(services), 2)
    score += 20 if FORMAL.search(text) else 0
    score += 10 if social_platform(url) else 0
    return Match(services, score)


def platform_of(url: str) -> str:
    if (host_of(url) or "").endswith("reddit.com"):
        return "reddit"
    return social_platform(url) or "web"


def build_request_queries(
    countries: list[str] | None, langs: list[str] | None, *, today: date, count: int
) -> list[tuple[str, str, str]]:
    """(query, country, lang), different countries first, moving on every day."""
    known = load_countries()
    per_country: list[list[tuple[str, str, str]]] = []
    for code in countries or active_countries():
        country = known.get(code.upper())
        if country is None:
            continue
        per_country.append(
            [
                (t.format(place=country_name(country.code)), country.code, lang)
                for lang in country.langs
                if not langs or lang in langs
                for t in TEMPLATES.get(lang, ())
            ]
        )
    depth = max((len(q) for q in per_country), default=0)
    queries = [q[i] for i in range(depth) for q in per_country if i < len(q)]
    if not queries or count <= 0:
        return []
    start = today.toordinal() * count % len(queries)
    return (queries[start:] + queries[:start])[:count]


def find_requests(
    session: Session,
    settings: Settings,
    http: HttpFetcher,
    queries: list[tuple[str, str, str]],
    *,
    today: date,
    run_id: int | None,
    errors: list[str],
    max_pages: int = 10,
) -> tuple[int, int, set[int]]:
    """Search, classify and store as leads. Returns (results seen, new requests, organizer ids)."""
    engine = WebSearch(settings, http)
    seen = created = pages = 0
    asking: set[int] = set()
    for query, country, lang in queries:
        try:
            hits = engine.search(query, lang=lang, country=country, recent=True)
        except BudgetExceeded as exc:
            log.warning("it_requests stopped: %s", exc)
            break
        except CollectorError as exc:
            errors.append(f"it_requests {country}/{lang}: {exc}")
            continue
        seen += len(hits)
        for hit in hits:
            match = classify(hit.title, hit.snippet, hit.url, today=today)
            if match is None:
                log.info("it_requests rejected: %s | %s", hit.title[:90], host_of(hit.url))
                continue
            row, is_new = _upsert(session, hit, match, country, lang, query, run_id)
            created += is_new
            # Never opens social networks or platforms, only ordinary sites.
            readable = classify_link(row.url) == "website" and not urlsplit(
                row.url
            ).path.lower().endswith(".pdf")
            if is_new and readable and pages < max_pages:
                pages += 1
                email, phone = _contact(http, row.url, country)
                row.contact_email = email
                row.contact_phone = phone
            asking.add(link_organizer(session, row).id)
        session.commit()
    return seen, created, asking


_ISSUER = re.compile(r"^(.{3,120}?)\s+(?:has |have )?(?:issued|issues|invites|is seeking|seeks)\b")
_SOCIAL_OWNER = re.compile(
    r"^(.{2,80}?)\s+(?:on|en|no|auf|sur|su) (?:Facebook|Instagram|LinkedIn)\b"
)


def requester_name(row: ServiceRequest) -> str:
    """Who is asking, as far as the search result shows; otherwise the title."""
    if m := _SOCIAL_OWNER.match(row.title):
        return m.group(1)
    for text in (row.snippet or "", row.title):
        if m := _ISSUER.match(text):
            return m.group(1).removeprefix("The ").strip()
    return row.title[:120]


def link_organizer(session: Session, row: ServiceRequest) -> Organizer:
    """The organizer behind a request, created if needed, so it shows up as a normal lead."""
    org = session.get(Organizer, row.organizer_id) if row.organizer_id else None
    if org is None:
        name = requester_name(row)
        key = organizer_key(name) or (host_of(row.url) or row.url)[:300]
        org = session.scalar(
            select(Organizer).where(
                Organizer.normalized_name == key, Organizer.country == row.country
            )
        )
        if org is None:
            org = Organizer(
                name=name,
                normalized_name=key,
                country=row.country,
                socials={},
                emails=[],
                phones=[],
            )
            session.add(org)
            session.flush()
        row.organizer_id = org.id
    if row.contact_email and row.contact_email not in (org.emails or []):
        org.emails = [*(org.emails or []), row.contact_email]
    if row.contact_phone and row.contact_phone not in (org.phones or []):
        org.phones = [*(org.phones or []), row.contact_phone]
    session.flush()
    return org


def _contact(http: HttpFetcher, url: str, country: str) -> tuple[str | None, str | None]:
    try:
        html = http.get_html(url)
    except CollectorError as exc:
        log.info("it_requests contact: %s", exc)
        return None, None
    ranked = rank_emails(allowed_emails(country, emails_from_html(html)), host_of(url))
    phones = phones_from_html(html)
    return (ranked[0] if ranked else None), (phones[0] if phones else None)


def _upsert(
    session: Session,
    hit: Hit,
    match: Match,
    country: str,
    lang: str,
    query: str,
    run_id: int | None,
) -> tuple[ServiceRequest, bool]:
    url = canonical_url(hit.url)
    row = session.scalar(select(ServiceRequest).where(ServiceRequest.url == url))
    created = row is None
    if row is None:
        row = ServiceRequest(
            url=url, country=country, lang=lang, query=query, first_seen_run_id=run_id
        )
        session.add(row)
    row.title = hit.title[:500]
    row.snippet = hit.snippet[:2000]
    row.platform = platform_of(url)
    row.posted = (hit.date or "")[:100] or row.posted
    row.services = match.services
    row.score = match.score
    row.last_seen_at = datetime.now(UTC)
    session.flush()
    return row, created
