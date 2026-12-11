#!/usr/bin/env python3
"""Decide which candidates enter the case, in bulk and with a reason.

Every candidate in triage.tsv ends as "case" or as "out" with one of the
fixed reasons below. The fixed keys are what lets the report count how many
were left out and why, with no number typed by hand.

Reasons for "out":
  official           belongs to the brand, including defensive registrations
  other-brand        the page or the name is about another brand
  other-country      targets another country or language
  legit-third-party  partner, reseller, tool or article that only mentions the brand
  study-or-demo      a study, portfolio or security demonstration copy
  parked             for sale, parked or a registrar placeholder
  no-site            empty template or default page of a hosting platform
  stale              too old for the window of the case
  not-checkable      could not be looked up or reached
  over-cap           left out only because the case has a size limit
  duplicate          same site as another host already decided
  other              anything else, explained in the note

Usage:
  triage.py status --case cases/<case>
  triage.py decide --case cases/<case> --decision out --reason parked --regex '\\.example$' [--note "..."]
  triage.py decide --case cases/<case> --decision case --hosts a.example,b.example
  triage.py decide --case cases/<case> --decision out --reason over-cap --undecided

Selectors (combine as needed, all must match): --hosts, --hosts-file, --regex
(on the host), --signal-regex (on the signal column), --origin, --undecided.
A decision already written is only changed with --force.
"""
import argparse
import os
import re
import sys
from collections import Counter

from common import TRIAGE_REASONS, RunLog, read_lines, read_tsv, write_tsv

COLS = ["host", "origin", "sources", "signal", "decision", "reason", "note"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["status", "decide"])
    ap.add_argument("--case", required=True)
    ap.add_argument("--decision", choices=["case", "out"])
    ap.add_argument("--reason", choices=TRIAGE_REASONS)
    ap.add_argument("--note", default="")
    ap.add_argument("--hosts")
    ap.add_argument("--hosts-file")
    ap.add_argument("--regex")
    ap.add_argument("--signal-regex")
    ap.add_argument("--origin")
    ap.add_argument("--undecided", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    path = os.path.join(a.case, "triage.tsv")
    if not os.path.exists(path):
        sys.exit(f"{path} does not exist. Run seed_case.py first.")
    rows = read_tsv(path)[1]

    def summary():
        by = Counter(r["decision"] or "undecided" for r in rows)
        out = Counter(r["reason"] for r in rows if r["decision"] == "out")
        return by, out

    if a.action == "status":
        by, out = summary()
        print(f"{len(rows)} candidates: " + ", ".join(f"{k} {v}" for k, v in sorted(by.items())))
        if out:
            print("out by reason: " + ", ".join(f"{k} {v}" for k, v in out.most_common()))
        und = [r for r in rows if not r["decision"]]
        for r in und[:40]:
            print(f'  ? {r["host"]}  [{r["sources"]}]  {r["signal"][:90]}')
        if len(und) > 40:
            print(f"  ... and {len(und) - 40} more undecided")
        return

    with RunLog("triage.py", os.path.abspath(a.case)) as log:
        if not a.decision:
            sys.exit("decide needs --decision")
        if a.decision == "out" and not a.reason:
            sys.exit("--decision out needs --reason")
        if a.reason == "other" and not a.note:
            sys.exit("--reason other needs --note saying why")
        wanted = None
        if a.hosts or a.hosts_file:
            wanted = {h.strip().lower() for h in (a.hosts or "").split(",") if h.strip()}
            if a.hosts_file:
                wanted |= {h.lower() for h in read_lines(a.hosts_file)}
            missing = wanted - {r["host"] for r in rows}
            if missing:
                sys.exit(f"not in triage.tsv: {', '.join(sorted(missing)[:8])}")
        if wanted is None and not (a.regex or a.signal_regex or a.origin or a.undecided):
            sys.exit("decide needs at least one selector")
        changed = skipped = 0
        for r in rows:
            if wanted is not None and r["host"] not in wanted:
                continue
            if a.regex and not re.search(a.regex, r["host"]):
                continue
            if a.signal_regex and not re.search(a.signal_regex, r["signal"], re.I):
                continue
            if a.origin and r["origin"] != a.origin:
                continue
            if a.undecided and r["decision"]:
                continue
            if r["decision"] and not a.force:
                skipped += r["decision"] != a.decision or r["reason"] != (a.reason or "")
                continue
            r["decision"], r["reason"] = a.decision, (a.reason or "") if a.decision == "out" else ""
            if a.note:
                r["note"] = a.note
            changed += 1
        write_tsv(path, COLS, [[r.get(c, "") for c in COLS] for r in rows])
        by, out = summary()
        log.stats(decision=a.decision, reason=a.reason or "", changed=changed, skipped_already_decided=skipped, undecided=by.get("undecided", 0))
        log.wrote(path)
        print(f"{changed} set to {a.decision}{' / ' + a.reason if a.reason else ''}, {skipped} already decided and kept, {by.get('undecided', 0)} still undecided")


if __name__ == "__main__":
    main()
