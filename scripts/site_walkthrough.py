#!/usr/bin/env python3
"""Use-case walk-through of a built site in headless Chrome (review round 2).

Three readers, each with tasks that were dead ends before round 2:

* an analyst writing Monday's brief (brief, permalinks, a shareable filtered view,
  keyboard access to the timeline);
* a business-development associate asking what happened to two assets in six months
  (search by brand name, entity pages, CSV export);
* a professor following one number from the page to the data file to the source
  (the four counts of a drug-reaction pair and the queries that reproduce them, and
  the reasoning behind one event's label).

Every task is timed and must succeed; the script exits 1 otherwise. It only reads the
site (no data source is contacted; the openFDA links are checked for their form, not
followed). Needs ``pip install playwright`` and a Chrome/Chromium binary::

    python scripts/site_walkthrough.py http://127.0.0.1:8000/ --out build/walkthrough
    python scripts/site_walkthrough.py https://emmazhao422.github.io/pharma-event-radar/

This is not part of the test suite (CI has no browser); run it after front-end changes.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import time
from pathlib import Path
from typing import Any


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("url")
    ap.add_argument("--out", type=Path, default=None, help="folder for screenshots and walkthrough.json")
    ap.add_argument("--channel", default="chrome")
    args = ap.parse_args()
    from playwright.sync_api import sync_playwright  # imported late: optional dependency

    base = args.url if args.url.endswith("/") else args.url + "/"
    log: list[dict[str, Any]] = []
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)

    def note(persona: str, task: str, t0: float, ok: bool, detail: str) -> None:
        log.append({"persona": persona, "task": task, "seconds": round(time.time() - t0, 2), "ok": bool(ok),
                    "detail": detail})
        print(("ok   " if ok else "FAIL ") + f"[{persona}] {task} ({log[-1]['seconds']} s): {detail[:300]}")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel, headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        pg = ctx.new_page()
        problems: list[str] = []
        pg.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: problems.append(f"page error: {e}"))
        pg.on("response", lambda r: problems.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)

        def go(fragment: str) -> None:
            pg.goto(base + fragment, wait_until="networkidle")
            pg.wait_for_timeout(120)

        meta = json.loads(ctx.request.get(base + "data/meta.json").text())
        events = json.loads(ctx.request.get(base + "data/events.json").text())["events"]
        last = meta["date_range"][1]

        # ------------------------------------------------------------ analyst
        t = time.time()
        go("")
        lead = pg.locator(".lead-story h2").inner_text()
        note("analyst", "open the site and read this week's lead", t, bool(lead), lead)

        t = time.time()
        go("#brief")
        n_items = pg.locator(".brief-item").count()
        links = pg.locator(".brief-item h3 a[href^='#event/']").count()
        note("analyst", "every brief item links to its record", t, n_items == 0 or links == n_items,
             f"{n_items} items, {links} record links")

        t = time.time()
        ok, detail = True, "no brief item this week"
        if links:
            title = pg.locator(".brief-item h3 a").first.inner_text()
            pg.locator(".brief-item h3 a").first.click()
            pg.wait_for_timeout(150)
            h1 = pg.locator("h1").first.inner_text()
            deep = pg.url
            pg2 = ctx.new_page()  # a colleague opens the pasted link cold
            pg2.goto(deep, wait_until="networkidle")
            h1b = pg2.locator("h1").first.inner_text()
            explained = "This step decided this item" in pg2.locator("#app").inner_text()
            pg2.close()
            ok, detail = (h1 == title == h1b and explained), f"{deep} -> '{h1b[:60]}', classification explained: {explained}"
        note("analyst", "a link to one story opens the same story for someone else", t, ok, detail)

        t = time.time()
        go("brief/latest.html")
        fam = pg.evaluate("getComputedStyle(document.querySelector('h1')).fontFamily")
        back = pg.locator("a[href='../#briefing']").count()
        caveats = pg.locator(".callout li").count()
        perma = pg.locator(".brief-item a[href^='../#event/']").count()
        if args.out:
            pg.screenshot(path=str(args.out / "brief_page.png"), full_page=True)
        note("analyst", "the printable brief is in the site's design, with its caveats and links back", t,
             "Archivo" in fam and back >= 1 and caveats >= 3 and perma == n_items,
             f"heading font {fam.split(',')[0]}, links back {back}, caveat lines {caveats}, record links {perma}")

        t = time.time()
        go("#stream")
        pg.fill("#f-from", meta["date_range"][1][:8] + "01")
        pg.wait_for_timeout(200)
        count_a = pg.locator("#count span").first.inner_text()
        shared = pg.url
        pg2 = ctx.new_page()
        pg2.goto(shared, wait_until="networkidle")
        count_b = pg2.locator("#count span").first.inner_text()
        from_b = pg2.input_value("#f-from")
        pg2.close()
        note("analyst", "a filtered view of the stream can be bookmarked and sent", t,
             "from=" in shared and count_a == count_b and bool(from_b), f"{shared} -> {count_b}")

        t = time.time()
        go("#briefing")
        pg.keyboard.press("Tab")
        for _ in range(80):  # tab until the timeline is reached, as a keyboard user would
            if pg.evaluate("document.activeElement && document.activeElement.classList.contains('hit')"):
                break
            pg.keyboard.press("Tab")
        on_strip = pg.evaluate("document.activeElement && document.activeElement.classList.contains('hit')")
        label0 = pg.evaluate("document.activeElement.getAttribute('aria-label') || ''") if on_strip else ""
        pg.keyboard.press("ArrowLeft")
        pg.keyboard.press("ArrowLeft")
        label2 = pg.evaluate("document.activeElement.getAttribute('aria-label') || ''")
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(200)
        frm, to = pg.input_value("#f-from"), pg.input_value("#f-to")
        still = pg.evaluate("document.activeElement && document.activeElement.classList.contains('hit')")
        pressed = pg.evaluate("document.activeElement.getAttribute('aria-pressed')") if still else None
        tip = pg.locator("#tip").is_visible()
        note("analyst", "the timeline works from the keyboard (Tab, arrows, Enter)", t,
             bool(on_strip and label0 != label2 and frm and to and still and pressed == "true"),
             f"focused '{label2[:60]}', filter {frm}..{to}, focus kept: {still}, tooltip on focus: {tip}")

        # ------------------------------------------------------------ BD associate
        def six_months_ago() -> str:
            y, m, d = (int(x) for x in last.split("-"))
            m -= 6
            if m <= 0:
                y, m = y - 1, m + 12
            return f"{y:04d}-{m:02d}-{min(d, 28):02d}"

        drugs = [e for e in meta["entities"] if e["type"] == "drug"]
        with_brand = next((d for d in drugs if d.get("brands")
                           and any(any(x["id"] == d["id"] for x in ev["entities"]) for ev in events)), None)
        for target in [d for d in (with_brand, next((d for d in drugs if d["id"] == "cagrisema"), None)) if d]:
            t = time.time()
            go("#entity/" + target["id"])
            h1 = pg.locator("h1").first.inner_text()
            n_rows = pg.locator("#app .stream .ev").count()
            expect = sum(1 for ev in events if ev["is_canonical"] and ev["date"] >= six_months_ago()
                         and any(x["id"] == target["id"] for x in ev["entities"]))
            with pg.expect_download() as dl:
                pg.locator("#ent-csv").click()
            rows = list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text("utf-8-sig"))))
            cols_ok = {"date", "type", "title", "url", "event_id", "record_on_site"} <= set(rows[0]) if rows else True
            note("bd", f"what happened to {target['name']} in the last six months: page and CSV", t,
                 h1.lower() == target["name"].lower() and len(rows) == n_rows and cols_ok and abs(n_rows - expect) <= 2,
                 f"{n_rows} stories on the page, {len(rows)} CSV rows ({dl.value.suggested_filename}), "
                 f"about {expect} expected from events.json")
        if with_brand:
            t = time.time()
            brand = with_brand["brands"][0]
            go("#stream?q=" + brand)
            n_brand = int(pg.locator("#count b").first.inner_text().replace(",", ""))
            page_link = pg.locator(f"#count .pages a[href='#entity/{with_brand['id']}']").count()
            literal = sum(1 for ev in events if ev["is_canonical"] and brand.lower() in (ev["title"] + " " + (ev.get("summary") or "")).lower())
            note("bd", f"searching the brand name '{brand}' finds the items that use it and offers the drug's page", t,
                 n_brand == literal and n_brand > 0 and page_link == 1,
                 f"{n_brand} stories name '{brand}' as written ({literal} by an independent count); the drug's page, "
                 f"which lists items under any of its names, is offered: {page_link}")
            t = time.time()
            pg.fill("#quick-q", brand)
            pg.keyboard.press("Enter")
            pg.wait_for_timeout(200)
            note("bd", "the search box in the header goes straight to the drug's page", t,
                 pg.url.endswith("#entity/" + with_brand["id"]), pg.url)
        t = time.time()
        go("#stream?q=lilly+pill")
        n_two = int(pg.locator("#count b").first.inner_text().replace(",", ""))
        with pg.expect_download() as dl:
            pg.locator("#count button[data-act='csv']").click()
        rows = list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text("utf-8-sig"))))
        note("bd", "two words that are not adjacent still match; the filtered list exports", t,
             n_two > 0 and len(rows) == n_two, f"'lilly pill': {n_two} stories, {len(rows)} CSV rows")

        # ------------------------------------------------------------ professor
        sig = json.loads(ctx.request.get(base + "data/signals.json").text())
        pair = next((p for p in sig.get("pairs", []) if p.get("on_watchlist") and p.get("signal")), None)
        if pair:
            t = time.time()
            go("#signals")
            pg.fill("#s-q", pair["reaction"].lower())
            pg.wait_for_timeout(250)
            pg.locator(f"#s-table a[href='#signal/{pair['drug']}/{pair['reaction'].replace(' ', '%20')}']").first.click()
            pg.wait_for_timeout(250)
            text = pg.locator("#app").inner_text()
            shown = all(f"{int(pair[k]):,}" in text for k in ("a", "n_drug", "n_reaction", "n_total"))
            mismatches = pg.locator("#app .miss").count()
            queries = pg.locator("#app a[href^='https://api.fda.gov/drug/event.json?search=']").all()
            hrefs = [q.get_attribute("href") or "" for q in queries]
            q_ok = len(hrefs) == 4 and all("limit=1" in h and "api_key" not in h for h in hrefs)
            files = pg.locator("#app a[href='data/signals.json']").count()
            if args.out:
                pg.screenshot(path=str(args.out / "signal_pair.png"), full_page=True)
            note("professor", "one ratio: the four counts, the arithmetic, the data file and the source queries", t,
                 shown and mismatches == 0 and (q_ok or meta.get("demo")) and files == 1,
                 f"{pair['drug']} / {pair['reaction']}: counts shown {shown}, recomputed values that differ from the "
                 f"table {mismatches}, openFDA query links {len(hrefs)}, link to signals.json {files}")
        t = time.time()
        ruled = next((ev for ev in events if ev["type_method"] == "rules" and ev["is_canonical"]), None)
        if ruled:
            go("#event/" + ruled["id"])
            text = pg.locator("#app").inner_text()
            rule = next(iter(ruled["rule_votes"]))
            note("professor", "why one event got its label: the step that decided, the rule and its pattern", t,
                 "This step decided this item" in text and rule in text and "matches" in text and ruled["raw_uid"] in text,
                 f"event {ruled['id']}: rule '{rule}' shown with its pattern; raw record id shown: {ruled['raw_uid'] in text}")
        if args.out:
            go("#entity/" + (with_brand or drugs[0])["id"])
            pg.screenshot(path=str(args.out / "entity_page.png"), full_page=True)
            (args.out / "walkthrough.json").write_text(json.dumps(log, indent=1), "utf-8")
        browser.close()

    failed = [x for x in log if not x["ok"]]
    print(f"\n{len(log) - len(failed)} of {len(log)} tasks succeeded in {sum(x['seconds'] for x in log):.1f} s; "
          f"console/network problems: {len(problems)}")
    for p in problems[:10]:
        print("  problem:", p)
    return 1 if failed or problems else 0


if __name__ == "__main__":
    sys.exit(main())
