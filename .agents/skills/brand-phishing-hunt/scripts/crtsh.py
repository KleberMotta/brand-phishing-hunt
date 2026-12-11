#!/usr/bin/env python3
"""Names in public certificate logs that carry a brand keyword.

Certificate logs are the one public source that can show a domain nobody has
scanned or reported yet, so only recent certificates are useful here. The
script asks crt.sh for unexpired certificates first and falls back to the
plain query when that fails. Only names whose newest certificate is inside
the window (--days) go to the names file. The summary keeps the full count
and what each pattern answered, because crt.sh is slow, truncates large
answers and often errors: the report must say how much of this source was
really covered.

Usage: crtsh.py --brand brand.json --out cases/<case>/evidence/raw [--days 60]
"""
import argparse
import json
import os
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

from common import RunLog, case_dir_of, http_json, is_official, load_brand, no_network, now_local, write_tsv


def ask(pattern):
    """(http code, certificates, variant that answered)."""
    for variant, extra in (("unexpired", {"exclude": "expired"}), ("all", {})):
        url = "https://crt.sh/?" + urllib.parse.urlencode({"q": pattern, "output": "json", **extra})
        code, data = http_json(url, timeout=60, retries=1, pause=5)
        if code == 200 and isinstance(data, list):
            return code, data, variant
        time.sleep(3)
    return code, [], ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=60, help="keep names whose newest certificate is at most this old")
    a = ap.parse_args()
    with RunLog("crtsh.py", case_dir_of(a.out), brand=a.brand) as log:
        brand = load_brand(a.brand)
        patterns = brand.get("cert_patterns") or [p for k in brand["keywords"] for p in (f"{k}.%", f"%{k}%.%")]
        started = now_local()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=a.days)).strftime("%Y-%m-%dT%H:%M:%S")
        names, rows_log = {}, []
        for p in patterns:
            code, data, variant = ask(p)
            rows_log.append({"pattern": p, "http": code, "certificates": len(data), "variant": variant})
            for c in data:
                for n in c.get("name_value", "").lower().split("\n"):
                    n = n.lstrip("*.")
                    if n and not is_official(n, brand) and any(k in n for k in brand["keywords"]):
                        if c.get("not_before", "") > names.get(n, ""):
                            names[n] = c.get("not_before", "")
            time.sleep(3)
        recent = {n: t for n, t in names.items() if t >= cutoff}
        answered = sum(1 for l in rows_log if l["http"] == 200)
        log.stats(patterns=len(patterns), answered=answered, names=len(names), names_in_window=len(recent),
                  newest=max(names.values(), default=""))
        if patterns and all(l["http"] == 0 for l in rows_log):
            no_network("crtsh.py")
        os.makedirs(a.out, exist_ok=True)
        names_path = os.path.join(a.out, "crtsh-names.tsv")
        write_tsv(names_path, ["name", "newest_certificate_utc"], sorted(recent.items(), key=lambda kv: kv[1], reverse=True),
                  {"queried_at": started, "source": "crt.sh", "window_days": a.days})
        summary = {"queried_at": started, "window_days": a.days, "patterns": len(patterns), "answered": answered,
                   "names": len(names), "names_in_window": len(recent), "newest_certificate_utc": max(names.values(), default=""), "log": rows_log}
        with open(os.path.join(a.out, "crtsh-summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=1)
        log.wrote(names_path)
        print(f'{answered} of {len(patterns)} patterns answered, {len(names)} names, {len(recent)} inside the {a.days}-day window, '
              f'newest certificate {summary["newest_certificate_utc"] or "none"}')


if __name__ == "__main__":
    main()
