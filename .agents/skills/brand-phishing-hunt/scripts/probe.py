#!/usr/bin/env python3
"""Availability check: one DNS answer and one page request per host.

For each host the script records the public A records, the name servers of
the registrable domain, and the answer to a single HTTPS GET of "/": status
code, Location, Server, a platform error and the page title. Redirects are
recorded, not followed. No form is touched and no other path is requested.

A phishing warning shown by the network in front of the site is recorded in
the platform error column as "phishing-warning: <who>", so the report can
tell a page that answers from a page that answers with a warning.

Usage: probe.py --hosts hosts.txt --out check.tsv [--brand brand.json] [--workers 8]
"""
import argparse
import http.client
import re
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor

from common import UA, RunLog, case_dir_of, doh, no_network, now_local, read_lines, registrable, suffixes_of, write_tsv

TITLE = re.compile(rb"<title[^>]*>(.*?)</title>", re.I | re.S)
# Interstitials that a network puts in front of a page it believes is phishing.
WARNINGS = ((re.compile(r"suspected phishing", re.I), "Cloudflare"),)


def get_root(host, timeout=15):
    ctx = ssl.create_default_context()
    try:
        conn = http.client.HTTPSConnection(host, 443, timeout=timeout, context=ctx)
        conn.request("GET", "/", headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.8", "Accept-Encoding": "identity"})
        r = conn.getresponse()
        body = r.read(200_000)
        m = TITLE.search(body)
        title = re.sub(r"\s+", " ", m.group(1).decode("utf-8", "replace")).strip()[:160] if m else ""
        perr = r.getheader("x-vercel-error") or ""
        if not perr and r.getheader("cf-mitigated"):
            perr = "cf-mitigated: " + r.getheader("cf-mitigated")
        for pattern, who in WARNINGS:
            if pattern.search(title):
                perr = f"phishing-warning: {who}"
        out = (str(r.status), r.getheader("Location") or "", r.getheader("Server") or "", perr, title, str(len(body)))
        conn.close()
        return out
    except ssl.SSLCertVerificationError:
        return ("tls-error", "", "", "certificate not valid for this name", "", "0")
    except (socket.timeout, TimeoutError):
        return ("timeout", "", "", "", "", "0")
    except (OSError, http.client.HTTPException) as e:
        return ("no-connection", "", "", type(e).__name__, "", "0")


def probe(host, extra_suffixes=(), extra_free=()):
    status, addrs = doh(host)
    dns = ", ".join(a for a in addrs if re.match(r"^[0-9.]+$", a))
    dom = registrable(host, extra_suffixes, extra_free) or ".".join(host.split(".")[-2:])
    _, ns = doh(dom, "NS")
    if status not in ("NOERROR", "NXDOMAIN"):
        # FAIL, SERVFAIL, REFUSED: the resolver gave no answer about this name,
        # so the host was not checked. It is not the same as "no address".
        return (host, "lookup-failed", ", ".join(sorted(ns)), "", "", "", status, "", "0")
    if not dns:
        return (host, "", ", ".join(sorted(ns)), "", "", "", status if status != "NOERROR" else "", "", "0")
    return (host, dns, ", ".join(sorted(ns))) + get_root(host)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hosts", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--brand", help="brand.json, for its extra public suffixes and free-hosting suffixes")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    with RunLog("probe.py", case_dir_of(a.out, a.hosts), brand=a.brand) as log:
        hosts = read_lines(a.hosts)
        extra_suffixes, extra_free = suffixes_of(a.brand)
        started = now_local()
        with ThreadPoolExecutor(a.workers) as ex:
            rows = list(ex.map(lambda h: probe(h, extra_suffixes, extra_free), hosts))
        failed = sum(r[1] == "lookup-failed" and r[6] == "FAIL" for r in rows)
        on = sum(1 for r in rows if r[3].isdigit())
        log.stats(hosts=len(rows), answered_https=on, lookup_failed=sum(r[1] == "lookup-failed" for r in rows),
                  no_address=sum(not r[1] for r in rows), phishing_warning=sum(r[6].startswith("phishing-warning") for r in rows))
        if rows and failed == len(rows):
            no_network("probe.py")
        write_tsv(a.out, ["host", "dns", "ns", "code", "location", "server", "platform_error", "title", "size"], rows,
                  {"checked_at": started, "method": "DNS over HTTPS (cloudflare-dns.com) and one HTTPS GET of / per host"})
        log.wrote(a.out)
        print(f"{len(rows)} hosts checked at {started}, {on} answered HTTPS")


if __name__ == "__main__":
    main()
