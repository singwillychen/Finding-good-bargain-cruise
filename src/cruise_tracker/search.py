"""The search page's logic: sentence-style filters, the price calendar, ranked results
with both sites' offers. See docs/UX_REDESIGN.md."""

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime
from statistics import median
from urllib.parse import urlencode, urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import CABIN_TYPES, Deal, Port, Region, Sailing, SourceListing, StarredSailing, Watch
from .scoring import collect_prices, source_label

NIGHT_BANDS = {"s": ("2–4 晚", 1, 4), "m": ("5–7 晚", 5, 7), "l": ("8 晚以上", 8, None)}
CABIN_CHOICES = [("min", "最低價"), ("interior", "內艙"), ("oceanview", "海景"), ("balcony", "陽台"), ("suite", "套房")]
SORTS = [("score", "划算度"), ("pn", "每晚最低"), ("date", "出發日")]
MONTHS_SHOWN = 3
MAX_RESULTS = 12


def _band(nights: int) -> str:
    return "s" if nights <= 4 else "m" if nights <= 7 else "l"


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


@dataclass
class SearchParams:
    ports: list[str]
    regions: list[str]
    nights: list[str]
    cabin: str = "min"
    start: date = field(default_factory=lambda: date.today().replace(day=1))
    day: date | None = None
    sort: str = "score"

    @classmethod
    def from_query(cls, q, default_ports: list[str]) -> "SearchParams":
        submitted = "q" in q  # a submitted form may legitimately leave a group empty (= any)
        ports = q.getlist("port") if submitted else default_ports
        regions = q.getlist("region")
        nights = [n for n in q.getlist("nights") if n in NIGHT_BANDS] if submitted else list(NIGHT_BANDS)
        cabin = q.get("cabin", "min")
        cabin = cabin if cabin in dict(CABIN_CHOICES) else "min"
        this_month = date.today().replace(day=1)
        try:
            start = max(date.fromisoformat(q.get("start", "") + "-01"), this_month)
        except ValueError:
            start = this_month
        try:
            day = date.fromisoformat(q.get("day", ""))
        except ValueError:
            day = None
        sort = q.get("sort", "score")
        return cls(ports, regions, nights, cabin, start, day, sort if sort in dict(SORTS) else "score")

    @property
    def cabins(self) -> list[str] | None:
        return None if self.cabin == "min" else [self.cabin]

    @property
    def end(self) -> date:
        return add_months(self.start, MONTHS_SHOWN)

    def url(self, **changes) -> str:
        """Link to this search with some fields changed (None removes a field)."""
        state = {
            "port": self.ports, "region": self.regions, "nights": self.nights, "cabin": self.cabin,
            "start": self.start.strftime("%Y-%m"), "day": self.day.isoformat() if self.day else None,
            "sort": self.sort,
        }
        state.update(changes)
        pairs = [("q", "1")]
        for k, v in state.items():
            if v is None:
                continue
            for item in v if isinstance(v, list) else [v]:
                pairs.append((k, item))
        return "/?" + urlencode(pairs)


@dataclass
class Offer:
    source: str
    listing_id: int
    price: float
    url: str

    @property
    def label(self) -> str:
        return source_label(self.source)


@dataclass
class Result:
    sailing: Sailing
    offers: list[Offer]  # cheapest first
    per_night: float
    score: float
    low: float
    high: float
    starred: bool
    vs_typical: float = 0.0

    @property
    def best(self) -> Offer:
        return self.offers[0]

    @property
    def range_pos(self) -> float:
        """Where today's price sits between the lowest and highest seen, 0-100."""
        if self.high <= self.low:
            return 0.0
        return max(0.0, min(100.0, (self.best.price - self.low) / (self.high - self.low) * 100))


def offers_for(sailing: Sailing, cabins: list[str] | None) -> tuple[list[Offer], dict]:
    sp = collect_prices(sailing, cabins)
    if sp is None:
        return [], {}
    by_source = {l.source: l for l in sailing.listings}
    offers = sorted(
        (Offer(src, by_source[src].id, p.price, p.url) for src, p in sp.current.items()),
        key=lambda o: o.price,
    )
    return offers, sp.daily_min


def build_results(session: Session, p: SearchParams) -> list[Result]:
    today = date.today()
    q = (
        select(Sailing)
        .where(Sailing.depart_date >= max(p.start, today), Sailing.depart_date < p.end)
        .options(
            selectinload(Sailing.listings).selectinload(SourceListing.snapshots),
            selectinload(Sailing.embark_port),
            selectinload(Sailing.region),
        )
    )
    deal_day = session.scalar(select(Deal.computed_on).order_by(Deal.computed_on.desc()).limit(1))
    scores = dict(session.execute(select(Deal.sailing_id, Deal.score).where(Deal.computed_on == deal_day)).all())
    starred = set(session.scalars(select(StarredSailing.sailing_id)))

    results = []
    for s in session.scalars(q):
        if p.ports and (not s.embark_port or s.embark_port.code not in p.ports):
            continue
        if p.regions and (not s.region or s.region.code not in p.regions):
            continue
        if p.nights and _band(s.nights) not in p.nights:
            continue
        offers, daily = offers_for(s, p.cabins)
        if not offers:
            continue
        hist = list(daily.values()) or [offers[0].price]
        results.append(
            Result(s, offers, offers[0].price / max(s.nights, 1), scores.get(s.id, 0.0), min(hist), max(hist), s.id in starred)
        )

    # "比平常便宜 X%": against the median per-night price of similar sailings in this view
    groups: dict[tuple, list[float]] = {}
    for r in results:
        groups.setdefault((r.sailing.region_id, _band(r.sailing.nights)), []).append(r.per_night)
    for r in results:
        peers = groups[(r.sailing.region_id, _band(r.sailing.nights))]
        if len(peers) < 3:
            peers = [x.per_night for x in results if _band(x.sailing.nights) == _band(r.sailing.nights)]
        typical = median(peers)
        r.vs_typical = 1 - r.per_night / typical if typical else 0.0
    return results


def ranked(results: list[Result], p: SearchParams) -> list[Result]:
    items = [r for r in results if r.sailing.depart_date == p.day] if p.day else results
    key = {
        "score": lambda r: (-r.score, r.per_night),
        "pn": lambda r: r.per_night,
        "date": lambda r: (r.sailing.depart_date, r.per_night),
    }[p.sort]
    return sorted(items, key=key)[: None if p.day else MAX_RESULTS]


@dataclass
class DayCell:
    day: date
    per_night: float | None = None
    level: int = 0  # 0 cheapest quarter .. 3 priciest
    best: bool = False


def build_calendar(results: list[Result], p: SearchParams) -> list[dict]:
    cheapest: dict[date, float] = {}
    for r in results:
        d = r.sailing.depart_date
        cheapest[d] = min(cheapest.get(d, r.per_night), r.per_night)
    ordered = sorted(cheapest.values())
    lowest = ordered[0] if ordered else None

    def level(v: float) -> int:
        rank = ordered.index(v) / max(len(ordered) - 1, 1)
        return 0 if rank < 0.25 else 1 if rank < 0.5 else 2 if rank < 0.75 else 3

    months = []
    for i in range(MONTHS_SHOWN):
        first = add_months(p.start, i)
        weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(first.year, first.month)
        cells = []
        for week in weeks:
            row = []
            for d in week:
                if d.month != first.month:
                    row.append(None)
                elif d in cheapest:
                    row.append(DayCell(d, cheapest[d], level(cheapest[d]), cheapest[d] == lowest))
                else:
                    row.append(DayCell(d))
            cells.append(row)
        months.append({"first": first, "weeks": cells})
    return months


def default_port_codes(session: Session) -> list[str]:
    return list(session.scalars(select(Port.code).where(Port.is_default_asia).order_by(Port.id)))


def save_as_watch(session: Session, p: SearchParams) -> Watch:
    ports = session.scalars(select(Port).where(Port.code.in_(p.ports))).all() if p.ports else []
    regions = session.scalars(select(Region).where(Region.code.in_(p.regions))).all() if p.regions else []
    bands = [NIGHT_BANDS[n] for n in p.nights] if p.nights and len(p.nights) < len(NIGHT_BANDS) else []
    nights_min = min(b[1] for b in bands) if bands else None
    nights_max = None if not bands or any(b[2] is None for b in bands) else max(b[2] for b in bands)
    where = "／".join(x.label for x in ports[:3]) + ("…" if len(ports) > 3 else "") if ports else "任何港口"
    to = "、".join(r.name for r in regions) if regions else "各地"
    nights = "、".join(NIGHT_BANDS[n][0] for n in p.nights) if bands else "不限晚數"
    w = Watch(
        name=f"{where} 出發 → {to}｜{nights}",
        embark_port_ids=[x.id for x in ports],
        region_ids=[r.id for r in regions],
        cabin_types=p.cabins or [],
        date_from=date.today(),
        nights_min=nights_min,
        nights_max=nights_max,
    )
    session.add(w)
    return w


def toggle_star(session: Session, sailing_id: int) -> bool:
    row = session.scalar(select(StarredSailing).where(StarredSailing.sailing_id == sailing_id))
    if row:
        session.delete(row)
        return False
    sailing = session.get(Sailing, sailing_id)
    offers, _ = offers_for(sailing, None)
    session.add(
        StarredSailing(sailing_id=sailing_id, created_at=datetime.now(), price_at_star=offers[0].price if offers else None)
    )
    return True


def safe_booking_url(url: str) -> bool:
    return urlsplit(url or "").scheme in ("http", "https")


def _norm_url(url: str) -> str:
    parts = urlsplit(url.strip())
    return f"{parts.netloc.lower().removeprefix('www.')}{parts.path.rstrip('/')}"


def find_listing(session: Session, url: str) -> SourceListing | None:
    """Match a page the bookmarklet was clicked on to a listing we track."""
    if not url:
        return None
    listing = session.scalar(select(SourceListing).where(SourceListing.url == url))
    if listing:
        return listing
    target = _norm_url(url)
    candidates = session.scalars(select(SourceListing)).all()
    for l in candidates:
        if l.url and _norm_url(l.url) == target and urlsplit(l.url).path.strip("/"):
            return l
    for l in candidates:  # last resort: the site's own sailing id appears in the address
        if len(l.source_sailing_id) >= 5 and l.source_sailing_id in url:
            return l
    return None

