#!/usr/bin/env python3
"""Download the public screenshot of each host that urlscan.io has captured.

A capture record gives a title. The screenshot shows what was on the page,
and that is what a classification should rest on. This script saves the
image of the newest capture of each host, so you can look at them one by one
without opening the suspect site.

Images go to evidence/raw/third-party-shots/, with an index that says which
capture each one came from. Copy into shots/ only the ones you cite in the
report, and say in the caption that the image is a third-party capture and
its date. The images come from urlscan.io, never from the suspect site.

Usage: fetch_captures.py --case cases/<case> [--hosts-file hosts.txt] [--max 80]

Without --hosts-file, the hosts of triage.tsv that are in the case or still
undecided are used.
"""
import argparse
import os
import re
import time
import urllib.error
import urllib.request

from common import UA, RunLog, no_network, now_local, read_lines, read_tsv, write_tsv

ID = re.compile(r"^[0-9a-f-]{20,40}$")
PNG = b"\x89PNG\r\n\x1a\n"


def fetch(scan_id, path):
    req = urllib.request.Request(f"https://urlscan.io/screenshots/{scan_id}.png", headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read(6_000_000)
    except urllib.error.HTTPError as e:
        return f"http {e.code}"
    except OSError:
        return "http 0"
    if not data.startswith(PNG):
        return "not an image"
    with open(path, "wb") as f:
        f.write(data)
    return "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--hosts-file")
    ap.add_argument("--max", type=int, default=80)
    a = ap.parse_args()
    with RunLog("fetch_captures.py", os.path.abspath(a.case)) as log:
        raw = os.path.join(a.case, "evidence", "raw")
        scans = {r["host"]: r for r in read_tsv(os.path.join(raw, "urlscan-hosts.tsv"))[1]}
        if a.hosts_file:
            wanted = [h.lower() for h in read_lines(a.hosts_file)]
        else:
            wanted = [r["host"] for r in read_tsv(os.path.join(a.case, "triage.tsv"))[1] if r["decision"] in ("case", "")]
        wanted = [h for h in wanted if h in scans][:a.max]
        out_dir = os.path.join(raw, "third-party-shots")
        os.makedirs(out_dir, exist_ok=True)
        rows = []
        for h in wanted:
            s = scans[h]
            name = re.sub(r"[^a-z0-9.-]", "_", h) + ".png"
            status = fetch(s["id"], os.path.join(out_dir, name)) if ID.match(s["id"]) else "bad id"
            rows.append((h, s["id"], s["time"], s["title"], name if status == "ok" else "", status))
            time.sleep(1)
        if rows and all(r[5] == "http 0" for r in rows):
            log.stats(wanted=len(wanted), saved=0, failed=len(rows))
            no_network("fetch_captures.py")
        index = os.path.join(raw, "third-party-shots.tsv")
        write_tsv(index, ["host", "scan_id", "scan_time", "scan_title", "file", "status"], rows,
                  {"fetched_at": now_local(), "source": "urlscan.io public screenshots"})
        saved = sum(r[5] == "ok" for r in rows)
        log.stats(wanted=len(wanted), saved=saved, failed=len(rows) - saved)
        log.wrote(index)
        print(f"{saved} of {len(wanted)} screenshots saved to {out_dir}")


if __name__ == "__main__":
    main()
