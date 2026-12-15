"""Site recon: record what the cruise sites actually send, so the adapters can be finished.

Run it on any computer that can reach the sites (your PC, or the NAS):

    pip install playwright && playwright install chromium
    python scripts/recon.py            # opens a browser window

A Chromium window opens on Vacations To Go. Use the site like a person:
  1. search for Asia cruises (e.g. destination Asia / departure Keelung)
  2. open one result's detail page
  3. (VTG) log in and open the 90-Day Ticker
  4. go to CruiseDirect and repeat steps 1-2
Then come back to this terminal and press Enter.

No screen (a cloud VM such as Oracle Free Tier)? Use the automatic mode:

    python scripts/recon.py --auto

It opens each site's home page, follows the links that look like Asia
cruises (destination / port / search pages, then a few detail pages) with
polite 3-6 s pauses, and records the same things. No login is attempted.

Everything lands in recon_output/: every page's HTML + screenshot, and every
JSON response the pages loaded (that's where CruiseDirect's prices live).
Passwords typed into forms are NOT recorded (only responses are saved,
request bodies are not). Zip the folder and send it back / commit it.
"""

import argparse
import json
import os
import random
import re
import shutil
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

START = ["https://www.vacationstogo.com/", "https://www.cruisedirect.com/"]
OUT = Path("recon_output")
# never keep responses from login/account endpoints: they can carry session tokens
SKIP = re.compile(r"login|logon|signin|sign-in|auth|token|session|account|password", re.I)
# --auto: which links to follow
ASIA = re.compile(
    r"asia|japan|taiwan|keelung|kaohsiung|korea|busan|incheon|singapore|yokohama|tokyo|kobe|osaka|"
    r"fukuoka|okinawa|naha|hong.?kong|china|shanghai|southeast|far.?east|transpacific|"
    r"msc|disney|princess|star.?cruises|resorts.?world|ticker",
    re.I,
)
DETAIL = re.compile(r"detail|itinerary|sailing|voyage|cruise[-_/]?\d|[?&](id|cid|sid)=|/\d{5,}", re.I)
NOISE = re.compile(r"\.(pdf|jpe?g|png|gif|svg|zip)$|mailto:|tel:|javascript:|facebook|twitter|instagram|"
                   r"youtube|pinterest|privacy|terms|careers|blog|press|faq|contact|cookie", re.I)
BLOCKED = re.compile(r"access denied|just a moment|attention required|are you a robot|captcha|"
                     r"request unsuccessful|pardon our interruption|forbidden", re.I)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def slug(url: str) -> str:
    u = urlparse(url)
    return re.sub(r"[^A-Za-z0-9]+", "_", f"{u.netloc}{u.path}?{u.query}")[:150]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--headless", action="store_true", help="no window: just capture the start pages + robots.txt")
    ap.add_argument("--auto", action="store_true", help="no window: follow Asia links by itself (for a cloud VM)")
    ap.add_argument("--max-pages", type=int, default=25, help="--auto: pages per site (default 25)")
    ap.add_argument("--delay", type=float, default=3.0, help="--auto: min seconds between pages (default 3)")
    ap.add_argument("--start", action="append", help=argparse.SUPPRESS)  # testing only
    args = ap.parse_args()
    if args.auto:
        args.headless = True
    start = args.start or START
    OUT.mkdir(exist_ok=True)
    (OUT / "json").mkdir(exist_ok=True)
    (OUT / "pages").mkdir(exist_ok=True)
    index = []
    seen_pages = set()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=args.headless, executable_path=os.environ.get("CHROMIUM_PATH") or None)
        ctx = browser.new_context(locale="en-US", viewport={"width": 1366, "height": 900},
                                  **({"user_agent": UA} if args.headless else {}))

        def on_response(resp):
            ctype = resp.headers.get("content-type", "")
            if "json" not in ctype or SKIP.search(resp.url):
                return
            try:
                body = resp.json()
            except Exception:
                return
            name = f"{int(time.time() * 1000)}_{slug(resp.url)}.json"
            (OUT / "json" / name).write_text(json.dumps(body, indent=1, ensure_ascii=False), encoding="utf-8")
            index.append({"kind": "json", "url": resp.url, "method": resp.request.method, "file": name})

        def snapshot(page):
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            key = page.url
            if key in seen_pages:
                return
            seen_pages.add(key)
            name = f"{int(time.time() * 1000)}_{slug(page.url)}"
            (OUT / "pages" / f"{name}.html").write_text(page.content(), encoding="utf-8")
            page.screenshot(path=str(OUT / "pages" / f"{name}.png"), full_page=True)
            title = page.title()
            blocked = bool(BLOCKED.search(title)) or bool(BLOCKED.search(page.inner_text("body")[:2000] or ""))
            index.append({"kind": "page", "url": page.url, "file": name, "title": title, "blocked": blocked})
            print("captured", page.url, "  <-- 看起來被擋了" if blocked else "")

        ctx.on("response", on_response)
        ctx.on("page", lambda p: p.on("load", lambda: snapshot(p)))

        for site in start:
            try:
                robots = ctx.request.get(site.rstrip("/") + "/robots.txt")
                (OUT / f"robots_{slug(site)}.txt").write_text(robots.text(), encoding="utf-8")
            except Exception as e:
                print("robots.txt failed:", site, e)

        page = ctx.new_page()
        page.on("load", lambda: snapshot(page))
        if args.auto:
            for url in start:
                crawl(page, url, args.max_pages, args.delay, snapshot)
        else:
            for url in start:
                page.goto(url, wait_until="domcontentloaded")
                snapshot(page)
        if not args.headless:
            page.goto(start[0])
            print(
                "\n請在跳出的瀏覽器中操作：\n"
                "  1. Vacations To Go：搜尋亞洲航線（例如目的地 Asia、出發港 Keelung）\n"
                "  2. 點開其中一筆航次的詳細頁\n"
                "  3. 登入 VTG，打開 90-Day Ticker\n"
                "  4. 到 cruisedirect.com 重複 1、2\n"
            )
            input("全部做完後，回到這個視窗按 Enter（瀏覽器會自動關閉）... ")
        browser.close()

    (OUT / "index.json").write_text(json.dumps(index, indent=1, ensure_ascii=False), encoding="utf-8")
    archive = shutil.make_archive("recon_output", "zip", OUT)
    pages = [i for i in index if i["kind"] == "page"]
    blocked = [i for i in pages if i.get("blocked")]
    n_json = sum(i["kind"] == "json" for i in index)
    print(f"\n完成：{len(pages)} 個頁面、{n_json} 個 JSON 回應。")
    if pages and len(blocked) * 2 >= len(pages):
        print(f"注意：{len(blocked)}/{len(pages)} 頁看起來被網站擋下（機房 IP 常見），結果可能不能用。")
    print(f"請把這個檔案傳回來：{Path(archive).resolve()}")


def crawl(page, start: str, max_pages: int, delay: float, snapshot) -> None:
    """Breadth-first walk of one site: Asia-looking links first, then detail pages."""
    host = urlparse(start).netloc
    queue, seen, visited = [(0, start)], {start}, 0
    details = 0
    while queue and visited < max_pages:
        queue.sort(key=lambda t: t[0])
        _, url = queue.pop(0)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
        except Exception as e:
            print("failed", url, e)
            continue
        snapshot(page)
        visited += 1
        try:
            links = page.eval_on_selector_all(
                "a[href]", "els => els.map(a => [a.href, (a.innerText || '').trim().slice(0, 80)])")
        except Exception:
            links = []
        for href, text in links:
            href = href.split("#")[0]
            u = urlparse(href)
            if u.scheme not in ("http", "https") or u.netloc != host or href in seen:
                continue
            if SKIP.search(href) or NOISE.search(href):
                continue
            hay = f"{href} {text}"
            if DETAIL.search(href) and ASIA.search(hay) and details < 6:
                prio, details = 0, details + 1  # one sailing page of each kind is worth a lot
            elif ASIA.search(hay):
                prio = 1
            else:
                continue
            seen.add(href)
            queue.append((prio, href))
        time.sleep(delay + random.uniform(0, delay))


if __name__ == "__main__":
    main()
