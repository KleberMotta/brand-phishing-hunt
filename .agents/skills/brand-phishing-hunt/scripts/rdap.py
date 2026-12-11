#!/usr/bin/env python3
"""Registration date, registrar, name servers and status of each registrable domain.

Public RDAP lookups. The registry of each TLD is asked directly, using the
IANA bootstrap list, so one busy server does not hold the others. rdap.org is
the fallback for a TLD that is not in the list. Free-hosting subdomains are
skipped: they have no registration of their own. Times are kept in UTC, as
answered. The status column matters on its own: "client hold" and "server
hold" mean the registrar or the registry took the domain out of the DNS.

Usage: rdap.py --hosts hosts.txt --out rdap.tsv [--brand brand.json]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor

from common import RunLog, case_dir_of, http_json, no_network, now_local, read_lines, registrable, suffixes_of, write_tsv

BOOTSTRAP = "https://data.iana.org/rdap/dns.json"


def registries():
    code, d = http_json(BOOTSTRAP, timeout=20)
    out = {}
    for tlds, urls in (d or {}).get("services", []):
        base = next((u for u in urls if u.startswith("https://")), urls[0] if urls else "")
        for tld in tlds:
            out[tld.lower()] = base if base.endswith("/") else base + "/"
    return out


def lookup(domain, bases):
    base = bases.get(domain.rsplit(".", 1)[-1], "https://rdap.org/")
    code, d = http_json(f"{base}domain/{domain}", timeout=12, retries=2, pause=3)
    if code != 200 or not d:
        return (domain, "", "", "", f"http {code}")
    reg = next((e.get("eventDate", "") for e in d.get("events", []) if e.get("eventAction") == "registration"), "")
    registrar = ""
    for ent in d.get("entities", []):
        if "registrar" in ent.get("roles", []):
            for item in (ent.get("vcardArray") or [None, []])[1]:
                if item[0] == "fn":
                    registrar = item[3]
    ns = ", ".join(sorted(n.get("ldhName", "").lower() for n in d.get("nameservers", [])))
    return (domain, reg, registrar, ns, ", ".join(d.get("status", [])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hosts", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--brand", help="brand.json, for its extra public suffixes and free-hosting suffixes")
    a = ap.parse_args()
    with RunLog("rdap.py", case_dir_of(a.out, a.hosts), brand=a.brand) as log:
        extra_suffixes, extra_free = suffixes_of(a.brand)
        domains = sorted({registrable(h, extra_suffixes, extra_free) for h in read_lines(a.hosts)} - {""})
        started = now_local()
        # Some registries answer slowly or not at all. Four lookups at a time keep
        # one slow registry from holding the rest.
        bases = registries()
        with ThreadPoolExecutor(4) as ex:
            rows = list(ex.map(lambda d: lookup(d, bases), domains))
        dated = sum(1 for r in rows if r[1])
        log.stats(domains=len(rows), with_date=dated, rate_limited=sum(r[4] == "http 429" for r in rows),
                  not_found=sum(r[4] == "http 404" for r in rows), no_answer=sum(r[4] == "http 0" for r in rows),
                  on_hold=sum("hold" in r[4] for r in rows))
        if rows and not bases and all(r[4] == "http 0" for r in rows):
            no_network("rdap.py")
        write_tsv(a.out, ["domain", "registered_at_utc", "registrar", "nameservers", "status"], rows,
                  {"queried_at": started, "source": "registry RDAP servers (IANA bootstrap), rdap.org as fallback"})
        log.wrote(a.out)
        print(f"{dated} of {len(rows)} domains answered with a registration date")


if __name__ == "__main__":
    main()
