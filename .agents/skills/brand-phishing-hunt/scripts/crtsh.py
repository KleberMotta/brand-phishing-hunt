#!/usr/bin/env python3
"""Names in public certificate logs that carry a brand keyword.

crt.sh is slow and often errors. Every pattern is recorded with the answer it
got, so the report can say how much of this source was actually covered and
how recent the newest certificate returned is.

Usage: crtsh.py --brand brand.json --out cases/<case>/evidence/raw
"""
import argparse
import json
import os
import time
import urllib.parse

from common import http_json, is_official, load_brand, now_local, write_tsv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    brand = load_brand(a.brand)
    patterns = brand.get("cert_patterns") or [p for k in brand["keywords"] for p in (f"{k}.%", f"%{k}%.%")]
    started = now_local()
    names, log = {}, []
    for p in patterns:
        url = "https://crt.sh/?" + urllib.parse.urlencode({"q": p, "output": "json"})
        code, data = http_json(url, timeout=60, retries=1, pause=5)
        ok = code == 200 and isinstance(data, list)
        log.append({"pattern": p, "http": code, "certificates": len(data) if ok else 0})
        for c in data if ok else []:
            for n in c.get("name_value", "").lower().split("\n"):
                n = n.lstrip("*.")
                if n and not is_official(n, brand) and any(k in n for k in brand["keywords"]):
                    if c.get("not_before", "") > names.get(n, ""):
                        names[n] = c.get("not_before", "")
        time.sleep(3)
    os.makedirs(a.out, exist_ok=True)
    write_tsv(os.path.join(a.out, "crtsh-names.tsv"), ["name", "newest_certificate_utc"], sorted(names.items(), key=lambda kv: kv[1], reverse=True),
              {"queried_at": started, "source": "crt.sh"})
    summary = {"queried_at": started, "patterns": len(patterns), "answered": sum(1 for l in log if l["http"] == 200),
               "names": len(names), "newest_certificate_utc": max(names.values(), default=""), "log": log}
    with open(os.path.join(a.out, "crtsh-summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(f'{summary["answered"]} of {len(patterns)} patterns answered, {len(names)} names, newest certificate {summary["newest_certificate_utc"] or "none"}')


if __name__ == "__main__":
    main()
