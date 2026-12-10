#!/usr/bin/env python3
"""Search public urlscan.io scans for the brand: by name and by fingerprint.

Name queries find hosts whose domain starts with a brand keyword, or with a
listed word followed by it, and URLs that carry the keyword as a token. Fingerprint
queries (page titles and URL paths listed in brand.json) find kits hosted on
domains that do not carry the brand in the name. Both only see pages that
somebody has already scanned in public.

The anonymous search API is used. Only searches are made: this script never
submits a URL to be scanned, so no address is published by running it.

Usage: urlscan_search.py --brand brand.json --out cases/<case>/evidence/raw [--days 120]
"""
import argparse
import json
import os
import time
import urllib.parse

from common import http_json, is_official, load_brand, now_local, write_tsv

API = "https://urlscan.io/api/v1/search/"


def queries(brand, days):
    age = f" AND date:>now-{days}d"
    off = " OR ".join(brand["official_domains"])
    not_official = f" AND NOT page.domain:({off})"
    out = []
    # Anonymous searches cannot start a term with a wildcard, so names with
    # the keyword in the middle are covered by the word prefixes and by the
    # token search on the URL.
    kws, words = brand["keywords"], [w.lower() for w in brand.get("words", [])]
    prefixes = [f"{k}*" for k in kws] + [f"{w}{sep}{k}*" for k in kws for w in words for sep in ("", "-")]
    out.append(("name-domain", f"task.domain:({' OR '.join(prefixes)}){not_official}{age}"))
    out.append(("name-url", f"task.url:({' OR '.join(kws)}){not_official}{age}"))
    title_kw = " OR ".join(f'"{k}"' for k in brand.get("title_keywords", brand["keywords"]))
    out.append(("name-title", f"page.title:({title_kw}){not_official}{age}"))
    fp = brand.get("fingerprints", {})
    for i, t in enumerate(fp.get("titles", []), 1):
        out.append((f"fingerprint-title-{i}", f'page.title:"{t}"{not_official}{age}'))
    for i, p in enumerate(fp.get("paths", []), 1):
        out.append((f"fingerprint-path-{i}", f'task.url:"{p}"{age}'))
    for i, d in enumerate(fp.get("backends", []), 1):
        out.append((f"fingerprint-backend-{i}", f"domain:{d}{age}"))
    for i, q in enumerate(fp.get("raw_queries", []), 1):
        out.append((f"raw-{i}", q))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--size", type=int, default=100)
    a = ap.parse_args()
    brand = load_brand(a.brand)
    os.makedirs(a.out, exist_ok=True)
    started = now_local()
    latest, log = {}, []
    for label, q in queries(brand, a.days):
        url = API + "?" + urllib.parse.urlencode({"q": q, "size": a.size})
        code, data = http_json(url, timeout=30)
        results = (data or {}).get("results", [])
        total = (data or {}).get("total", 0)
        log.append({"label": label, "query": q, "http": code, "returned": len(results), "total": total})
        with open(os.path.join(a.out, f"urlscan-{label}.json"), "w", encoding="utf-8") as f:
            json.dump(data or {"error": code}, f, ensure_ascii=False)
        for r in results:
            page, task = r.get("page", {}), r.get("task", {})
            host = (task.get("domain") or page.get("domain") or "").lower()
            if not host or is_official(host, brand):
                continue
            rec = {"host": host, "id": r.get("_id", ""), "time": task.get("time", ""), "title": page.get("title", "") or "",
                   "final_domain": page.get("domain", "") or "", "ip": page.get("ip", "") or "", "asn": page.get("asnname", "") or "",
                   "status": str(page.get("status", "") or ""), "found_by": label}
            if host not in latest or rec["time"] > latest[host]["time"]:
                rec["found_by"] = ", ".join(sorted(set(latest.get(host, {}).get("found_by", "").split(", ") + [label]) - {""}))
                latest[host] = rec
            else:
                latest[host]["found_by"] = ", ".join(sorted(set(latest[host]["found_by"].split(", ") + [label])))
        time.sleep(2)
    cols = ["host", "found_by", "time", "title", "final_domain", "ip", "asn", "status", "id"]
    write_tsv(os.path.join(a.out, "urlscan-hosts.tsv"), cols, [[latest[h][c] for c in cols] for h in sorted(latest)],
              {"searched_at": started, "window_days": a.days})
    with open(os.path.join(a.out, "urlscan-queries.json"), "w", encoding="utf-8") as f:
        json.dump({"searched_at": started, "queries": log}, f, ensure_ascii=False, indent=1)
    for l in log:
        cut = " (cut: more results exist)" if l["total"] > l["returned"] else ""
        failed = "" if l["http"] == 200 else " (query refused or failed: say so in the report)"
        print(f'{l["label"]}: HTTP {l["http"]}, {l["returned"]} of {l["total"]}{cut}{failed}')
    print(f"{len(latest)} hosts outside the official domains")


if __name__ == "__main__":
    main()
