#!/usr/bin/env python3
"""Ask a public resolver which candidate names exist.

One A question per name, through DNS over HTTPS. Lookups that do not complete
are written as FAIL and asked again once at the end, so a timeout is never
counted as "does not exist". When every lookup fails, the run stops without
writing: that is a machine without network, not a list of dead names.

Usage: resolve.py --names names-domains.txt --out dns-domains.tsv [--workers 12]
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from common import RunLog, case_dir_of, doh, no_network, now_local, read_lines, write_tsv


def ask(name):
    status, answers = doh(name)
    return name, status, ", ".join(answers)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=12)
    a = ap.parse_args()
    with RunLog("resolve.py", case_dir_of(a.out)) as log:
        names = read_lines(a.names)
        started = now_local()
        with ThreadPoolExecutor(a.workers) as ex:
            res = {n: (s, ans) for n, s, ans in ex.map(ask, names)}
        retry = [n for n, (s, _) in res.items() if s in ("FAIL", "SERVFAIL")]
        with ThreadPoolExecutor(3) as ex:
            for n, s, ans in ex.map(ask, retry):
                if s != "FAIL":
                    res[n] = (s, ans)
        rows = [(n, res[n][0], res[n][1]) for n in names]
        count = Counter("ADDRESS" if s == "NOERROR" and ans else "NO_ADDRESS" if s == "NOERROR" else s for _, s, ans in rows)
        log.stats(names=len(names), **{k.lower(): v for k, v in count.items()})
        if names and count.get("FAIL", 0) == len(names):
            no_network("resolve.py")
        meta = {"started_at": started, "resolver": "cloudflare-dns.com (DNS over HTTPS)", "names": len(names),
                "summary": ", ".join(f"{k}={v}" for k, v in sorted(count.items()))}
        write_tsv(a.out, ["name", "status", "a_records"], rows, meta)
        log.wrote(a.out)
        print(meta["summary"])


if __name__ == "__main__":
    main()
