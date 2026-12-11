#!/usr/bin/env python3
"""Look at a suspect page without touching it: one page view, one screenshot.

For each host, a fresh headless browser context loads https://<host>/ once,
waits for the page to settle, and saves the title, the final address and a
screenshot. Nothing is clicked, typed or submitted. Downloads are refused,
dialogs are dismissed, pop-up windows are closed, and the context is thrown
away after each host, so nothing carries from one page to the next.

What this does and does not protect: the page's own scripts run inside the
browser on this machine, as they would if a person opened the page. The
browser sandbox contains them, and no credential or stored session exists in
the fresh context. It is still a decision to take on purpose. Run it when the
analyst asked for pages to be looked at, or in an environment set aside for
it. A block page from a proxy, a provider or the browser is saved as what it
is: evidence that the page is blocked there.

This is the way to see a page that no public service has captured. A host
seen here can be reviewed as an image (reviewed_via "capture").

Needs Playwright in the environment: pip install playwright && playwright install chromium

Usage: capture.py --case cases/<case> --hosts-file hosts-to-see.txt [--max 40] [--timeout 20]
"""
import argparse
import os
import re
import sys

from common import RunLog, doh, no_network, now_local, read_lines, read_tsv, write_tsv

BLOCK = re.compile(r"suspected phishing|security risk|access denied|blocked|deceptive site|attention required", re.I)


def see(browser, host, shot_path, timeout):
    # The default browser identity is kept: a page that hides from scanners
    # would show a person something else than it shows this capture.
    ctx = browser.new_context(accept_downloads=False, service_workers="block", viewport={"width": 1280, "height": 900},
                              java_script_enabled=True)
    ctx.on("page", lambda p: p.close() if len(ctx.pages) > 1 else None)
    page = ctx.new_page()
    page.on("dialog", lambda d: d.dismiss())
    status, note = "", ""
    try:
        resp = page.goto(f"https://{host}/", wait_until="load", timeout=timeout * 1000)
        status = str(resp.status) if resp else ""
        page.wait_for_timeout(2500)
    except Exception as e:  # a page that fails to load is a result, not a crash
        note = type(e).__name__ + ": " + str(e).split("\n")[0][:120]
    title, final, shot = "", "", ""
    loaded = bool(status) or (page.url.startswith("http") and not note)
    if loaded:
        # only a page that answered is worth an image: a blank tab is not evidence of anything
        try:
            title, final = page.title()[:160], page.url
            page.screenshot(path=shot_path)
            shot = os.path.basename(shot_path)
        except Exception as e:
            note = note or type(e).__name__
    ctx.close()
    if shot and BLOCK.search(title):
        note = (note + " " if note else "") + "looks like a block or warning page"
    return status, final, title, shot, note


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--hosts-file", required=True)
    ap.add_argument("--max", type=int, default=40)
    ap.add_argument("--timeout", type=int, default=20)
    a = ap.parse_args()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("capture.py needs Playwright: pip install playwright && playwright install chromium")
    with RunLog("capture.py", os.path.abspath(a.case)) as log:
        hosts = [h.lower() for h in read_lines(a.hosts_file)][:a.max]
        for h in hosts:
            if not re.match(r"^[a-z0-9.-]+$", h):
                sys.exit(f"not a host name: {h}")
        shots = os.path.join(a.case, "shots")
        os.makedirs(shots, exist_ok=True)
        rows = []
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for h in hosts:
                at = now_local()
                status, final, title, shot, note = see(browser, h, os.path.join(shots, h + ".png"), a.timeout)
                rows.append((h, at, status, final, title, "shots/" + shot if shot else "", note))
            browser.close()
        log.stats(hosts=len(rows), captured=sum(bool(r[5]) for r in rows), blocked=sum("block" in r[6] for r in rows),
                  failed=sum(not r[5] for r in rows))
        # Every page failing can mean dead hosts or a machine without network.
        # One lookup of a name that always exists tells the two apart.
        if rows and all(not r[5] for r in rows) and doh("example.com")[0] == "FAIL":
            no_network("capture.py")
        path = os.path.join(a.case, "evidence", "raw", "capture.tsv")
        cols = ["host", "captured_at", "http", "final_url", "title", "shot", "note"]
        # captures add up across runs: a second batch must not erase the first
        kept = {r["host"]: [r[c] for c in cols] for r in read_tsv(path)[1]} if os.path.exists(path) else {}
        kept.update({r[0]: list(r) for r in rows})
        write_tsv(path, cols, [kept[h] for h in sorted(kept)],
                  {"method": "one page view per host in a fresh headless browser context, no interaction"})
        log.wrote(path)
        print(f"{sum(bool(r[5]) for r in rows)} of {len(rows)} pages captured into {shots}")


if __name__ == "__main__":
    main()
