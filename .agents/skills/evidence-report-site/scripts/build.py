#!/usr/bin/env python3
"""Build the single-file HTML report of a case.

Every state, date and count on the page is derived here from the raw
evidence files. The text of the case can only cite those numbers through
{{tokens}}, and the build stops on an unknown token, on a host without a raw
check, or on an assertion that the data does not meet.

Usage: build.py <case dir> [--out report.html]
"""
import argparse
import base64
import csv
import html
import json
import mimetypes
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import quote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "..", "assets")
E = html.escape

DEFAULT_GROUPS = [
    {"id": 1, "key": "g_open", "confirmed": True, "color": "#C2410C", "tint": "#FFE9DC", "ink": "#8A2C00"},
    {"id": 2, "key": "g_live", "confirmed": True, "live": True, "color": "warn", "tint": "warn_tint", "ink": "warn_ink"},
    {"id": 3, "key": "g_gone", "confirmed": True, "gone": True, "color": "accent", "tint": "accent_tint", "ink": "accent_ink"},
    {"id": 4, "key": "g_reported", "confirmed": False, "color": "accent_mid", "tint": "accent_tint", "ink": "accent_ink"},
    {"id": 5, "key": "g_suspect", "confirmed": False, "color": "#6B7689", "tint": "#EEF0F4", "ink": "#3C4453"},
    {"id": 6, "key": "g_discarded", "confirmed": False, "color": "#B4BCC9", "tint": "#F5F6F8", "ink": "#57606A"},
]
FREE_HOSTING = {"vercel.app": "Vercel", "netlify.app": "Netlify", "pages.dev": "Cloudflare Pages", "web.app": "Firebase",
                "firebaseapp.com": "Firebase", "onrender.com": "Render", "lovable.app": "Lovable", "fly.dev": "Fly.io",
                "github.io": "GitHub Pages", "surge.sh": "Surge", "workers.dev": "Cloudflare Workers", "glitch.me": "Glitch",
                "replit.app": "Replit", "herokuapp.com": "Heroku"}
SERVER_HOSTING = {"vercel": "Vercel", "netlify": "Netlify", "cloudflare": "Cloudflare (proxy)", "hcdn": "Hostinger",
                  "litespeed": "", "github.com": "GitHub Pages"}
TWO_LABEL = {"com.br", "net.br", "org.br", "app.br", "ia.br", "co.uk", "org.uk", "com.ar", "com.mx", "com.co", "com.pt",
             "co.in", "com.au", "co.za", "com.tr", "co.id", "com.pk",
             "br.com", "us.com", "uk.com", "eu.com", "de.com", "sa.com", "za.com"}
STATES = ("on", "warn", "chg", "down", "off", "nc")
SEEN_AS_IMAGE = ("browser", "capture", "third-party-image")
REVIEWED_VIA = SEEN_AS_IMAGE + ("third-party-record", "check-only", "")
TRIAGE_REASONS = ("official", "other-brand", "other-country", "legit-third-party", "study-or-demo", "parked",
                  "no-site", "stale", "not-checkable", "over-cap", "duplicate", "other")


_RUN = {}


def die(msg):
    if _RUN:
        run_log(_RUN["case"], "build.py", _RUN["t0"], {}, error=msg)
    sys.exit("build: " + msg)


# ---------- what may enter the page as markup ----------
# Text written in case.json is inline HTML, limited to these tags and
# attributes. Everything that comes from a host, an API or a raw file is
# escaped instead. Figures are inline SVG and get their own check.
AUTHORED_TAGS = {"a", "b", "strong", "em", "i", "code", "span", "br", "p", "ul", "ol", "li", "small", "sub", "sup", "div",
                 "table", "thead", "tbody", "tr", "th", "td", "h3", "h4", "dl", "dt", "dd", "abbr", "kbd"}
AUTHORED_ATTRS = {"class", "href", "title", "colspan", "rowspan", "lang", "target", "rel"}
SVG_REFUSED = {"script", "foreignobject", "iframe", "object", "embed", "style", "a", "audio", "video", "animate", "set"}


class _Authored(HTMLParser):
    def __init__(self, where, check_link):
        super().__init__(convert_charrefs=True)
        self.where, self.check_link = where, check_link

    def handle_starttag(self, tag, attrs):
        if tag not in AUTHORED_TAGS:
            die(f"tag <{tag}> is not allowed in {self.where}. Allowed: {', '.join(sorted(AUTHORED_TAGS))}")
        for name, value in attrs:
            if name not in AUTHORED_ATTRS:
                die(f"attribute '{name}' is not allowed on <{tag}> in {self.where}")
            if name == "href":
                self.check_link(value or "", self.where, True)

    handle_startendtag = handle_starttag


class _Svg(HTMLParser):
    def __init__(self, where):
        super().__init__(convert_charrefs=True)
        self.where = where

    def handle_starttag(self, tag, attrs):
        if tag in SVG_REFUSED:
            die(f"<{tag}> is not allowed in {self.where}")
        for name, value in attrs:
            v = re.sub(r"\s+", "", value or "").lower()
            if name.startswith("on"):
                die(f"event attribute '{name}' is not allowed in {self.where}")
            if "javascript:" in v or "data:text/html" in v:
                die(f"script URL in attribute '{name}' of {self.where}")
            if name in ("href", "xlink:href", "src") and not (v.startswith("#") or v.startswith("data:image/")):
                die(f"{self.where}: '{name}' may only point inside the file or to an embedded image")

    handle_startendtag = handle_starttag


def read_svg(path, where):
    svg = open(path, encoding="utf-8").read()
    if "<svg" not in svg:
        die(f"{where} is not an SVG file")
    svg = svg[svg.index("<svg"):]
    _Svg(where).feed(svg)
    return svg


def parse_iso(s):
    """ISO 8601 as the public APIs write it: 'Z' suffix, any number of
    fractional digits. Naive values are taken as UTC."""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::(\d{2}))?(?:\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?$", s.strip())
    if not m:
        die(f"cannot read the date '{s}'")
    tz = m.group(4) or "+00:00"
    tz = "+00:00" if tz == "Z" else tz if ":" in tz else tz[:3] + ":" + tz[3:]
    return datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:{m.group(3) or '00'}{tz}")


# ---------- colour ----------
def _rgb(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def mix(a, b, t):
    """a moved towards b by t (0..1)."""
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(_rgb(a), _rgb(b)))


def contrast(a, b):
    def lum(c):
        v = [x / 255 for x in _rgb(c)]
        v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def theme(case):
    t = {"accent": "#1F4FD8", "warn": "#E8710A", "ok": "#188038", "bg": "#F6F8FA", "card": "#FFFFFF",
         "ink": "#1F2328", "ink2": "#57606A", "rule": "#E3E6EC", "rule2": "#CBD2DC",
         "font_family": 'system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif',
         "mono_family": 'ui-monospace,SFMono-Regular,Menlo,Consolas,monospace', "font_css_url": ""}
    t.update(case.get("theme", {}))
    for k, v in t.items():
        if k in ("font_family", "mono_family"):
            if re.search(r"[<>{};]", v):
                die(f"theme.{k} has a character that does not belong in a font list")
        elif k not in ("font_css_url", "logo") and not re.match(r"^#[0-9A-Fa-f]{6}$", str(v)):
            die(f"theme.{k} must be a #RRGGBB colour, got '{v}'")
    for k in ("accent", "warn", "ok"):
        t.setdefault(k + "_ink", mix(t[k], "#000000", 0.42))
        t.setdefault(k + "_tint", mix(t[k], "#FFFFFF", 0.92))
    t.setdefault("accent_soft", mix(t["accent"], "#FFFFFF", 0.80))
    t.setdefault("accent_mid", mix(t["accent"], "#FFFFFF", 0.38))
    for k in ("accent", "accent_ink", "warn_ink", "ok_ink", "ink2"):
        if contrast(t[k], t["card"]) < 4.5:
            die(f"theme.{k} ({t[k]}) has contrast {contrast(t[k], t['card']):.2f} on the card colour, below 4.5. "
                "The accent carries white text on buttons and coloured text on the card, so pick a darker one.")
    for k in ("accent", "warn", "ok"):
        if contrast(t[k + "_ink"], t[k + "_tint"]) < 4.5:
            die(f"theme.{k}_ink ({t[k + '_ink']}) has contrast {contrast(t[k + '_ink'], t[k + '_tint']):.2f} on theme.{k}_tint, below 4.5")
    if t["font_css_url"] and not t["font_css_url"].startswith("https://"):
        die("theme.font_css_url must be an https URL")
    return t


# ---------- raw evidence ----------
def read_tsv(path):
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
                c = line.split("\t")
                rows.append(dict(zip(header, c + [""] * (len(header) - len(c)))))
    return meta, rows


def free_suffix(host, extra):
    for s in list(FREE_HOSTING) + list(extra):
        if host.endswith("." + s):
            return s
    return ""


def registrable(host, extra, extra_suffixes=()):
    if free_suffix(host, extra):
        return ""
    lab = host.split(".")
    two = ".".join(lab[-2:])
    n = 3 if two in TWO_LABEL or two in set(extra_suffixes) else 2
    return ".".join(lab[-n:])


def state(c, L, rd=None):
    """(state, sentence) from one raw check row and, when there is one, the RDAP row of its domain."""
    code, perr = c["code"], c["platform_error"]
    rd_status, rd_ns = (rd or {}).get("status", ""), (rd or {}).get("nameservers", "")
    if "suspended" in c["ns"] or "suspended" in rd_ns:
        return "down", L["why_dns_suspended"]
    if c["dns"] == "lookup-failed":
        return "nc", L["why_lookup_failed"]
    held = "client hold" in rd_status or "server hold" in rd_status
    if not c["dns"]:
        return ("down", L["why_registrar_hold"]) if held else ("off", L["why_no_address"])
    if not code.isdigit():
        return ("down", L["why_registrar_hold"]) if held else ("off", L["why_no_connection"].format(reason=code or "-"))
    # The warning text comes from the network in front of the site. It says the
    # page is being intercepted there, not that the site is gone.
    if perr.startswith("phishing-warning") or re.search(r"suspected phishing", c["title"], re.I):
        return "warn", L["why_phishing_warning"].format(code=code)
    if code in ("520", "521", "522", "523", "525", "526", "530"):
        return "off", L["why_origin_down"].format(code=code)
    if "DEPLOYMENT_DISABLED" in perr or "DEPLOYMENT_NOT_FOUND" in perr:
        return "down", L["why_platform_error"].format(code=code, error=perr)
    if code == "404" and c["server"].lower() == "netlify":
        return "down", L["why_netlify_404"]
    if c["location"] == "/blocked":
        return "down", L["why_blocked_redirect"]
    if code in ("301", "302", "303", "307", "308"):
        return "on", L["why_redirect"].format(code=code, to=re.sub(r"^https?://", "", c["location"]))
    return "on", L["why_http"].format(code=code)


def run_log(case_dir, script, t0, stats, outputs=(), error=""):
    """One line in the case's runs.jsonl, same shape the hunt scripts write."""
    entry = {"kind": "run", "script": script, "args": sys.argv[1:], "started_at": t0.isoformat(),
             "ended_at": datetime.now(timezone.utc).astimezone().replace(microsecond=0).isoformat(),
             "duration_s": round((datetime.now(timezone.utc).astimezone() - t0).total_seconds(), 1),
             "exit": 1 if error else 0, "stats": stats, "outputs": [{"file": os.path.relpath(o, case_dir), "rows": None} for o in outputs]}
    if error:
        entry["error"] = error[:300]
    try:
        with open(os.path.join(case_dir, "runs.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


# ---------- charts ----------
def bars(slug, title, desc, items, T):
    row, top, x0, maxw = 34, 14, 196, 300
    hgt = top + row * len(items) + 10
    mx = max(v for _, v in items)
    o = [f'<svg class="dg" viewBox="0 0 560 {hgt}" role="img" aria-labelledby="{slug}-t {slug}-d">',
         f'<title id="{slug}-t">{E(title)}</title><desc id="{slug}-d">{E(desc)}</desc>',
         f'<line x1="{x0}" y1="{top - 4}" x2="{x0}" y2="{hgt - 8}" stroke="{T["rule2"]}" stroke-width="1"/>']
    for i, (lab, v) in enumerate(items):
        y, w, f = top + i * row, round(maxw * v / mx), i == 0
        o.append(f'<text x="{x0 - 12}" y="{y + 17}" text-anchor="end" font-size="{13 if len(lab) < 24 else 11.5}" font-weight="{700 if f else 500}" fill="{T["ink"]}">{E(lab)}</text>')
        o.append(f'<rect x="{x0}" y="{y + 3}" width="{w}" height="20" rx="3" fill="{T["accent"] if f else "#C9CFDA"}"/>')
        o.append(f'<text x="{x0 + w + 10}" y="{y + 18}" font-size="14" font-weight="800" fill="{T["accent"] if f else T["ink"]}">{v}</text>')
    return "".join(o) + "</svg>"


def ranked(counter, other_label):
    big = sorted(((k, v) for k, v in counter.items() if v > 1), key=lambda kv: (-kv[1], kv[0]))
    small = sum(v for v in counter.values() if v == 1)
    if not big:
        return sorted(counter.items(), key=lambda kv: kv[0])
    return big + ([(other_label, small)] if small else [])


def timeline(rows, check_day, window, hl_family, T, L, fmt_day, fmt_short):
    """One row per domain, a dot on its registration date. Dates before the
    window are drawn in a narrow column on the left, with their own label."""
    d1 = check_day + timedelta(days=5)
    d0 = check_day - timedelta(days=window)
    xa, xb0, xb1 = 372, 420, 1092
    row, top = 22, 58
    hgt = top + row * len(rows) + 22
    yb = hgt - 14

    def X(d):
        return xa if d < d0 else xb0 + (d - d0).days / (d1 - d0).days * (xb1 - xb0)
    o = [f'<svg class="dg" viewBox="0 0 1120 {hgt}" role="img" aria-labelledby="tl-t tl-d">',
         f'<title id="tl-t">{E(L["tl_title"])}</title><desc id="tl-d">{E(L["tl_desc"])}</desc>',
         f'<rect x="{xb0}" y="34" width="{xb1 - xb0}" height="{yb - 34}" fill="{T["accent_tint"]}"/>',
         f'<text x="{xa}" y="28" text-anchor="middle" font-size="12" font-weight="600" fill="{T["ink2"]}">{E(L["tl_before"])}</text>']
    m = date(d0.year, d0.month, 1)
    while m <= check_day:
        if m >= d0:
            x = X(m)
            o.append(f'<line x1="{x:.0f}" y1="34" x2="{x:.0f}" y2="{yb}" stroke="{T["accent_soft"]}" stroke-width="1"/>')
            o.append(f'<text x="{x + 5:.0f}" y="28" font-size="12" font-weight="700" fill="{T["ink"]}">{m.month:02d}/{m.year}</text>')
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    xs = X(check_day)
    o.append(f'<line x1="{xs:.0f}" y1="34" x2="{xs:.0f}" y2="{yb}" stroke="{T["warn_ink"]}" stroke-width="1.5" stroke-dasharray="4 3"/>')
    o.append(f'<text x="{xs - 6:.0f}" y="{yb + 12}" text-anchor="end" font-size="11" font-weight="700" fill="{T["warn_ink"]}">{E(L["tl_check"].format(day=fmt_day(check_day)))}</text>')
    for i, r in enumerate(rows):
        y, d = top + i * row, r["day"]
        fam = bool(hl_family) and r["fam"] == hl_family
        x = X(d)
        o.append(f'<line x1="336" y1="{y}" x2="{xb1}" y2="{y}" stroke="#EEF0F4" stroke-width="1"/>')
        o.append(f'<text x="328" y="{y + 4}" text-anchor="end" font-size="12" font-family="{E(T["mono_family"])}" font-weight="{600 if fam else 400}" fill="{T["accent_ink"] if fam else T["ink"]}">{E(r["h"])}</text>')
        o.append(f'<circle cx="{x:.1f}" cy="{y}" r="7" fill="{T["accent"] if fam else "#8994A9"}" stroke="#fff" stroke-width="2"/>')
        lab = fmt_day(d) if d < d0 else fmt_short(d)
        near = x + 190 >= xs  # close to the check line: labels go to the left of the dot
        o.append(f'<text x="{x - 13 if near else x + 13:.1f}" y="{y + 4}" text-anchor="{"end" if near else "start"}" font-size="12" font-weight="700" fill="{T["ink"]}">{lab}</text>')
        if r["st"] == "on":
            gap = 20 + 7.2 * len(lab)
            o.append(f'<text x="{x - gap if near else x + gap:.1f}" y="{y + 4}" text-anchor="{"end" if near else "start"}" font-size="11" font-weight="700" fill="{T["warn_ink"]}">{E(L["tl_on"])}</text>')
    return "".join(o) + "</svg>"


# ---------- build ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case")
    ap.add_argument("--out")
    a = ap.parse_args()
    cdir = os.path.abspath(a.case)
    _RUN.update(case=cdir, t0=datetime.now(timezone.utc).astimezone().replace(microsecond=0))
    case = json.load(open(os.path.join(cdir, "case.json"), encoding="utf-8"))
    meta = case.get("meta", {})
    lang = meta.get("lang", "pt-BR")
    lpath = os.path.join(ASSETS, f"labels.{lang}.json")
    if not os.path.exists(lpath):
        die(f"no labels for '{lang}'. Copy assets/labels.pt-BR.json to labels.{lang}.json and translate it.")
    L = json.load(open(lpath, encoding="utf-8"))
    L.update(case.get("labels", {}))
    T = theme(case)
    raw = os.path.join(cdir, "evidence", "raw")
    extra_free = case.get("free_hosting", [])

    cmeta, crows = read_tsv(os.path.join(raw, "check.tsv"))
    if "checked_at" not in cmeta:
        die("evidence/raw/check.tsv has no '# checked_at=' line. Produce it with probe.py.")
    checked = parse_iso(cmeta["checked_at"])
    tz = checked.tzinfo
    off = tz.utcoffset(None)
    hrs = off.total_seconds() / 3600
    # the label always follows the offset of check.tsv, so it cannot disagree with the hours shown
    tz_label = "UTC" if hrs == 0 else f"GMT{hrs:+g}"
    pt = lang.lower().startswith("pt")

    def fmt_day(d):
        return f"{d.day:02d}/{d.month:02d}/{d.year}" if pt else d.isoformat()

    def fmt_short(d):
        return f"{d.day:02d}/{d.month:02d}" if pt else f"{d.month:02d}-{d.day:02d}"

    def fmt_time(d):
        return f"{d.hour:02d}h{d.minute:02d}" if pt else f"{d.hour:02d}:{d.minute:02d}"

    def local(iso):
        return parse_iso(iso).astimezone(tz)

    CHK = {r["host"]: r for r in crows}
    RDAP, RDAP_ALL = {}, {}
    p = os.path.join(raw, "rdap.tsv")
    if os.path.exists(p):
        for r in read_tsv(p)[1]:
            RDAP_ALL[r["domain"]] = r
            if r["registered_at_utc"]:
                RDAP[r["domain"]] = r
    EXACT = {}
    p = os.path.join(raw, "urlscan-exact.tsv")
    if os.path.exists(p):
        EXACT = {r["host"]: r for r in read_tsv(p)[1]}
    CAPT = {}
    p = os.path.join(raw, "capture.tsv")
    if os.path.exists(p):
        CAPT = {r["host"]: r for r in read_tsv(p)[1]}
    TRIAGE = []
    p = os.path.join(cdir, "triage.tsv")
    if os.path.exists(p):
        TRIAGE = read_tsv(p)[1]
    SCAN = {}
    p = os.path.join(raw, "urlscan-hosts.tsv")
    if os.path.exists(p):
        SCAN = {r["host"]: r for r in read_tsv(p)[1]}
    scan_base = meta.get("scan_result_url", "https://urlscan.io/result/{id}/")
    if urlparse(scan_base).scheme not in ("http", "https") or "{id}" not in scan_base:
        die("meta.scan_result_url must be an http(s) URL with {id}")
    extra_suffixes = case.get("extra_public_suffixes", [])

    # A suspect address must never become a link. Every URL that the page
    # turns into a link is checked against the hosts of the case.
    suspects = {h["host"].lower() for h in case.get("hosts", [])} | {d["host"].lower() for d in case.get("discarded", [])} | \
        {r["host"].lower() for r in TRIAGE if r.get("reason") != "official"}
    suspect_domains = {registrable(s, extra_free, extra_suffixes) for s in suspects} - {""}

    def check_link(u, where, allow_fragment=False):
        if allow_fragment and u.startswith("#"):
            return u
        pu = urlparse(u)
        host = (pu.hostname or "").lower()
        if pu.scheme not in ("http", "https") or not host:
            die(f"{where}: '{u}' is not an http(s) link" + (" or a #section link" if allow_fragment else ""))
        for s in suspects | suspect_domains:
            if host == s or host.endswith("." + s):
                die(f"{where}: '{u}' points at a host of the case ({s}). Suspect addresses are written as text, never linked. "
                    "Link the third-party capture or report instead.")
        return u

    groups = case.get("groups") or DEFAULT_GROUPS
    if [g["id"] for g in groups] != list(range(1, len(groups) + 1)):
        die("groups must have ids 1..n in order, strongest evidence first")

    def number_on(c, wanted):
        """Colour of the number drawn on a group colour. A colour written in
        case.json must reach 4.5 as it is. Otherwise white or the ink is
        picked, whichever reads better, and a group colour that sits in the
        middle, where neither reaches 4.5, is darkened until white does."""
        if wanted:
            if contrast(c, wanted) < 4.5:
                die(f"groups: the number colour {wanted} has contrast {contrast(c, wanted):.2f} on {c}, below 4.5")
            return c, wanted
        on = max(("#FFFFFF", T["ink"]), key=lambda o: contrast(c, o))
        while contrast(c, on) < 4.5:
            c, on = mix(c, "#000000", 0.06), "#FFFFFF"
        return c, on

    def col(v):
        v = T.get(v, v)
        if not re.match(r"^#[0-9A-Fa-f]{6}$", v):
            die(f"groups: colours must be #RRGGBB or a theme key, got '{v}'")
        return v
    G = {}
    for g in groups:
        c, on = number_on(col(g["color"]), col(g["on"]) if g.get("on") else None)
        G[g["id"]] = {"n": g.get("name") or L[g["key"]], "c": c, "t": col(g["tint"]), "i": col(g["ink"]), "b": on, "conf": bool(g.get("confirmed")), "live": bool(g.get("live")), "gone": bool(g.get("gone"))}
        if contrast(G[g["id"]]["i"], G[g["id"]]["t"]) < 4.5:
            die(f"group {g['id']}: its label colour does not reach 4.5 contrast on its tint")
    types = case.get("types") or {"unknown": {"name": L["type_unknown"], "desc": ""}}
    types.setdefault("unknown", {"name": L["type_unknown"], "desc": ""})
    origins = case.get("origins") or {"initial": L["orig_initial"], "name": L["orig_name"], "fingerprint": L["orig_fingerprint"], "certificate": L["orig_certificate"]}
    origin_base = case.get("origin_base", "initial")
    fams = case.get("families", {})
    reg_short = case.get("registrar_short", {})

    def shot_src(rel):
        path = os.path.join(cdir, rel)
        if not os.path.exists(path):
            die(f"shot not found: {rel}")
        mime = mimetypes.guess_type(path)[0] or "image/png"
        return f"data:{mime};base64," + base64.b64encode(open(path, "rb").read()).decode()

    hosts, seen = [], set()
    for h in case.get("hosts", []):
        name = h["host"].lower()
        if name in seen:
            die(f"duplicated host: {name}")
        seen.add(name)
        if name not in CHK:
            die(f"{name} is in case.json but not in evidence/raw/check.tsv. Run probe.py again.")
        for key, table in (("group", G), ("type", types), ("origin", origins)):
            if h.get(key) not in table:
                die(f"{name}: unknown {key} '{h.get(key)}'")
        if h.get("family") and h["family"] not in fams:
            die(f"{name}: unknown family '{h['family']}'")
        c = CHK[name]
        fs = free_suffix(name, extra_free)
        dom = registrable(name, extra_free, extra_suffixes)
        st, why = state(c, L, RDAP_ALL.get(dom))
        manual = False
        if h.get("state_override"):
            st, why, manual = h["state_override"]["state"], h["state_override"]["note"], True
            if st not in STATES:
                die(f"{name}: state_override.state must be one of {', '.join(STATES)}")
        if G[h["group"]]["conf"] and not h.get("proof"):
            die(f"{name}: a confirmed host needs 'proof' (what shows the impersonation and where to see it)")
        rd = RDAP.get(dom)
        # How the page was looked at. A confirmed host must have been seen as an
        # image: in the browser, in a capture made here, or in a third-party screenshot.
        via = h.get("reviewed_via", "browser" if h.get("opened") else "")
        if via not in REVIEWED_VIA:
            die(f"{name}: reviewed_via must be one of {', '.join(v or '(empty)' for v in REVIEWED_VIA)}")
        if G[h["group"]]["conf"] and via not in SEEN_AS_IMAGE:
            die(f"{name}: a confirmed host needs reviewed_via browser, capture or third-party-image. "
                "A title or a record does not show what was on the page.")
        if via == "capture" and not CAPT.get(name, {}).get("shot"):
            die(f"{name}: reviewed_via is 'capture' but evidence/raw/capture.tsv has no screenshot for it. Run capture.py.")
        if h.get("highlight") and str(EXACT.get(name, {}).get("public_scans", "")) != "0":
            die(f"{name}: 'highlight' says no public capture exists, and evidence/raw/urlscan-exact.tsv does not show zero scans for it. "
                "Run urlscan_search.py --exact over the hosts you want to highlight.")
        if G[h["group"]]["gone"] and st == "on" and not manual:
            # The analyst placed it among the hosts that no longer show the scam, and the
            # server still answers: what it answers now is something else.
            st, why = "chg", L["why_changed"].format(was=why)
        if G[h["group"]].get("live") and st not in ("on", "warn"):
            die(f"{name}: group {h['group']} is for hosts that answer, and the check says it does not. Move it to the group for hosts that no longer answer.")
        hosp, hb = h.get("hosting", ""), h.get("hosting_basis", "")
        if hosp and not hb:
            die(f"{name}: 'hosting' needs 'hosting_basis' (how it was identified)")
        if not hosp:
            srv = c["server"].lower()
            if fs in FREE_HOSTING:
                hosp, hb = FREE_HOSTING[fs], L["basis_suffix"].format(suffix=fs)
            else:
                for k, v in SERVER_HOSTING.items():
                    if v and k in srv:
                        hosp, hb = v, L["basis_server"].format(server=c["server"])
        d = {"h": name, "g": h["group"], "st": st, "estado": why, "manual": manual, "orig": h["origin"], "tipo": h["type"],
             "visto": h.get("seen") or L["not_seen"], "prova": h.get("proof", ""), "aberto": via in ("browser", "capture"), "via": via,
             "hosp": hosp, "hb": hb, "fam": h.get("family", ""), "free": bool(fs), "act": bool(h.get("list_as_active")),
             "hl": bool(h.get("highlight")), "ev": [check_link(u, f"{name}: evidence") for u in h.get("evidence", [])], "nota": h.get("note", ""),
             "chk": {"dns": "" if c["dns"] == "lookup-failed" else c["dns"], "fail": c["dns"] == "lookup-failed", "ns": c["ns"],
                     "code": c["code"], "loc": c["location"], "srv": c["server"], "xv": c["platform_error"], "tt": c["title"]},
             "shots": [{"c": s["caption"], "src": shot_src(s["file"])} for s in h.get("shots", [])]}
        if rd:
            t = local(rd["registered_at_utc"])
            reg = reg_short.get(rd["registrar"], rd["registrar"])
            # some registries answer with a date and no registrar
            d.update(reg=reg, criado=t.date().isoformat(),
                     rd={"d": dom, "t": f"{fmt_day(t)}, {fmt_time(t)}", "reg": rd["registrar"] or L["no_data"], "ns": rd["nameservers"], "k": t.isoformat()})
            d["regTxt"], d["criadoTxt"] = reg or L["no_data"], fmt_day(t)
        else:
            undated = RDAP_ALL.get(dom, {}).get("registrar", "")
            d.update(reg=reg_short.get(undated, undated), criado="", rd=None,
                     regTxt=reg_short.get(undated, undated) or (L["na_free"] if fs else L["no_data"]), criadoTxt=L["na_short"] if fs else L["no_data"])
        sc = SCAN.get(name)
        if sc:
            t = local(sc["time"])
            d["scan"] = {"id": sc["id"], "title": sc["title"], "t": f"{fmt_day(t)}, {fmt_time(t)}", "ip": sc["ip"], "asn": sc["asn"],
                         "u": scan_base.format(id=quote(sc["id"], safe=""))}
        else:
            d["scan"] = None
        le = h.get("last_evidence", {})
        d["data"] = le.get("date", "")
        d["dlabel"] = fmt_day(date.fromisoformat(le["date"])) if le.get("date") else L["no_data"]
        d["fonte"] = le.get("source", "")
        hosts.append(d)
    if not hosts:
        die("case.json has no hosts")
    hosts.sort(key=lambda x: (x["g"], x["h"]))
    by = {x["h"]: x for x in hosts}

    # sectors of the radar: the three most common hostings, then the rest
    hc = Counter(x["hosp"] for x in hosts if x["hosp"])
    top3 = [k for k, _ in hc.most_common(3)]
    sectors = top3 + [L["sect_other"], L["sect_unknown"]]
    for x in hosts:
        x["sect"] = x["hosp"] if x["hosp"] in top3 else (L["sect_other"] if x["hosp"] else L["sect_unknown"])

    conf = [x for x in hosts if G[x["g"]]["conf"]]
    # A warned host stays in the action list: the warning is shown by a third
    # party, and the site behind it is still up.
    active = [x for x in hosts if x["st"] in ("on", "warn") and (G[x["g"]]["conf"] or x["act"])]
    for x in hosts:
        x["actv"] = x in active
    t_out = [r for r in TRIAGE if r["decision"] == "out"]
    undecided = [r["host"] for r in TRIAGE if r["decision"] not in ("case", "out")]
    if undecided:
        die(f"{len(undecided)} candidates in triage.tsv have no decision, for example {undecided[0]}. Decide them with triage.py.")
    for r in t_out:
        if r["reason"] not in TRIAGE_REASONS:
            die(f"triage.tsv: {r['host']} is out with the unknown reason '{r['reason']}'")
    both = [r["host"] for r in t_out if r["host"] in by]
    if both:
        die(f"{len(both)} hosts are in case.json and marked 'out' in triage.tsv, for example {both[0]}. "
            "Remove them from case.json, or change the decision with triage.py --force.")
    missing = [r["host"] for r in TRIAGE if r["decision"] == "case" and r["host"] not in by]
    if missing:
        die(f"{len(missing)} candidates are marked 'case' in triage.tsv and are not in case.json, for example {missing[0]}. Run seed_case.py.")
    case_discarded = case.get("discarded", [])
    DESC = [{"host": x["host"], "via": x.get("via", ""), "seen": x.get("seen", ""), "why": x["why"]} for x in case_discarded] + \
           [{"host": r["host"], "via": r["sources"], "seen": r["signal"], "why": L["reason_" + r["reason"]] + (": " + r["note"] if r["note"] else "")} for r in t_out]
    # Registration facts belong to the registrable domain. Two hosts under the
    # same domain are one registration, so everything below counts domains.
    dom_hosts = {}
    for x in hosts:
        if x["rd"]:
            dom_hosts.setdefault(x["rd"]["d"], []).append(x)
    dated = sorted((v[0] for v in dom_hosts.values()), key=lambda x: x["rd"]["k"])
    window = int(case.get("recent_days", 90))
    cut = (checked.date() - timedelta(days=window)).isoformat()
    recent = [x for x in dated if x["criado"] >= cut]
    famn = Counter(x["fam"] for x in hosts if x["fam"])
    hosp_conf = Counter(x["hosp"] or L["sect_unknown"] for x in conf)
    reg_all = Counter(x["reg"] for x in dated if x["reg"])

    tok = {"n.total": len(hosts), "n.confirmed": len(conf),
           "n.confirmed_on": sum(x["st"] == "on" for x in conf), "n.confirmed_off": sum(x["st"] in ("down", "off") for x in conf),
           "n.confirmed_nc": sum(x["st"] == "nc" for x in conf),
           "n.confirmed_changed": sum(x["st"] == "chg" for x in conf), "n.changed": sum(x["st"] == "chg" for x in hosts),
           "n.confirmed_down": sum(x["st"] == "down" for x in conf), "n.confirmed_no_address": sum(x["st"] == "off" for x in conf),
           "n.on": sum(x["st"] == "on" for x in hosts), "n.active": len(active), "n.active_free": sum(x["free"] for x in active),
           "n.active_other": sum(not G[x["g"]]["conf"] for x in active), "n.registrar_known": sum(reg_all.values()),
           "n.highlight": sum(x["hl"] for x in hosts), "n.opened": sum(x["aberto"] for x in hosts),
           "n.warn": sum(x["st"] == "warn" for x in hosts), "n.confirmed_warn": sum(x["st"] == "warn" for x in conf),
           "n.active_on": sum(x["st"] == "on" for x in active), "n.active_warn": sum(x["st"] == "warn" for x in active),
           "n.discarded": len(DESC), "search.candidates_total": len(TRIAGE) or len(hosts) + len(DESC),
           "search.triage_case": sum(r["decision"] == "case" for r in TRIAGE), "search.triage_out": len(t_out), "n.dated": len(dated), "n.recent": len(recent), "recent.days": window,
           "recent.since": fmt_day(date.fromisoformat(cut)), "n.families": len(fams), "n.family_max": max(famn.values(), default=0),
           "n.initial": sum(x["orig"] == origin_base for x in hosts), "n.new": sum(x["orig"] != origin_base for x in hosts),
           "n.new_confirmed": sum(x["orig"] != origin_base and G[x["g"]]["conf"] for x in hosts),
           "check.date": fmt_day(checked), "check.day": fmt_day(checked)[:5] if pt else checked.date().isoformat(),
           "check.time": fmt_time(checked), "check.tz": tz_label, "brand": meta.get("brand", "")}
    for k in TRIAGE_REASONS:
        tok[f"search.triage_out.{k}"] = sum(r["reason"] == k for r in t_out)
    for v in REVIEWED_VIA:
        tok[f"n.reviewed.{v or 'none'}"] = sum(x["via"] == v for x in hosts)
    for g in G:
        tok[f"n.group.{g}"] = sum(x["g"] == g for x in hosts)
        tok[f"n.on.group.{g}"] = sum(x["g"] == g and x["st"] == "on" for x in hosts)
    for k in types:
        tok[f"n.type.{k}"] = sum(x["tipo"] == k for x in conf)
    for k in origins:
        tok[f"n.origin.{k}"] = sum(x["orig"] == k for x in hosts)
    for k in fams:
        tok[f"n.family.{k}"] = famn.get(k, 0)
    for name, cnt in (("hosting", hosp_conf), ("registrar", reg_all)):
        if cnt:
            k, v = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[0]
            tok[f"top.{name}.name"], tok[f"top.{name}.n"] = k, v
    # coverage of the searches, straight from what the scripts wrote
    p = os.path.join(raw, "names-stats.json")
    if os.path.exists(p):
        s = json.load(open(p, encoding="utf-8"))
        tok["search.names_domains"], tok["search.names_freehost"] = s["domains"], s["free_hosting"]
    p = os.path.join(raw, "dns-domains.tsv")
    if os.path.exists(p):
        rows = read_tsv(p)[1]
        c = Counter("address" if r["status"] == "NOERROR" and r["a_records"] else "no_address" if r["status"] == "NOERROR" else r["status"].lower() for r in rows)
        tok["search.dns_total"] = len(rows)
        for k in ("address", "no_address", "nxdomain", "servfail", "fail"):
            tok[f"search.dns_{k}"] = c.get(k, 0)
    # free-hosting suffixes answer DNS for any name, so those names are judged by the page request
    p = os.path.join(raw, "probe-freehost.tsv")
    if os.path.exists(p):
        rows = read_tsv(p)[1]
        c = Counter("page" if r["code"].isdigit() and r["code"][0] in "23" else "not_found" if r["code"] == "404" else "other" if r["code"].isdigit() else "no_connection" for r in rows)
        tok["search.free_total"] = len(rows)
        for k in ("page", "not_found", "other", "no_connection"):
            tok[f"search.free_{k}"] = c.get(k, 0)
    p = os.path.join(raw, "crtsh-summary.json")
    if os.path.exists(p):
        s = json.load(open(p, encoding="utf-8"))
        tok.update({"search.crt_patterns": s["patterns"], "search.crt_answered": s["answered"], "search.crt_names": s["names"],
                    "search.crt_names_in_window": s.get("names_in_window", s["names"]),
                    "search.crt_newest": fmt_day(local(s["newest_certificate_utc"])) if s.get("newest_certificate_utc") else L["no_data"]})
    p = os.path.join(raw, "urlscan-queries.json")
    queries = json.load(open(p, encoding="utf-8"))["queries"] if os.path.exists(p) else []
    tok["search.urlscan_queries"] = len(queries)
    tok["search.urlscan_cut"] = sum(q["total"] > q["returned"] for q in queries)

    for k, v in case.get("asserts", {}).items():
        if k not in tok:
            die(f"asserts: unknown token '{k}'")
        if str(tok[k]) != str(v):
            die(f"asserts: {k} is {tok[k]} in the data, the case expects {v}")

    forbid = meta.get("forbid_chars", [])

    PLAIN = {"case.meta.page_title", "case.meta.nav_title", "case.meta.nav_sub", "case.meta.brand", "case.sections.nav"}
    NOT_TEXT = (".id", ".type", ".key", ".file", ".url", ".href", ".cmd", ".origin", ".tone", ".auto", ".forbid_chars",
                ".scan_result_url", ".lang", ".tz_label", ".highlight_family")

    def is_html(where):
        """True for fields the page inserts as markup. The rest is escaped later, by the build or by the page."""
        return not (where == "" or where in PLAIN or where.startswith("case.evidence") or where.endswith(".evidence.label")
                    or where.endswith(NOT_TEXT))

    def sub(s, where=""):
        as_html = is_html(where)

        def rep(m):
            k = m.group(1).strip()
            if k not in tok:
                die(f"unknown token {{{{{k}}}}} in {where}. Known tokens: {', '.join(sorted(tok))}")
            return E(str(tok[k])) if as_html else str(tok[k])
        out = re.sub(r"\{\{([^{}]+)\}\}", rep, s)
        for ch in forbid if not where.endswith(NOT_TEXT) else ():
            if ch in re.sub(r"<[^>]+>|&[a-z#0-9]+;", "", out):
                die(f"forbidden character '{ch}' in {where}: {out[:90]}")
        if as_html:
            _Authored(where, check_link).feed(out)
        return out

    def walk(o, where):
        if isinstance(o, str):
            return sub(o, where)
        if isinstance(o, list):
            return [walk(x, where) for x in o]
        if isinstance(o, dict):
            return {k: walk(v, f"{where}.{k}") for k, v in o.items()}
        return o
    authored = walk({k: case.get(k) for k in ("meta", "kpis", "caveat", "glossary", "sections", "evidence") if case.get(k) is not None}, "case")
    meta = authored.get("meta", {})
    if not meta.get("title"):
        die("case.json needs meta.title: the conclusion of the page, with the key numbers as {{tokens}}")

    # ---------- evidence registry ----------
    def link(u, l=None):
        return {"u": u, "l": l or re.sub(r"^https?://(www\.|api\.)?", "", u).split("/")[0]}

    def pick(f):
        f = f or {}
        out = hosts
        if "hosts" in f:
            for h in f["hosts"]:
                if h not in by:
                    die(f"evidence filter cites a host that is not in the case: {h}")
            out = [by[h] for h in f["hosts"]]
        if f.get("confirmed"):
            out = [x for x in out if G[x["g"]]["conf"]]
        if "group" in f:
            out = [x for x in out if x["g"] in f["group"]]
        if "state" in f:
            out = [x for x in out if x["st"] == f["state"]]
        if "origin" in f:
            out = [x for x in out if x["orig"] == f["origin"]]
        if "family" in f:
            out = [x for x in out if x["fam"] == f["family"]]
        if "type" in f:
            out = [x for x in out if x["tipo"] == f["type"]]
        if f.get("active"):
            out = [x for x in out if x in active]
        if f.get("highlight"):
            out = [x for x in out if x["hl"]]
        if f.get("opened"):
            out = [x for x in out if x["aberto"]]
        if f.get("new"):
            out = [x for x in out if x["orig"] != origin_base]
        return out
    stn = {"on": L["st_on"], "warn": L["st_warn"], "chg": L["st_chg"], "down": L["st_down"], "off": L["st_off"], "nc": L["st_nc"]}
    vian = {v: L["via_" + (v or "none").replace("-", "_")] for v in REVIEWED_VIA}

    def code_txt(c):
        return L["no_request"] if not c["dns"] else c["code"]

    def auto(kind, f):
        lst = pick(f)
        if kind == "check":
            return {"cols": L["cols_check"], "rows": [[x["h"], stn[x["st"]], L["lookup_failed"] if x["chk"]["fail"] else x["chk"]["dns"] or L["no_address"], code_txt(x["chk"]), x["chk"]["loc"],
                                                       x["chk"]["srv"], x["chk"]["xv"], x["chk"]["tt"]] for x in lst]}
        if kind == "hosting":
            return {"cols": L["cols_hosting"], "rows": [[x["h"], x["hosp"] or L["sect_unknown"], x["hb"], x["rd"]["reg"] if x["rd"] else x["regTxt"]] for x in lst]}
        if kind == "registration":
            picked = {x["h"] for x in lst}
            return {"cols": L["cols_registration"], "rows": [[x["rd"]["d"], ", ".join(y["h"] for y in dom_hosts[x["rd"]["d"]] if y["h"] in picked), x["rd"]["t"], x["rd"]["reg"], x["rd"]["ns"]]
                                                            for x in dated if any(y["h"] in picked for y in dom_hosts[x["rd"]["d"]])]}
        if kind == "proof":
            return {"cols": L["cols_proof"], "rows": [[x["h"], x["prova"], x["visto"], [link(u) for u in x["ev"]]] for x in lst]}
        if kind == "types":
            return {"cols": L["cols_types"], "rows": [[x["h"], types[x["tipo"]]["name"], x["visto"]] for x in sorted(lst, key=lambda x: x["tipo"])]}
        if kind == "list":
            return {"cols": L["cols_list"], "rows": [[x["h"], f'{x["g"]}. {G[x["g"]]["n"]}', stn[x["st"]], x["visto"]] for x in lst]}
        if kind == "titles":
            return {"cols": L["cols_titles"], "rows": [[x["h"], x["scan"]["title"], x["scan"]["t"], link(x["scan"]["u"])] for x in lst if x["scan"]]}
        if kind == "families":
            return {"cols": L["cols_families"], "rows": [[v["name"], v.get("common", ""), famn.get(k, 0), sum(x["fam"] == k and x["st"] == "on" for x in hosts)] for k, v in fams.items()]}
        if kind == "sources":
            c = Counter(x["fonte"] or L["no_data"] for x in lst)
            return {"cols": L["cols_sources"], "rows": [[k, v] for k, v in sorted(c.items(), key=lambda kv: -kv[1])]}
        if kind == "queries":
            return {"cols": L["cols_queries"], "rows": [[q["label"], q["query"], q["returned"], q["total"]] for q in queries]}
        if kind == "discarded":
            return {"cols": L["cols_discarded"], "rows": [[x["host"], x["via"], x["seen"], x["why"]] for x in DESC]}
        if kind == "triage":
            return {"cols": L["cols_triage"], "rows": [[L["triage_in_case"], tok["search.triage_case"]]] +
                    [[L["reason_" + k], tok[f"search.triage_out.{k}"]] for k in TRIAGE_REASONS if tok[f"search.triage_out.{k}"]]}
        if kind == "noscan":
            return {"cols": L["cols_noscan"], "rows": [[x["h"], EXACT.get(x["h"], {}).get("public_scans", L["no_data"]), stn[x["st"]], x["visto"]] for x in lst]}
        if kind == "reviewed":
            return {"cols": L["cols_reviewed"], "rows": [[x["h"], f'{x["g"]}. {G[x["g"]]["n"]}', vian[x["via"]], x["prova"]] for x in lst]}
        die(f"unknown auto table '{kind}'")

    how_check = {"h": L["ev_how_check_h"], "p": [sub(L["ev_how_check_p"])], "cmd": L["ev_how_check_cmd"]}
    how_class = {"h": L["ev_how_class_h"], "ul": L["ev_how_class_ul"]}
    EVD = {
        "base": {"t": sub(L["ev_base_t"]), "items": [{"h": L["ev_base_h1"], "p": [sub(L["ev_base_p1"])]},
                                                   {"h": L["ev_base_h2"], "table": auto("sources", {})}] +
                 ([{"h": L["ev_base_h3"], "table": auto("queries", {})}] if queries else [])},
        "confirmed": {"t": sub(L["ev_conf_t"]), "items": [{"h": L["ev_conf_h1"], "p": [L["ev_conf_p1"]]}, {"h": L["ev_conf_h2"], "table": auto("proof", {"confirmed": True})}]},
        "state": {"t": sub(L["ev_state_t"]), "items": [how_check, how_class, {"h": L["ev_raw_h"], "table": auto("check", {})}]},
        "state-confirmed": {"t": sub(L["ev_state_conf_t"]), "items": [how_check, how_class, {"h": L["ev_raw_h"], "table": auto("check", {"confirmed": True})}]},
        "state-on": {"t": sub(L["ev_state_on_t"]), "items": [how_check, how_class, {"h": L["ev_raw_h"], "table": auto("check", {"state": "on"})}]},
        "hosting": {"t": sub(L["ev_hosting_t"]), "items": [{"h": L["ev_hosting_h1"], "p": [sub(L["ev_hosting_p1"])]}, {"h": L["ev_host_by_host"], "table": auto("hosting", {"confirmed": True})}]},
        "hosting-active": {"t": sub(L["ev_hosting_act_t"]), "items": [{"h": L["ev_hosting_h1"], "p": [sub(L["ev_hosting_p1"])]}, {"h": L["ev_host_by_host"], "table": auto("hosting", {"active": True})}]},
        "registration": {"t": sub(L["ev_reg_t"]), "items": [{"h": L["ev_reg_h1"], "p": [sub(L["ev_reg_p1"])], "cmd": L["ev_reg_cmd"]},
                                                            {"h": L["ev_reg_h2"], "table": auto("registration", {})},
                                                            {"h": L["ev_reg_h3"], "p": [sub(L["ev_reg_p3"]) + " " + (", ".join(f"{k} {v}" for k, v in sorted(reg_all.items(), key=lambda kv: (-kv[1], kv[0]))) or L["no_data"]) + "."]}]},
        "types": {"t": L["ev_types_t"], "items": [{"h": L["ev_types_h1"], "p": [L["ev_types_p1"]]}, {"h": L["ev_types_h2"], "table": auto("types", {"confirmed": True})}]},
        "families": {"t": L["ev_fam_t"], "items": [{"h": L["ev_fam_h1"], "p": [L["ev_fam_p1"]]}, {"h": L["ev_fam_h2"], "table": auto("families", {})}]},
        "discarded": {"t": sub(L["ev_disc_t"]), "items": [{"h": L["ev_disc_h1"], "table": auto("discarded", {})}]},
        "opened": {"t": sub(L["ev_opened_t"]), "items": [{"h": x["h"], "p": [x["visto"]], "shots": x["shots"]} for x in hosts if x["aberto"]] or [{"h": L["ev_opened_none_h"], "p": [L["ev_opened_none_p"]]}]},
        "triage": {"t": sub(L["ev_triage_t"]), "items": [{"h": L["ev_triage_h1"], "p": [L["ev_triage_p1"]], "table": auto("triage", {})}]},
        "reviewed": {"t": sub(L["ev_reviewed_t"]), "items": [{"h": L["ev_reviewed_h1"], "p": [L["ev_reviewed_p1"]], "table": auto("reviewed", {"confirmed": True})}]},
    }
    for key, ev in authored.get("evidence", {}).items():
        items = []
        for it in ev["items"]:
            it = dict(it)
            if "auto" in it:
                it["table"] = auto(it.pop("auto"), it.pop("filter", None))
            if "shots_of" in it:
                for h in it["shots_of"]:
                    if h not in by:
                        die(f"evidence '{key}': shots_of cites a host that is not in the case: {h}")
                it["shots"] = [s for h in it.pop("shots_of") for s in by[h]["shots"]]
            if "src" in it:
                it["src"] = [[check_link(u, f"evidence '{key}'"), l] for u, l in it["src"]]
            for row in (it.get("table") or {}).get("rows", []) if "auto" not in it else []:
                for c in row if isinstance(row, list) else []:
                    for one in c if isinstance(c, list) else [c]:
                        if isinstance(one, dict):
                            check_link(one.get("u", ""), f"evidence '{key}' table")
            items.append(it)
        EVD[key] = {"t": ev["title"], "items": items}

    used = set()

    def evb(key, label=None):
        if not key:
            return ""
        if key not in EVD:
            die(f"evidence key '{key}' is used on the page but not defined. Known: {', '.join(sorted(EVD))}")
        used.add(key)
        return f'<button type="button" class="evb" data-ev="{E(key)}">{E(label or L["evidence"])}</button>'

    def evbs(v):
        if not v:
            return ""
        if isinstance(v, str):
            return evb(v)
        return '<span class="evgroup">' + "".join(evb(x["key"], x.get("label")) for x in v) + "</span>"

    # ---------- sections ----------
    def details(lst):
        o = ""
        for d in lst or []:
            body = d.get("html", "")
            if d.get("table"):
                t = d["table"]
                body += '<div class="scrollx"><table class="plain"><thead><tr>' + "".join(f"<th>{c}</th>" for c in t["cols"]) + "</tr></thead><tbody>" + \
                    "".join("<tr>" + "".join(f'<td{" class=h" if i == 0 and t.get("host_col") else ""}>{c}</td>' for i, c in enumerate(r)) + "</tr>" for r in t["rows"]) + "</tbody></table></div>"
            if d.get("list"):
                body += "<ul>" + "".join(f"<li>{x}</li>" for x in d["list"]) + "</ul>"
            if d.get("evidence"):
                body += f"<p>{evbs(d['evidence'])}</p>"
            o += f'<details class="more"><summary><span>{d["summary"]} <small>{d.get("small", "")}</small></span></summary><div class="db">{body}</div></details>'
        return o

    def head(s, n):
        ev = evbs(s.get("evidence"))
        inner = f'<p class="eyebrow"><i>{n:02d}</i> {E(s["nav"])}</p><h2>{s["title"]}</h2>' + (f'<p class="sub">{s["sub"]}</p>' if s.get("sub") else "")
        return f'<div class="head row"><div>{inner}</div>{ev}</div>' if ev else f'<div class="head">{inner}</div>'

    def figure(s):
        f = s.get("figure")
        if not f:
            return ""
        svg = read_svg(os.path.join(cdir, f["file"]), f["file"])
        cap = f'<figcaption>{f.get("caption", "")} {evbs(f.get("evidence"))}</figcaption>' if f.get("caption") or f.get("evidence") else ""
        return f'<figure class="fig"><div class="scrollx"><div style="min-width:{int(f.get("min_width", 900))}px">{svg}</div></div>{cap}</figure>'

    def s_summary(s):
        msgs = "".join(f'<div class="msg"><span class="tag">{m["tag"]}</span><h3>{m["title"]}</h3><p>{m["text"]}</p>{evbs(m.get("evidence"))}</div>' for m in s.get("messages", []))
        o = f'<div class="card trio flush">{msgs}</div>' if msgs else ""
        st = s.get("start")
        if st:
            o += f'<div class="first"><b class="t">{st["title"]}</b>' + "".join(f'<a href="{E(check_link(l["href"], "summary start link", True))}">{l["text"]}</a>' for l in st["links"]) + \
                (f'<span class="dec">{st["decision"]}</span>' if st.get("decision") else "") + "</div>"
        return o

    def s_search(s):
        o = '<div class="card trio flush">' + "".join(
            f'<div><div class="num">{tok["n.origin." + m["origin"]]}</div><h3>{m["title"]}</h3><p>{m["text"]}</p></div>' for m in s.get("methods", [])) + "</div>"
        if tok["n.highlight"]:
            o += f'<div class="figrow gap"><p class="figtitle">{s.get("highlight_title", "")}</p></div>' \
                 f'<div class="tw"><table id="highlight-tb"><thead><tr>{"".join(f"<th>{E(c)}</th>" for c in L["cols_highlight"])}</tr></thead><tbody></tbody></table></div>'
        if DESC:
            o += f'<details class="more"><summary><span>{E(sub(L["discarded_summary"]))} <small>{E(sub(L["discarded_small"]))}</small></span></summary><div class="db">' \
                 f'<div class="tw short"><table class="plain" id="discarded-tb"><thead><tr>{"".join(f"<th>{E(c)}</th>" for c in L["cols_discarded"])}</tr></thead><tbody></tbody></table></div></div></details>'
        return o

    def s_radar(s):
        return f'''<div class="filters" data-filters="radar"></div>
<div class="radar"><div><div class="card stage" id="stage"><div class="ctl" id="ctl">
<button type="button" data-c="in" aria-label="{E(L["zoom_in"])}">+</button><button type="button" data-c="out" aria-label="{E(L["zoom_out"])}">−</button>
<button type="button" data-c="top">{E(L["view_top"])}</button><button type="button" data-c="spin" aria-pressed="true">{E(L["spin"])}</button>
<button type="button" data-c="mode">{E(L["see_2d"])}</button></div></div><p class="hint" id="hint"></p></div>
<aside class="card legend" aria-label="{E(L["legend_aria"])}"><h3>{E(L["how_to_read"])}</h3>
<dl id="lg-rings"><dt>{E(L["lg_ring"])}</dt></dl>
<dl><dt>{E(sub(L["lg_height"]))}</dt>
<dd><span class="bar" style="height:26px;background:var(--warn)"></span>{E(L["st_on"])}</dd>
<dd><span class="bar" style="height:20px;background:var(--accent)"></span>{E(L["st_warn"])}</dd>
<dd><span class="bar" style="height:14px;background:var(--ink2)"></span>{E(L["st_chg"])}</dd>
<dd><span class="bar" style="height:14px;background:var(--ok)"></span>{E(L["st_down"])}</dd>
<dd><span class="bar" style="height:5px"></span>{E(L["lg_off"])}</dd></dl>
<dl id="lg-sect"><dt>{E(sub(L["lg_sector"]))}</dt></dl>
<p>{L["lg_table"].format(href="#" + hosts_id)}</p></aside></div>'''

    def s_flow(s):
        o = figure(s)
        if s.get("breakdown"):
            o += f'<div class="figrow gap"><p class="figtitle">{E(sub(L["types_title"]))}</p>{evb("types")}</div><div class="card" id="types"></div>'
        return o

    def s_active(s):
        return f'<div class="tw"><table id="active-tb"><thead><tr>{"".join(f"<th>{E(c)}</th>" for c in L["cols_active"])}</tr></thead><tbody></tbody></table></div><p class="note">{E(L["no_link_note"])}</p>'

    def s_families(s):
        return '<div class="card" id="fams"></div>'

    def s_infra(s):
        o = ""
        tl = []
        for x in dated:
            same = dom_hosts[x["rd"]["d"]]
            if min(y["g"] for y in same) <= s.get("timeline_max_group", 4):
                tl.append({"h": x["h"] if len(same) == 1 else x["rd"]["d"], "day": date.fromisoformat(x["criado"]),
                           "fam": next((y["fam"] for y in same if y["fam"]), ""), "st": "on" if any(y["st"] == "on" for y in same) else x["st"]})
        if tl:
            o += f'<figure class="fig"><div class="figrow"><p class="figtitle">{E(L["tl_fig"])}</p>{evb("registration")}</div><div class="scrollx"><div style="min-width:900px">' + \
                 timeline(tl, checked.date(), int(s.get("timeline_days", 120)), s.get("highlight_family", ""), T, L, fmt_day, fmt_short) + \
                 f'</div></div><figcaption>{E(sub(L["tl_caption"]).format(n=len(tl)))}</figcaption></figure>'
        cells = ""
        if hosp_conf:
            cells += f'<figure class="fig"><div class="figrow"><p class="figtitle">{E(sub(L["hosting_fig"]))}</p>{evb("hosting")}</div>' + \
                     bars("hosp", sub(L["hosting_fig"]), L["hosting_desc"], ranked(hosp_conf, L["other_one_each"]), T) + f'<figcaption>{E(sub(L["hosting_caption"]))}</figcaption></figure>'
        if reg_all:
            cells += f'<figure class="fig"><div class="figrow"><p class="figtitle">{E(sub(L["registrar_fig"]))}</p>{evb("registration")}</div>' + \
                     bars("reg", sub(L["registrar_fig"]), L["registrar_desc"], ranked(reg_all, L["other_one_each"]), T) + f'<figcaption>{E(sub(L["registrar_caption"]))}</figcaption></figure>'
        return o + (f'<div class="grid g2 gap16">{cells}</div>' if cells else "")

    def s_hosts(s):
        th = "".join(f'<th aria-sort="{"ascending" if k == "g" else "none"}"><button type="button" data-sort="{k}">{E(sub(L[lab]))}</button></th>' if k else f"<th>{E(L[lab])}</th>"
                     for k, lab in (("h", "th_host"), ("g", "th_evidence"), ("st", "th_state"), ("", "th_type"), ("hosp", "th_hosting"), ("criado", "th_registered"), ("data", "th_last")))
        return f'''<div class="filters" data-filters="table"></div>
<div class="tw"><table id="tb"><thead><tr>{th}</tr></thead><tbody></tbody></table>
<div class="empty" id="empty" hidden>{E(L["empty"])} <button class="btn" type="button" data-f="clear">{E(L["clear_filters"])}</button></div></div>'''

    def s_signals(s):
        rows = "".join(f'<tr><td>{r["signal"]}</td><td>{r["text"]}</td><td>{evbs(r.get("evidence"))}</td></tr>' for r in s.get("rows", []))
        return f'<div class="tw"><table class="plain sig"><thead><tr><th>{E(L["th_signal"])}</th><th>{E(L["th_observe"])}</th><th><span class="vh">{E(L["evidence"])}</span></th></tr></thead><tbody>{rows}</tbody></table></div>'

    def s_priorities(s):
        return '<div class="card"><ol class="prios">' + "".join(f'<li><h3>{i["title"]}</h3><p>{i["text"]}</p></li>' for i in s.get("items", [])) + "</ol></div>"

    def s_open(s):
        o = '<div class="grid g2">'
        for g in s.get("groups", []):
            o += f'<div class="card open"><h3>{g["title"]}</h3><ul class="db flat">' + "".join(
                f'<li><b>{i["title"]}</b> {i["text"]} <span class="owner">{i.get("owner") or E(L["no_owner"])}</span></li>' for i in g["items"]) + "</ul></div>"
        return o + "</div>"

    def s_sources(s):
        return '<div class="card"><ul class="refs">' + "".join(
            f'<li><a href="{E(check_link(i["url"], "sources"))}" target="_blank" rel="noopener noreferrer">{i["label"]}</a>{", " + i["date"] if i.get("date") else ""}</li>' for i in s.get("items", [])) + "</ul></div>"

    def s_text(s):
        return figure(s) + (f'<div class="card prose">{s["html"]}</div>' if s.get("html") else "")

    render = {"summary": s_summary, "search": s_search, "radar": s_radar, "flow": s_flow, "active": s_active, "families": s_families,
              "infra": s_infra, "hosts": s_hosts, "signals": s_signals, "priorities": s_priorities, "open": s_open, "sources": s_sources, "text": s_text}
    sections = authored.get("sections", [])
    ids = [s["id"] for s in sections]
    if len(set(ids)) != len(ids) or "top" in ids:
        die("section ids must be unique, and 'top' is reserved")
    for i in ids:
        if not re.match(r"^[a-z][a-z0-9-]*$", i):
            die(f"section id '{i}' must be lowercase letters, digits and hyphens")
    hosts_id = next((s["id"] for s in sections if s["type"] == "hosts"), "")
    if not hosts_id:
        die("the case needs one section of type 'hosts': it is the table version of everything else")
    # the title keeps the item named when the rail shrinks to dots
    nav = f'<li><a href="#top" title="{E(L["overview"])}"><span>{E(L["overview"])}</span></a></li>'
    main_html = ""
    for n, s in enumerate(sections, 1):
        if s["type"] not in render:
            die(f"unknown section type '{s['type']}'")
        nav += f'<li><a href="#{E(s["id"])}" title="{E(s["nav"])}"><span>{E(s["nav"])}</span></a></li>'
        main_html += f'<section id="{E(s["id"])}" data-nav><div class="wrap">{head(s, n)}{render[s["type"]](s)}{details(s.get("details"))}</div></section>\n'

    for k in authored.get("kpis", []):
        if k.get("tone", "") not in ("", "p", "o", "g"):
            die(f"kpi tone must be p, o or g, got '{k['tone']}'")
    kpis = "".join(f'<div class="card kpi {k.get("tone", "")}"><div class="v">{k["value"]}</div><div class="k">{k["label"]}</div><div class="d">{k.get("detail", "")}</div>{evbs(k.get("evidence"))}</div>'
                   for k in authored.get("kpis", []))
    cav = authored.get("caveat")
    gloss = authored.get("glossary", [])
    hero = f'''<header class="hero" id="top" data-nav><div class="wrap">
<p class="kick">{meta.get("kicker", "")}</p><h1>{meta["title"]}</h1><p class="lead">{meta.get("lead", "")}</p>
<div class="grid g{max(2, min(4, len(authored.get("kpis", [])) or 2))} kpis">{kpis}</div>''' + \
        (f'<div class="caveat">{cav["html"]} {evbs(cav.get("evidence"))}</div>' if cav else "") + \
        (f'<details class="more"><summary><span>{E(L["glossary"])} <small>{L["glossary_small"].format(n=len(gloss))}</small></span></summary><div class="db"><dl class="gloss">' +
         "".join(f"<dt>{t}</dt><dd>{d}</dd>" for t, d in gloss) + "</dl></div></details>" if gloss else "") + "</div></header>\n"

    logo = ""
    if case.get("theme", {}).get("logo"):
        logo = read_svg(os.path.join(cdir, case["theme"]["logo"]), "the logo file").replace("<svg", '<svg class="brand-mark"', 1)

    unused = sorted(set(authored.get("evidence", {})) - used)
    if unused:
        die(f"evidence defined but never opened by a button: {', '.join(unused)}")

    cfg = {"groups": G, "origins": origins, "originBase": origin_base, "types": {k: {"n": v["name"], "d": v.get("desc", "")} for k, v in types.items()},
           "typeOrder": [k for k in types if tok[f"n.type.{k}"]], "families": {k: {"n": v["name"], "d": v.get("desc", "")} for k, v in fams.items()},
           "sectors": sectors, "hostsId": hosts_id, "labels": {k: sub(v) for k, v in L.items() if k.startswith("js_") and isinstance(v, str)},
           "st": stn, "via": vian, "theme": {k: T[k] for k in ("accent", "accent_soft", "accent_tint", "warn", "warn_tint", "rule2", "ink2")}}
    used_ev = {k: EVD[k] for k in sorted(used)}
    root = ":root{" + "".join(f"--{k.replace('_', '-')}:{T[k]};" for k in (
        "accent", "accent_ink", "accent_tint", "accent_soft", "warn", "warn_ink", "warn_tint", "ok", "ok_ink", "ok_tint", "bg", "card", "ink", "ink2", "rule", "rule2")) + \
        f"--rail:232px;--radius:12px;--f:{T['font_family']};--m:{T['mono_family']}}}"
    font = f'<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin><link href="{E(T["font_css_url"])}" rel="stylesheet">' if T["font_css_url"] else ""

    def js(o):
        # The data sits inside a <script> block and carries text from suspect
        # pages. Escaping these characters keeps any "</script>", "<!--" or
        # line separator in that text from ending or derailing the block.
        s = json.dumps(o, ensure_ascii=False, separators=(",", ":"))
        for ch, esc in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
            s = s.replace(ch, esc)
        return s
    template = open(os.path.join(ASSETS, "template.html"), encoding="utf-8").read()
    subs = {"LANG": E(lang), "PAGE_TITLE": E(meta.get("page_title") or re.sub(r"<[^>]+>", "", meta["title"])), "FONT": font, "THEME": root,
            "LOGO": logo, "NAV_TITLE": E(meta.get("nav_title", meta.get("brand", ""))), "NAV_SUB": E(meta.get("nav_sub", "")), "NAV": nav,
            "MAIN": hero + main_html, "FOOTER": meta.get("footer") or E(sub(L["footer"])),
            "DATA": js(hosts), "CFG": js(cfg), "EVD": js(used_ev), "DESC": js(DESC)}

    def fill(m):
        k = m.group(1)
        if k.startswith("L:"):
            if k[2:] not in L:
                die(f"the template asks for a label that does not exist: {k[2:]}")
            return E(sub(L[k[2:]]))
        if k not in subs:
            die(f"the template has an unknown placeholder: @@{k}@@")
        return subs[k]
    # One pass over the template. What is inserted is never scanned again, so
    # text that happens to look like a placeholder stays text.
    page = re.sub(r"@@([A-Z_]+|L:[a-z_0-9]+)@@", fill, template)

    out = a.out or os.path.join(cdir, "report.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    with open(os.path.join(os.path.dirname(out), "hosts.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["host", "group", "found_by", "state", "raw_answer", "seen", "type", "hosting", "hosting_basis", "registrar", "registered", "last_evidence", "source", "evidence"])
        for x in hosts:
            w.writerow([x["h"], f'{x["g"]}. {G[x["g"]]["n"]}', origins[x["orig"]], stn[x["st"]], x["estado"], x["visto"], types[x["tipo"]]["name"], x["hosp"], x["hb"],
                        x["reg"], x["rd"]["t"] if x["rd"] else "", x["dlabel"], x["fonte"], " ".join(x["ev"])])
    # Things the data allows and an analyst should look at again before trusting the page.
    warnings = []
    for x in hosts:
        if G[x["g"]]["live"] and x["scan"] and x["scan"]["title"] and x["chk"]["tt"] and x["st"] == "on":
            if x["scan"]["title"].strip().lower() != html.unescape(x["chk"]["tt"]).strip().lower():
                warnings.append(f'{x["h"]}: the capture title and the title answered now differ ("{x["scan"]["title"][:50]}" and "{x["chk"]["tt"][:50]}"). '
                                "If the page changed, the host no longer belongs with the ones that still show the scam.")
        if x["st"] == "chg" and x["scan"] and x["scan"]["title"] and x["scan"]["title"].strip().lower() == html.unescape(x["chk"]["tt"]).strip().lower():
            warnings.append(f'{x["h"]}: it is in the group for hosts that are gone or changed, and it still answers with the title of its capture. '
                            "If the scam is still there, it belongs with the live ones.")
    for w in warnings:
        print("review: " + w)
    run_log(cdir, "build.py", _RUN["t0"], {"hosts": len(hosts), "confirmed": len(conf), "confirmed_on": tok["n.confirmed_on"],
                                             "confirmed_warn": tok["n.confirmed_warn"], "evidence_windows": len(used_ev),
                                             "candidates": tok["search.candidates_total"], "out": len(DESC), "warnings": len(warnings)},
            outputs=[out, os.path.join(os.path.dirname(out), "hosts.csv")])
    print(f"{out}: {len(hosts)} hosts, {len(conf)} confirmed, {tok['n.confirmed_on']} confirmed answering, {len(used_ev)} evidence windows, {os.path.getsize(out) // 1024} KB")


if __name__ == "__main__":
    main()
