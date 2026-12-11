#!/usr/bin/env python3
"""Open a built report in a headless browser and check what a reader would hit.

Checks: no console error, no horizontal scroll at four widths, every evidence
window and every host drawer renders without "undefined" or an empty table,
filters and search agree with the data and keep the keyboard focus, every nav
item has a section and a name, and the page still works with the network
blocked (the radar falls back to 2D).

Needs Playwright: pip install playwright && playwright install chromium
Usage: check.py <report.html> [--shots dir]
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

from playwright.sync_api import sync_playwright

WIDTHS = [(1440, 900), (1280, 800), (1920, 1080), (390, 844)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("report")
    ap.add_argument("--shots")
    a = ap.parse_args()
    url = "file://" + os.path.abspath(a.report)
    t0, started = time.time(), datetime.now(timezone.utc).astimezone().replace(microsecond=0).isoformat()
    problems = []

    def bad(msg):
        problems.append(msg)
        print("FAIL", msg)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        for w, h in WIDTHS:
            page = browser.new_page(viewport={"width": w, "height": h})
            errors = []
            # A resource that fails to load because there is no network (the 3D
            # library on its CDN) is not a defect of the page: it falls back to 2D.
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "net::ERR_" not in m.text else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            if errors:
                bad(f"{w}px: console errors: {errors[:3]}")
            over = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            if over > 1:
                bad(f"{w}px: horizontal scroll of {over}px")
            if a.shots:
                os.makedirs(a.shots, exist_ok=True)
                page.screenshot(path=os.path.join(a.shots, f"page-{w}.png"), full_page=True)
            if w == 1440:
                n = page.evaluate("window.__report.data.length")
                mode = page.evaluate("window.__report.mode()")
                print(f"{n} hosts, radar in {mode}")
                # nav and sections agree
                miss = page.evaluate("[...document.querySelectorAll('#nav a')].filter(a=>!document.getElementById(a.getAttribute('href').slice(1))).map(a=>a.getAttribute('href'))")
                if miss:
                    bad(f"nav items without a section: {miss}")
                # every evidence window
                keys = page.evaluate("window.__report.ev")
                btn_keys = page.evaluate("[...new Set([...document.querySelectorAll('[data-ev]')].map(b=>b.getAttribute('data-ev')))]")
                for k in btn_keys:
                    if k not in keys:
                        bad(f"button opens a missing evidence window: {k}")
                for k in keys:
                    page.evaluate("k=>window.__report.openEv(k)", k)
                    txt = page.inner_text("#evd")
                    if "undefined" in txt or "[object" in txt or len(txt) < 40:
                        bad(f"evidence window '{k}' renders badly: {txt[:80]!r}")
                    if page.evaluate("[...document.querySelectorAll('#evd tbody')].some(t=>!t.children.length)"):
                        bad(f"evidence window '{k}' has an empty table")
                    page.evaluate("document.getElementById('evd').close()")
                print(f"{len(keys)} evidence windows opened")
                # every drawer
                hosts = page.evaluate("window.__report.data.map(d=>d.h)")
                for hname in hosts:
                    page.evaluate("h=>document.querySelector('#tb tr[data-open=\"'+h+'\"] .rowbtn').click()", hname)
                    txt = page.text_content("#drawer")  # text_content: the drawer may still be sliding in
                    if "undefined" in txt or "[object" in txt or hname not in txt:
                        bad(f"drawer of {hname} renders badly")
                page.keyboard.press("Escape")
                if page.evaluate("document.getElementById('drawer').classList.contains('show')"):
                    bad("Escape does not close the drawer")
                print(f"{len(hosts)} drawers opened")
                # filters and search, compared with what the data says
                total = page.evaluate("document.querySelectorAll('#tb tbody tr').length")
                want_on = page.evaluate("window.__report.data.filter(d=>d.st==='on').length")
                page.focus('[data-filters="table"] [data-f="on"]')
                page.keyboard.press("Enter")
                on = page.evaluate("document.querySelectorAll('#tb tbody tr').length")
                kept = page.evaluate("document.activeElement && document.activeElement.getAttribute('data-f')")
                page.click('[data-filters="table"] [data-f="clear"]')
                page.fill("#railq", hosts[0])
                found = page.evaluate("[...document.querySelectorAll('#tb tbody tr')].map(r=>r.getAttribute('data-open'))")
                page.fill("#railq", "")
                if total != len(hosts) or on != want_on or hosts[0] not in found:
                    bad(f"filters: {total} rows for {len(hosts)} hosts, {on} answering for {want_on} in the data, search for the first host returned {found[:3]}")
                if kept != "on":
                    bad("a filter chip loses the keyboard focus when it is toggled")
                print(f"filters: {total} rows, {on} answering, search finds the host, focus stays on the chip")
                # narrow width: rail items keep their names
                # keyboard: first row button opens the drawer with Enter
                page.focus("#tb .rowbtn")
                page.keyboard.press("Enter")
                if not page.evaluate("document.getElementById('drawer').classList.contains('show')"):
                    bad("Enter on a row button does not open the drawer")
                page.keyboard.press("Escape")
            if w == 390:
                unnamed = page.evaluate("[...document.querySelectorAll('#nav a')].filter(a=>!(a.textContent||'').trim()||!a.getAttribute('title')).length")
                if unnamed:
                    bad(f"390px: {unnamed} rail items without a name")
            page.close()
        # offline: nothing from the network
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx.route("**/*", lambda r: r.abort() if r.request.url.startswith("http") else r.continue_())
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        mode = page.evaluate("window.__report.mode()")
        rows = page.evaluate("document.querySelectorAll('#tb tbody tr').length")
        if errors or mode not in ("2d", "none") or not rows:
            bad(f"offline: mode {mode}, {rows} rows, errors {errors[:2]}")
        if mode == "2d":
            page.wait_for_timeout(1500)
            hint = page.inner_text("#hint")
            if page.evaluate("(function(){var b=document.querySelector('#ctl [data-c=mode]');return b&&!b.hidden;})()"):
                bad("offline: the page offers a 3D view that cannot load")
            print(f"offline hint: {hint[:60]}")
        print(f"offline: radar in {mode}, {rows} rows")
        browser.close()
    # the result goes to the case's run log, next to the build it checked
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(a.report)), "runs.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"kind": "run", "script": "check.py", "args": sys.argv[1:], "started_at": started,
                                "ended_at": datetime.now(timezone.utc).astimezone().replace(microsecond=0).isoformat(),
                                "duration_s": round(time.time() - t0, 1), "exit": 1 if problems else 0,
                                "stats": {"ok": not problems, "problems": len(problems)}, "outputs": []}, ensure_ascii=False) + "\n")
    except OSError:
        pass
    print("OK" if not problems else f"{len(problems)} problems")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
