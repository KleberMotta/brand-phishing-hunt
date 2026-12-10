#!/usr/bin/env python3
"""Turn the raw search output into the host list of a case.

Reads what the other scripts wrote under evidence/raw and writes:
  hosts.txt    every candidate host, one per line (input of probe.py and rdap.py)
  case.json    created if missing, with one entry per host

New hosts enter in the weakest group ("suspect by name only") with empty
judgement fields. Classifying a host is the analyst's job, after looking at
the page or at a third-party capture. Existing entries are never overwritten.

Usage: seed_case.py --brand brand.json --case cases/<case>
"""
import argparse
import json
import os

from common import load_brand, read_tsv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--case", required=True)
    a = ap.parse_args()
    brand = load_brand(a.brand)
    raw = os.path.join(a.case, "evidence", "raw")
    found = {}  # host -> origin

    def add(host, origin):
        found.setdefault(host.lower(), origin)

    p = os.path.join(raw, "urlscan-hosts.tsv")
    if os.path.exists(p):
        for r in read_tsv(p)[1]:
            add(r["host"], "fingerprint" if "fingerprint" in r["found_by"] else "initial")
    p = os.path.join(raw, "dns-domains.tsv")
    if os.path.exists(p):
        for r in read_tsv(p)[1]:
            if r["status"] == "NOERROR" and r["a_records"]:
                add(r["name"], "name")
    # free-hosting suffixes answer DNS for any name: only a page counts as a hit
    p = os.path.join(raw, "probe-freehost.tsv")
    if os.path.exists(p):
        for r in read_tsv(p)[1]:
            if r["code"].isdigit() and r["code"][0] in "23":
                add(r["host"], "name")
    p = os.path.join(raw, "crtsh-names.tsv")
    if os.path.exists(p):
        for r in read_tsv(p)[1]:
            add(r["name"], "certificate")

    case_path = os.path.join(a.case, "case.json")
    # A new case starts with the smallest report that builds: a title and the
    # host table. It lets the analyst browse the candidates while classifying.
    case = json.load(open(case_path, encoding="utf-8")) if os.path.exists(case_path) else {
        "meta": {"brand": brand["name"], "title": "<em>{{n.total}} hosts</em> no caso, {{n.confirmed}} confirmados até agora"},
        "sections": [{"type": "hosts", "id": "hosts", "nav": "Hosts", "title": "{{n.total}} hosts, com o estado em {{check.date}}"}],
        "hosts": []}
    for h in case.get("hosts", []):
        h["host"] = h["host"].lower()
    # a result the analyst already discarded does not come back as a candidate
    known = {h["host"] for h in case.get("hosts", [])} | {d["host"].lower() for d in case.get("discarded", [])}
    for key in ("free_hosting", "extra_public_suffixes"):
        if brand.get(key) and key not in case:
            case[key] = brand[key]
    added = 0
    for host in sorted(found):
        if host in known:
            continue
        case.setdefault("hosts", []).append({
            "host": host, "group": 5, "origin": found[host], "type": "unknown",
            "seen": "", "proof": "", "opened": False, "hosting": "", "family": "",
            "last_evidence": {"date": "", "source": ""}, "evidence": [], "shots": [],
        })
        added += 1
    with open(case_path, "w", encoding="utf-8") as f:
        json.dump(case, f, ensure_ascii=False, indent=1)
    with open(os.path.join(a.case, "hosts.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(h["host"] for h in case["hosts"]) + "\n")
    print(f"{added} hosts added, {len(case['hosts'])} in the case")


if __name__ == "__main__":
    main()
