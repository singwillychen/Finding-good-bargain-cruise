from datetime import date

from starlette.datastructures import QueryParams

from cruise_tracker.search import SearchParams, add_months, build_calendar, safe_booking_url


def test_add_months_wraps_year():
    assert add_months(date(2026, 11, 1), 3) == date(2027, 2, 1)
    assert add_months(date(2027, 1, 1), -1) == date(2026, 12, 1)


def test_params_defaults_and_round_trip():
    p = SearchParams.from_query(QueryParams(""), ["keelung"])
    assert p.ports == ["keelung"] and p.nights == ["s", "m", "l"] and p.cabin == "min" and p.cabins is None
    # a submitted form with no port ticked means "any port"
    q = SearchParams.from_query(QueryParams("q=1&nights=m&cabin=balcony"), ["keelung"])
    assert q.ports == [] and q.nights == ["m"] and q.cabins == ["balcony"]
    again = SearchParams.from_query(QueryParams(q.url(sort="pn").lstrip("/?")), ["keelung"])
    assert again.sort == "pn" and again.cabin == "balcony" and again.nights == ["m"]


def test_start_never_before_this_month():
    p = SearchParams.from_query(QueryParams("start=2001-01"), [])
    assert p.start == date.today().replace(day=1)


def test_calendar_levels_and_best_day():
    class R:
        def __init__(self, d, pn):
            self.sailing = type("S", (), {"depart_date": d})()
            self.per_night = pn

    start = date.today().replace(day=1)
    p = SearchParams([], [], ["s"], start=start)
    days = [add_months(start, 1).replace(day=d) for d in (3, 10, 17, 24)]
    months = build_calendar([R(d, pn) for d, pn in zip(days, (50, 80, 120, 200))], p)
    cells = {c.day: c for m in months for w in m["weeks"] for c in w if c and c.per_night}
    assert [cells[d].level for d in days] == [0, 1, 2, 3]
    assert cells[days[0]].best and not cells[days[3]].best
    assert len(months) == 3


def test_safe_booking_url():
    assert safe_booking_url("https://www.cruisedirect.com/x")
    assert not safe_booking_url("javascript:alert(1)")
    assert not safe_booking_url("")
