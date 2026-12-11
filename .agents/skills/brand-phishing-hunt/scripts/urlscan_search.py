#!/usr/bin/env python3
"""Search public urlscan.io scans for the brand: by name and by fingerprint.

Name queries find hosts whose domain starts with a brand keyword, or with a
listed word followed by it, and URLs that carry the keyword as a token.
Fingerprint queries (page titles, URL paths, shared backends and the raw
queries of brand.json) find kits hosted on domains that do not carry the
brand in the name. Both only see pages that somebody has already scanned in
public.

Each query is read in pages until it ends or reaches --max results. A query
that still has more is reported as cut, and the report must say so.

With --exact, the script answers a different question: has each host of a
list ever been scanned in public? It writes urlscan-exact.tsv, which is the
evidence behind "no public scan" for a host.

The anonymous search API is used. Only searches are made: this script never
submits a URL to be scanned, so no address is published by running it.

Usage:
  urlscan_search.py --brand brand.json --out cases/<case>/evidence/raw [--days 120] [--max 300]
  urlscan_search.py --brand brand.json --out cases/<case>/evidence/raw --exact hosts.txt
"""
import argparse
import json
import os
import time
import urllib.parse

from common import RunLog, case_dir_of, http_json, is_official, load_brand, no_network, now_local, read_lines, write_tsv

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
        # A raw query keeps its own date filter when it has one, and gets the window otherwise.
        out.append((f"fingerprint-raw-{i}", q if "date:" in q else f"({q}){age}"))
    return out


def search(q, limit, size=100):
    """All results of a query up to limit, read in pages. Returns (http, results, total, cut)."""
    results, total, after, code = [], 0, None, 0
    while len(results) < limit:
        params = {"q": q, "size": min(size, limit - len(results))}
        if after:
            params["search_after"] = after
        code, data = http_json(API + "?" + urllib.parse.urlencode(params), timeout=30)
        if code != 200 or not data:
            break
        page = data.get("results", [])
        total = max(total, data.get("total", 0))
        results += page
        # A short page is the last one. The API's has_more flag is about its
        # own 10,000-result ceiling, not about the next page.
        if len(page) < params["size"] or not page[-1].get("sort"):
            break
        after = ",".join(str(x) for x in page[-1]["sort"])
        time.sleep(2)
    return code, results, total, total > len(results)


def run_search(a, brand, log):
    started = now_local()
    latest, qlog, payloads = {}, [], {}
    for label, q in queries(brand, a.days):
        code, results, total, cut = search(q, a.max)
        qlog.append({"label": label, "query": q, "http": code, "returned": len(results), "total": total})
        payloads[label] = {"query": q, "http": code, "total": total, "results": results}
        for r in results:
            page, task = r.get("page", {}), r.get("task", {})
            host = (task.get("domain") or page.get("domain") or "").lower()
            if not host or is_official(host, brand):
                continue
            rec = {"host": host, "id": r.get("_id", ""), "time": task.get("time", ""), "title": page.get("title", "") or "",
                   "final_domain": page.get("domain", "") or "", "ip": page.get("ip", "") or "", "asn": page.get("asnname", "") or "",
                   "status": str(page.get("status", "") or ""), "found_by": label}
            seen = set(latest.get(host, {}).get("found_by", "").split(", ")) - {""}
            if host not in latest or rec["time"] > latest[host]["time"]:
                latest[host] = rec
            latest[host]["found_by"] = ", ".join(sorted(seen | {label}))
        time.sleep(2)
    log.stats(queries=len(qlog), failed=sum(q["http"] != 200 for q in qlog), cut=sum(q["total"] > q["returned"] for q in qlog), hosts=len(latest))
    if qlog and all(q["http"] == 0 for q in qlog):
        no_network("urlscan_search.py")
    for label, payload in payloads.items():
        with open(os.path.join(a.out, f"urlscan-{label}.json"), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
    # files of queries that no longer exist would mislead the next reader
    keep = {f"urlscan-{q['label']}.json" for q in qlog}
    for fn in os.listdir(a.out):
        if fn.startswith("urlscan-") and fn.endswith(".json") and fn not in keep and fn != "urlscan-queries.json":
            os.remove(os.path.join(a.out, fn))
    cols = ["host", "found_by", "time", "title", "final_domain", "ip", "asn", "status", "id"]
    hosts_path = os.path.join(a.out, "urlscan-hosts.tsv")
    write_tsv(hosts_path, cols, [[latest[h][c] for c in cols] for h in sorted(latest)], {"searched_at": started, "window_days": a.days})
    with open(os.path.join(a.out, "urlscan-queries.json"), "w", encoding="utf-8") as f:
        json.dump({"searched_at": started, "queries": qlog}, f, ensure_ascii=False, indent=1)
    log.wrote(hosts_path)
    for l in qlog:
        cut = " (cut: more results exist)" if l["total"] > l["returned"] else ""
        failed = "" if l["http"] == 200 else " (query refused or failed: say so in the report)"
        print(f'{l["label"]}: HTTP {l["http"]}, {l["returned"]} of {l["total"]}{cut}{failed}')
    print(f"{len(latest)} hosts outside the official domains")


def run_exact(a, log):
    """Per host: how many public scans exist, and the newest one."""
    hosts = [h.lower() for h in read_lines(a.exact)]
    started = now_local()
    found = {h: [] for h in hosts}
    unsure, codes = set(), []

    def ask(batch):
        names = " OR ".join(batch)
        code, results, total, cut = search(f"task.domain:({names}) OR page.domain:({names})", 300)
        codes.append(code)
        if code != 200:
            unsure.update(batch)
            return
        for r in results:
            for d in {(r.get("task", {}).get("domain") or "").lower(), (r.get("page", {}).get("domain") or "").lower()}:
                if d in found:
                    found[d].append((r.get("task", {}).get("time", ""), r.get("_id", "")))
        if cut:
            # a busy host can fill the answer and hide a quiet one: ask the quiet ones alone
            return [h for h in batch if not found[h]]
        return []
    for i in range(0, len(hosts), 15):
        again = ask(hosts[i:i + 15]) or []
        time.sleep(2)
        for h in again:
            ask([h])
            time.sleep(2)
    if hosts and all(c == 0 for c in codes):
        no_network("urlscan_search.py --exact")
    rows = []
    for h in hosts:
        scans = sorted(set(found[h]), reverse=True)
        rows.append((h, "unknown" if h in unsure and not scans else len(scans), scans[0][0] if scans else "", scans[0][1] if scans else ""))
    path = os.path.join(a.out, "urlscan-exact.tsv")
    write_tsv(path, ["host", "public_scans", "newest_time", "newest_id"], rows, {"searched_at": started, "method": "urlscan.io search by exact domain, task or final page"})
    none = sum(1 for r in rows if r[1] == 0)
    log.stats(hosts=len(hosts), without_public_scan=none, with_public_scan=sum(1 for r in rows if isinstance(r[1], int) and r[1] > 0), unknown=sum(1 for r in rows if r[1] == "unknown"))
    log.wrote(path)
    print(f"{none} of {len(hosts)} hosts have no public scan, {len(unsure)} could not be checked")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--max", type=int, default=300, help="results to read per query before reporting it as cut")
    ap.add_argument("--exact", metavar="HOSTS_FILE", help="check each host of the file for existing public scans")
    a = ap.parse_args()
    with RunLog("urlscan_search.py", case_dir_of(a.out), brand=a.brand) as log:
        brand = load_brand(a.brand)
        os.makedirs(a.out, exist_ok=True)
        if a.exact:
            run_exact(a, log)
        else:
            run_search(a, brand, log)


if __name__ == "__main__":
    main()
