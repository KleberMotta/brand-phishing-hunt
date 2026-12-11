#!/usr/bin/env python3
"""Read a case's run log as a timeline, and point at what left the method.

The first part lists every run and every note in order: when, how long, with
which brand configuration, what it wrote and its key numbers. The second part
lists flags: facts about the execution that a reviewer should look at, such
as a check that is older than the host list, a search repeated with a changed
brand.json, a run without network, a host of the case without a check, or a
confirmed host that nobody looked at as an image.

The log only sees the workspace scripts. Commands typed by hand and helper
scripts kept elsewhere are not here. When a note carries a session id, that
conversation is where to look for them.

Usage: timeline.py --case cases/<case> [--json]
"""
import argparse
import json
import os
import sys
from datetime import datetime

from common import read_tsv, registrable

KEY_STATS = {
    "permute.py": ("domains", "free_hosting"), "resolve.py": ("names", "address", "nxdomain", "fail"),
    "probe.py": ("hosts", "answered_https", "lookup_failed", "phishing_warning"),
    "urlscan_search.py": ("queries", "failed", "cut", "hosts", "without_public_scan", "unknown"),
    "crtsh.py": ("patterns", "answered", "names", "names_in_window"), "rdap.py": ("domains", "with_date", "rate_limited", "on_hold"),
    "seed_case.py": ("candidates", "new_candidates", "undecided", "added_to_case"), "triage.py": ("decision", "reason", "changed", "undecided"),
    "fetch_captures.py": ("wanted", "saved", "failed"), "capture.py": ("hosts", "captured", "blocked", "failed"),
    "suggest_words.py": ("suggested",), "build.py": ("hosts", "confirmed", "confirmed_on", "warnings"), "check.py": ("ok", "problems"),
}


def load(case):
    path = os.path.join(case, "runs.jsonl")
    if not os.path.exists(path):
        sys.exit(f"{path} does not exist: no workspace script has logged a run for this case")
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                out.append(json.loads(line))
    return out


def flags(case, runs):
    out = []
    only = [r for r in runs if r.get("kind") == "run"]
    notes = [r for r in runs if r.get("kind") == "note"]

    def last(script, pred=lambda r: True):
        m = [r for r in only if r["script"] == script and r.get("exit") == 0 and pred(r)]
        return m[-1] if m else None

    for r in only:
        if r.get("exit"):
            out.append(f'{r["script"]} at {r["started_at"][11:19]} ended with an error: {r.get("error", "exit " + str(r["exit"]))[:140]}')
    # the same search repeated, and whether the brand configuration changed in between
    for script in ("urlscan_search.py", "permute.py", "crtsh.py", "probe.py", "rdap.py"):
        same = [r for r in only if r["script"] == script and r.get("exit") == 0 and "--exact" not in r.get("args", [])]
        by_out = {}
        for r in same:
            by_out.setdefault(tuple(o["file"] for o in r.get("outputs", [])), []).append(r)
        for files, rs in by_out.items():
            if len(rs) > 1 and files:
                shas = [r.get("brand_sha", "") for r in rs]
                changed = len(set(shas)) > 1
                out.append(f'{script} wrote {files[0]} {len(rs)} times' + (", with brand.json changed between runs" if changed else "") + ": only the last output is on disk")
    seed, check = last("seed_case.py"), last("probe.py", lambda r: any(o["file"].endswith("check.tsv") for o in r.get("outputs", [])))
    if not seed:
        out.append("seed_case.py never ran: the host list was not built from the search output by the workspace, and there may be no triage of what was left out")
    if not os.path.exists(os.path.join(case, "triage.tsv")):
        out.append("triage.tsv does not exist: nothing records which candidates were left out and why")
    else:
        rows = read_tsv(os.path.join(case, "triage.tsv"))[1]
        und = sum(1 for r in rows if not r["decision"])
        if und:
            out.append(f"{und} candidates in triage.tsv have no decision")
    if not check:
        out.append("probe.py never wrote check.tsv: the hosts of the case have no availability check")
    else:
        later = [r for r in only if r["script"] in ("seed_case.py", "triage.py") and r["started_at"] > check["started_at"] and r.get("stats", {}).get("added_to_case")]
        if later:
            out.append(f'hosts were added to the case at {later[-1]["started_at"][11:19]}, after the last check.tsv ({check["started_at"][11:19]}): run probe.py again over the whole list')
    cpath = os.path.join(case, "case.json")
    rdap = last("rdap.py")
    if rdap and seed and any(r["script"] == "seed_case.py" and r["started_at"] > rdap["started_at"] and r.get("stats", {}).get("added_to_case") for r in only):
        out.append(f'rdap.py last ran at {rdap["started_at"][11:19]}, before hosts were added to the case: run it again over the final list')
    if os.path.exists(cpath):
        cj = json.load(open(cpath, encoding="utf-8"))
        hosts = cj.get("hosts", [])
        rpath = os.path.join(case, "evidence", "raw", "rdap.tsv")
        asked = {r["domain"] for r in read_tsv(rpath)[1]} if os.path.exists(rpath) else set()
        doms = {registrable(h["host"], cj.get("extra_public_suffixes", []), cj.get("free_hosting", [])) for h in hosts} - {""}
        if doms - asked:
            out.append(f"{len(doms - asked)} registrable domains of the case are not in rdap.tsv, for example {sorted(doms - asked)[0]}")
        kpath = os.path.join(case, "evidence", "raw", "check.tsv")
        checked = {r["host"] for r in read_tsv(kpath)[1]} if os.path.exists(kpath) else set()
        miss = [h["host"] for h in hosts if h["host"].lower() not in checked]
        if miss:
            out.append(f"{len(miss)} hosts of the case are not in check.tsv, for example {miss[0]}")
        unseen = [h["host"] for h in hosts if h.get("group", 9) <= 3 and h.get("reviewed_via") not in ("browser", "capture", "third-party-image")]
        if unseen:
            out.append(f"{len(unseen)} confirmed hosts have no image-based review recorded (reviewed_via), for example {unseen[0]}")
    build = last("build.py")
    checks = [r for r in only if r["script"] == "check.py"]
    chk = checks[-1] if checks else None
    if build and (not chk or chk["started_at"] < build["started_at"]):
        out.append("the report was built after the last check.py run, or check.py never ran: the delivered page was not checked in a browser")
    if chk and not chk.get("stats", {}).get("ok", False):
        out.append("the last check.py run reported problems")
    us = last("urlscan_search.py", lambda r: "--exact" not in r.get("args", []))
    if us and us.get("stats", {}).get("cut"):
        out.append(f'{us["stats"]["cut"]} urlscan queries were cut: hosts may be missing from the candidates')
    if any(h for h in (json.load(open(cpath, encoding="utf-8")).get("hosts", []) if os.path.exists(cpath) else []) if h.get("highlight")) and not last("urlscan_search.py", lambda r: "--exact" in r.get("args", [])):
        out.append('hosts are marked as "no public scan" but urlscan_search.py --exact never ran')
    if not notes:
        out.append("no note was recorded: the reasons behind the brand setup, the triage and the borderline classifications are not in the log")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    runs = load(a.case)
    fl = flags(a.case, runs)
    if a.json:
        print(json.dumps({"entries": runs, "flags": fl}, ensure_ascii=False, indent=1))
        return
    prev, sha, session = None, None, ""
    print(f"Timeline of {os.path.abspath(a.case)}\n")
    for r in runs:
        t = datetime.fromisoformat(r["started_at"])
        gap = f"+{int((t - prev).total_seconds() // 60):>3}m" if prev else "     "
        prev = datetime.fromisoformat(r.get("ended_at", r["started_at"]))
        if r.get("kind") == "note":
            session = r.get("session") or session
            print(f'{t:%H:%M:%S} {gap}  NOTE [{r["note_kind"]}] {r["text"]}')
            continue
        stats = r.get("stats", {})
        keys = KEY_STATS.get(r["script"], tuple(stats)[:4])
        nums = ", ".join(f"{k}={stats[k]}" for k in keys if k in stats and stats[k] not in ("", None))
        outs = ", ".join(o["file"] + (f' ({o["rows"]} rows)' if o.get("rows") is not None else "") for o in r.get("outputs", []))
        mark = ""
        if r.get("brand_sha"):
            mark = "  [brand.json changed]" if sha and r["brand_sha"] != sha else ""
            sha = r["brand_sha"]
        status = "" if r.get("exit") == 0 else f'  FAILED: {r.get("error", "exit " + str(r.get("exit")))[:90]}'
        print(f'{t:%H:%M:%S} {gap}  {r["script"]:<20} {r.get("duration_s", 0):>6.1f}s  {nums}{mark}{status}')
        if outs:
            print(f'{"":>17}-> {outs}')
    total = (datetime.fromisoformat(runs[-1].get("ended_at", runs[-1]["started_at"])) - datetime.fromisoformat(runs[0]["started_at"])).total_seconds()
    busy = sum(r.get("duration_s", 0) for r in runs)
    print(f"\n{len([r for r in runs if r.get('kind') == 'run'])} runs and {len([r for r in runs if r.get('kind') == 'note'])} note(s) over {total / 60:.0f} minutes, {busy / 60:.1f} of them inside scripts.")
    if session:
        print(f"Agent conversation: {session}")
    print("\nFlags" if fl else "\nNo flags.")
    for f in fl:
        print(f"- {f}")


if __name__ == "__main__":
    main()
