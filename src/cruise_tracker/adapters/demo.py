"""Sample Asia sailings (made-up prices) so the UI, scoring and digest can be
tried before the real adapters are finished. Never mixed into real data:
everything it produces is tagged source="demo_<site>"."""

import json
import random
from datetime import date, datetime, timedelta
from importlib import resources

from .base import RawPrice, RawSailing, SourceAdapter

SITE_HOME = {"vtg": "https://www.vacationstogo.com/", "cruisedirect": "https://www.cruisedirect.com/"}
CABINS = (("interior", 1.0), ("oceanview", 1.25), ("balcony", 1.6), ("suite", 3.0))


class DemoAdapter(SourceAdapter):
    name = "demo"

    async def fetch_asia(self) -> list[RawSailing]:
        data = json.loads(resources.files("cruise_tracker").joinpath("demo_data.json").read_text())
        today = date.today()
        out: list[RawSailing] = []
        for i, s in enumerate(data):
            rng = random.Random(i)
            # each template sails several times, a few weeks apart, at slightly different prices
            for k in range(s.get("repeat", 4)):
                depart = today + timedelta(days=s["days_out"] + k * s.get("every", 21) + rng.randint(-3, 3))
                factor = rng.uniform(0.82, 1.22)
                for back, price in zip(range(len(s["history"]) - 1, -1, -1), s["history"]):
                    for src, site_factor in s.get("sources", {"vtg": 1.0}).items():
                        out.append(
                            RawSailing(
                                source=f"demo_{src}",
                                source_sailing_id=f"{src}-{i}-{k}",
                                cruise_line=s["line"],
                                ship=s["ship"],
                                depart_date=depart,
                                nights=s["nights"],
                                embark=s["embark"],
                                disembark=s.get("disembark", ""),
                                ports_of_call=s.get("ports", []),
                                url=f"{SITE_HOME[src]}#demo-{i}-{k}",
                                prices=[
                                    RawPrice(c, round(price * factor * mult * site_factor), brochure_price_pp=round(price * mult * 2.2))
                                    for c, mult in CABINS
                                ],
                                captured_at=datetime.combine(today - timedelta(days=back * 7), datetime.min.time()),
                            )
                        )
        return out
