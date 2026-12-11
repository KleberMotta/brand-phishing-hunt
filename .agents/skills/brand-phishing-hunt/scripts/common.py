"""Shared helpers for the hunt scripts. Standard library only."""
import hashlib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

UA = "Mozilla/5.0 (brand-phishing-hunt; passive check)"
DOH = "https://cloudflare-dns.com/dns-query"
RCODE = {0: "NOERROR", 2: "SERVFAIL", 3: "NXDOMAIN", 5: "REFUSED"}

# Suffixes where anyone can publish a subdomain for free. A hit under one of
# these has no registration date of its own.
FREE_HOSTING = [
    "vercel.app", "netlify.app", "pages.dev", "web.app", "firebaseapp.com",
    "onrender.com", "lovable.app", "fly.dev", "github.io", "surge.sh",
    "workers.dev", "glitch.me", "replit.app", "herokuapp.com",
]
# Two-label suffixes under which anyone registers a name: country-code second
# levels and the private ones sold like a TLD (br.com and its siblings).
# brand.json can add more ("extra_public_suffixes"), and more free-hosting
# suffixes ("free_hosting"). Scripts that take --brand pass both on.
TWO_LABEL_SUFFIXES = {
    "com.br", "net.br", "org.br", "app.br", "ia.br", "co.uk", "org.uk",
    "com.ar", "com.mx", "com.co", "com.pt", "co.in", "com.au", "co.za",
    "com.tr", "co.id", "com.pk",
    "br.com", "us.com", "uk.com", "eu.com", "de.com", "sa.com", "za.com",
}

# Why a candidate stays out of a case. The keys are fixed so the report can
# count them. Free text goes in the note column of triage.tsv.
TRIAGE_REASONS = ("official", "other-brand", "other-country", "legit-third-party", "study-or-demo", "parked",
                  "no-site", "stale", "not-checkable", "over-cap", "duplicate", "other")


def load_brand(path):
    with open(path, encoding="utf-8") as f:
        brand = json.load(f)
    for key in ("name", "keywords", "official_domains"):
        if not brand.get(key):
            sys.exit(f"{path}: missing '{key}'")
    brand["keywords"] = [k.lower() for k in brand["keywords"]]
    brand["official_domains"] = [d.lower() for d in brand["official_domains"]]
    return brand


def free_suffix(host, extra=()):
    for s in list(FREE_HOSTING) + list(extra):
        if host.endswith("." + s):
            return s
    return ""


def registrable(host, extra_suffixes=(), extra_free=()):
    """Registrable domain of a host, or '' for a free-hosting subdomain."""
    host = host.lower().strip(".")
    if free_suffix(host, extra_free):
        return ""
    labels = host.split(".")
    two = ".".join(labels[-2:])
    n = 3 if two in TWO_LABEL_SUFFIXES or two in set(extra_suffixes) else 2
    return ".".join(labels[-n:]) if len(labels) >= n else host


def suffixes_of(brand_path):
    """(extra public suffixes, extra free-hosting suffixes) from brand.json, or two empty lists."""
    if not brand_path:
        return [], []
    brand = load_brand(brand_path)
    return brand.get("extra_public_suffixes", []), brand.get("free_hosting", [])


def is_official(host, brand):
    return any(host == d or host.endswith("." + d) for d in brand["official_domains"])


def now_local():
    """Timezone-aware local time, ISO 8601 with offset."""
    return datetime.now(timezone.utc).astimezone().replace(microsecond=0).isoformat()


def http_json(url, timeout=20, headers=None, retries=2, pause=3.0):
    """GET a JSON API. Returns (status, payload or None). Backs off on 429."""
    hdr = {"User-Agent": UA, "Accept": "application/json"}
    hdr.update(headers or {})
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=hdr)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries:
                time.sleep(pause * (attempt + 2))
                continue
            return e.code, None
        except (urllib.error.URLError, TimeoutError, ssl.SSLError, ValueError, OSError):
            if attempt < retries:
                time.sleep(pause)
                continue
            return 0, None
    return 0, None


def doh(name, rtype="A", timeout=8, retries=2):
    """One DNS question through a public resolver over HTTPS.

    Returns (status, [answers]). Status is NOERROR, NXDOMAIN, SERVFAIL,
    REFUSED or FAIL (the lookup itself did not complete). A failed lookup is
    never reported as an empty answer.
    """
    url = DOH + "?" + urllib.parse.urlencode({"name": name, "type": rtype})
    code, data = http_json(url, timeout=timeout, headers={"Accept": "application/dns-json"}, retries=retries, pause=1.0)
    if code != 200 or data is None:
        return "FAIL", []
    answers = [a.get("data", "").strip('"').rstrip(".") for a in data.get("Answer", []) if a.get("data")]
    return RCODE.get(data.get("Status", -1), "RCODE%s" % data.get("Status")), answers


def read_lines(path):
    with open(path, encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.startswith("#")]


def write_tsv(path, header, rows, meta=None):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for k, v in (meta or {}).items():
            f.write(f"# {k}={v}\n")
        f.write("\t".join(header) + "\n")
        for r in rows:
            # a stray \r or \n inside a page title would split the record on the next read
            f.write("\t".join(re.sub(r"[\t\r\n]+", " ", str(c)) for c in r) + "\n")


def read_tsv(path):
    """Returns (meta dict, list of row dicts)."""
    meta, rows, header = {}, [], None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("# ") and "=" in line:
                k, v = line[2:].split("=", 1)
                meta[k] = v
            elif header is None:
                header = line.split("\t")
            elif line:
                cells = line.split("\t")
                rows.append(dict(zip(header, cells + [""] * (len(header) - len(cells)))))
    return meta, rows


# ---------- run log ----------
# Every script appends one line to runs.jsonl in the case folder when it
# ends. The file answers, later, what ran, in what order, with which brand
# configuration, what each run wrote and whether the network was there.
# It only sees these scripts. Commands typed by hand or helper scripts kept
# elsewhere leave no line here.

def case_dir_of(*paths):
    """The case folder a path belongs to: the folder that holds evidence/raw."""
    for p in paths:
        if not p:
            continue
        parts = os.path.abspath(p).split(os.sep)
        for i in range(len(parts) - 1, 0, -1):
            if parts[i - 1] == "evidence" and parts[i] == "raw":
                return os.sep.join(parts[:i - 1])
        for d in (os.path.abspath(p), os.path.dirname(os.path.abspath(p))):
            if os.path.isdir(os.path.join(d, "evidence")) or os.path.isfile(os.path.join(d, "case.json")) or os.path.isfile(os.path.join(d, "triage.tsv")):
                return d
    return ""


def file_sha(path):
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()[:12]
    except OSError:
        return ""


def count_rows(path):
    """Data rows of a TSV or lines of a text file, without comments and header."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = [l for l in f if l.strip() and not l.startswith("#")]
    except OSError:
        return None
    return max(0, len(lines) - 1) if path.endswith(".tsv") else len(lines)


class RunLog:
    """with RunLog("probe.py", case, brand=path) as log: ... log.stats(k=v); log.wrote(path)"""

    def __init__(self, script, case_dir, brand=None):
        self.script, self.case_dir, self.brand = script, case_dir, brand
        self.entry = {"kind": "run", "script": script, "args": sys.argv[1:], "started_at": now_local(), "stats": {}, "outputs": []}
        self.t0 = time.time()

    def stats(self, **kw):
        self.entry["stats"].update(kw)

    def wrote(self, *paths):
        for p in paths:
            self.entry["outputs"].append({"file": os.path.relpath(p, self.case_dir) if self.case_dir else p, "rows": count_rows(p)})

    def __enter__(self):
        return self

    def __exit__(self, etype, exc, tb):
        code = 0 if etype is None else (exc.code if isinstance(exc, SystemExit) and isinstance(exc.code, int) else 1)
        self.entry.update(ended_at=now_local(), duration_s=round(time.time() - self.t0, 1), exit=code)
        if isinstance(exc, SystemExit) and isinstance(exc.code, str):
            self.entry["error"] = exc.code[:300]
        if self.brand:
            self.entry["brand_sha"] = file_sha(self.brand)
        append_log(self.case_dir, self.entry)
        return False


def append_log(case_dir, entry):
    if not case_dir:
        print("note: no case folder found for this run, so it is not in any runs.jsonl", file=sys.stderr)
        return
    os.makedirs(case_dir, exist_ok=True)
    with open(os.path.join(case_dir, "runs.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def no_network(what):
    """Stop with a clear message when every call of a run failed to leave the machine."""
    sys.exit(f"{what}: every request failed before reaching the network. "
             "If you are in a sandbox without network access, run the command again with network access. Nothing was written.")
