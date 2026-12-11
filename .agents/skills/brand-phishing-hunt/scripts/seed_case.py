#!/usr/bin/env python3
"""Gather every candidate the searches found and keep the decision on each one.

Reads what the search scripts wrote under evidence/raw and maintains two
analyst files in the case folder:

  triage.tsv   one row per candidate: host, origin, sources, signal, decision,
               reason, note. A candidate is either in the case (decision
               "case") or out with a reason. Decisions already written are
               never changed by this script.
  case.json    created if missing. Hosts with decision "case" are added with
               empty judgement fields, in the weakest group.
  hosts.txt    the hosts of the case, one per line (input of probe.py and rdap.py).

Run it again whenever a search is repeated: new candidates are appended and
come back undecided. Decide them with triage.py, then run this script once
more to bring the ones marked "case" into the case.

Usage: seed_case.py --brand brand.json --case cases/<case>
"""
import argparse
import json
import os

from common import RunLog, is_official, load_brand, read_tsv, write_tsv

COLS = ["host", "origin", "sources", "signal", "decision", "reason", "note"]


def candidates(raw, brand):
    """host -> {"origin", "sources": set, "signal"} from the raw search files."""
    found = {}

    def add(host, origin, source, signal):
        host = host.lower().strip(".")
        if not host or is_official(host, brand):
            return
        c = found.setdefault(host, {"origin": origin, "sources": set(), "signal": signal})
        c["sources"].add(source)
        if not c["signal"]:
            c["signal"] = signal

    p = os.path.join(raw, "urlscan-hosts.tsv")
    if os.path.exists(p):
        for r in read_tsv(p)[1]:
            fp = "fingerprint" in r["found_by"]
            add(r["host"], "fingerprint" if fp else "initial", "urlscan:fingerprint" if fp else "urlscan:name",
                f'capture {r["time"][:10]}: {r["title"]}'.strip())
    p = os.path.join(raw, "dns-domains.tsv")
    if os.path.exists(p):
        for r in read_tsv(p)[1]:
            if r["status"] == "NOERROR" and r["a_records"]:
                add(r["name"], "name", "name:dns", "has an address in public DNS")
    # Free-hosting suffixes answer DNS for any name: a page counts as a hit,
    # and so does a phishing warning shown in place of the page.
    p = os.path.join(raw, "probe-freehost.tsv")
    if os.path.exists(p):
        for r in read_tsv(p)[1]:
            page = r["code"].isdigit() and r["code"][0] in "23"
            if page or r["platform_error"].startswith("phishing-warning"):
                add(r["host"], "name", "name:free-hosting", f'HTTP {r["code"]}: {r["title"] or r["platform_error"]}'.strip())
    p = os.path.join(raw, "crtsh-names.tsv")
    if os.path.exists(p):
        for r in read_tsv(p)[1]:
            add(r["name"], "certificate", "certificate", f'certificate of {r["newest_certificate_utc"][:10]}')
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--case", required=True)
    a = ap.parse_args()
    with RunLog("seed_case.py", os.path.abspath(a.case), brand=a.brand) as log:
        brand = load_brand(a.brand)
        found = candidates(os.path.join(a.case, "evidence", "raw"), brand)
        tpath = os.path.join(a.case, "triage.tsv")
        rows = read_tsv(tpath)[1] if os.path.exists(tpath) else []
        known = {r["host"] for r in rows}
        new = 0
        for host in sorted(found):
            c = found[host]
            if host in known:
                for r in rows:
                    if r["host"] == host:
                        r["sources"] = ", ".join(sorted((set(r["sources"].split(", ")) | c["sources"]) - {""}))
                continue
            rows.append({"host": host, "origin": c["origin"], "sources": ", ".join(sorted(c["sources"])), "signal": c["signal"],
                         "decision": "", "reason": "", "note": ""})
            new += 1
        write_tsv(tpath, COLS, [[r.get(c, "") for c in COLS] for r in rows])

        # A new case starts with the smallest report that builds: a title and the
        # host table. It lets the analyst browse the candidates while classifying.
        case_path = os.path.join(a.case, "case.json")
        case = json.load(open(case_path, encoding="utf-8")) if os.path.exists(case_path) else {
            "meta": {"brand": brand["name"], "title": "<em>{{n.total}} hosts</em> no caso, {{n.confirmed}} confirmados até agora"},
            "sections": [{"type": "hosts", "id": "hosts", "nav": "Hosts", "title": "{{n.total}} hosts, com o estado em {{check.date}}"}],
            "hosts": []}
        for h in case.get("hosts", []):
            h["host"] = h["host"].lower()
        for key in ("free_hosting", "extra_public_suffixes"):
            if brand.get(key) and key not in case:
                case[key] = brand[key]
        out = {r["host"] for r in rows if r["decision"] == "out"}
        untouched = lambda h: not h.get("seen") and not h.get("proof") and not h.get("shots") and h.get("group") == 5 and not h.get("reviewed_via")
        removed = [h["host"] for h in case.get("hosts", []) if h["host"] in out and untouched(h)]
        conflict = [h["host"] for h in case.get("hosts", []) if h["host"] in out and not untouched(h)]
        case["hosts"] = [h for h in case.get("hosts", []) if h["host"] not in removed]
        in_case = {h["host"] for h in case.get("hosts", [])}
        added = 0
        for r in rows:
            if r["decision"] == "case" and r["host"] not in in_case:
                case.setdefault("hosts", []).append({
                    "host": r["host"], "group": 5, "origin": r["origin"], "type": "unknown", "reviewed_via": "",
                    "seen": "", "proof": "", "hosting": "", "family": "",
                    "last_evidence": {"date": "", "source": ""}, "evidence": [], "shots": [],
                })
                added += 1
        with open(case_path, "w", encoding="utf-8") as f:
            json.dump(case, f, ensure_ascii=False, indent=1)
        hpath = os.path.join(a.case, "hosts.txt")
        with open(hpath, "w", encoding="utf-8") as f:
            f.write("".join(h["host"] + "\n" for h in case["hosts"]))
        undecided = sum(1 for r in rows if not r["decision"])
        log.stats(candidates=len(rows), new_candidates=new, undecided=undecided, in_case=len(case["hosts"]), added_to_case=added,
                  out=sum(1 for r in rows if r["decision"] == "out"), removed_from_case=len(removed), conflicts=len(conflict))
        log.wrote(tpath, hpath)
        print(f"{len(rows)} candidates ({new} new), {undecided} undecided, {added} added to the case, {len(removed)} removed, {len(case['hosts'])} hosts in the case")
        if conflict:
            print(f"{len(conflict)} hosts are marked 'out' in triage.tsv and already carry your notes in case.json, for example {conflict[0]}. "
                  "Remove them from case.json yourself, or change the decision. The report will not build while both stand.")
        if undecided:
            print("Decide the undecided ones with triage.py, then run this script again.")


if __name__ == "__main__":
    main()
