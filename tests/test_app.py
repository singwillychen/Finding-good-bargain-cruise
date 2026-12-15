import asyncio

from fastapi.testclient import TestClient
from sqlalchemy import select

from cruise_tracker.adapters.demo import DemoAdapter
from cruise_tracker.ingest import Ingestor
from cruise_tracker.models import SourceListing, StarredSailing, Watch
from cruise_tracker.notify.digest import build_digest
from cruise_tracker.scoring import compute_deals


def load_demo(session):
    ing = Ingestor(session)
    for r in asyncio.run(DemoAdapter().fetch_asia()):
        ing.add(r)
    session.flush()
    deals = compute_deals(session)
    session.commit()
    return deals


def client():
    from cruise_tracker.web.app import create_app

    return TestClient(create_app())


def test_demo_end_to_end(session):
    deals = load_demo(session)
    assert len(deals) > 50

    text = build_digest(session)
    assert "本週郵輪特價" in text and "⭐" in text
    assert text.count("分\n") <= 5

    c = client()
    for path in ["/", "/deals", "/explore", "/watches", "/status", "/tools", f"/sailing/{deals[0].sailing_id}", "/deals?priority=true"]:
        resp = c.get(path)
        assert resp.status_code == 200, path
    assert "data-twd" in c.get("/").text
    assert c.get("/sailing/999999", follow_redirects=False).status_code == 302

    resp = c.post("/watches", data={"name": "基隆 5 晚內", "nights_max": "5", "cabin_types": ["interior"]}, follow_redirects=False)
    assert resp.status_code == 303
    assert "基隆 5 晚內" in c.get("/watches").text


def test_search_page_filters_and_calendar(session):
    load_demo(session)
    c = client()
    home = c.get("/").text
    assert "一句話搜尋" in home and 'class="day lv0' in home and "前往" in home

    # only Singapore departures: Keelung sailings disappear
    sg = c.get("/?q=1&port=singapore&nights=s&nights=m&nights=l&cabin=min").text
    assert "Disney Adventure" in sg and "MSC Bellissima" not in sg

    # nothing matches -> friendly empty state, not an error
    none = c.get("/?q=1&port=sydney&nights=s").text
    assert "沒有航次" in none

    # bad params fall back to defaults
    assert c.get("/?q=1&cabin=bogus&sort=bogus&start=nope&day=x").status_code == 200


def test_go_redirects_only_to_web_urls(session):
    load_demo(session)
    listing = session.scalars(select(SourceListing)).first()
    c = client()
    resp = c.get(f"/go/{listing.id}", follow_redirects=False)
    assert resp.status_code == 302 and resp.headers["location"] == listing.url

    listing.url = "javascript:alert(1)"
    session.commit()
    resp = c.get(f"/go/{listing.id}", follow_redirects=False)
    assert resp.headers["location"] == f"/sailing/{listing.sailing_id}"


def test_star_and_digest(session):
    load_demo(session)
    listing = session.scalars(select(SourceListing)).first()
    c = client()
    resp = c.post(f"/star/{listing.sailing_id}", data={"next": "https://evil.example/"}, follow_redirects=False)
    assert resp.headers["location"] == "/"  # no open redirect
    session.expire_all()
    assert session.scalar(select(StarredSailing)) is not None
    assert "你追蹤的航次" in build_digest(session)
    c.post(f"/star/{listing.sailing_id}", data={"next": "/"})
    session.expire_all()
    assert session.scalar(select(StarredSailing)) is None


def test_save_search_as_watch(session):
    load_demo(session)
    c = client()
    resp = c.post("/search/save", data={"q": "1", "port": ["keelung", "kaohsiung"], "region": ["japan"], "nights": ["s"], "cabin": "balcony"}, follow_redirects=False)
    assert resp.status_code == 303
    session.expire_all()
    w = session.scalars(select(Watch).order_by(Watch.id.desc())).first()
    assert w.nights_min == 1 and w.nights_max == 4 and w.cabin_types == ["balcony"] and len(w.embark_port_ids) == 2
    assert "基隆" in w.name and "日本" in w.name


def test_lookup_bookmarklet(session):
    load_demo(session)
    listing = session.scalars(select(SourceListing)).first()
    c = client()
    found = c.get("/lookup", params={"url": listing.url}).text
    assert listing.sailing.ship.name in found and "兩站價格" in found
    assert "尚未追蹤" in c.get("/lookup", params={"url": "https://www.vacationstogo.com/nothing"}).text
    assert "javascript:" in c.get("/tools").text
