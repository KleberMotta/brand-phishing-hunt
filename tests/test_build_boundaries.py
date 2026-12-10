"""Boundary checks for build.py.

Text that comes from a suspect page, a registry or a capture service must
reach the report as text. Markup and links written in case.json are accepted
only inside the documented limits. Registration counts are per domain, and a
failed lookup is never shown as "offline".

Run from the repository root: python3 tests/test_build_boundaries.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.getcwd()
BUILD = os.path.join(REPO, ".agents/skills/evidence-report-site/scripts/build.py")
WORK = tempfile.mkdtemp(prefix="build-boundaries-")
fails = []


def fresh(name):
    d = os.path.join(WORK, name)
    if os.path.isdir(d):
        shutil.rmtree(d)
    shutil.copytree(os.path.join(REPO, "examples/demo"), d)
    return d


def build(d):
    r = subprocess.run([sys.executable, BUILD, d], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def load(d):
    return json.load(open(os.path.join(d, "case.json"), encoding="utf-8"))


def save(d, case):
    json.dump(case, open(os.path.join(d, "case.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def expect_refused(label, mutate, needle):
    d = fresh("refuse")
    case = load(d)
    mutate(case, d)
    case.pop("asserts", None)
    save(d, case)
    code, out = build(d)
    ok = code != 0 and needle in out
    print(("ok   " if ok else "FAIL ") + label + " -> " + out.splitlines()[-1][:110])
    if not ok:
        fails.append(label)


# ---- 1. untrusted text from a page, a registry and a capture service: the build must succeed and the page must stay intact
d = fresh("untrusted")
p = os.path.join(d, "evidence/raw/check.tsv")
t = open(p, encoding="utf-8").read()
t = t.replace("Confirme seu recebimento\t48211", "<!--<script>x</title></script> @@CFG@@ @@L:nope@@ @@WHATEVER@@ <img src=x onerror=sample()>\t48211")
t = t.replace("\t200\t\tnginx\t\tPainel do cliente | Acme Pay", "\t200\t\t</script><script>sample()</script>\t\tPainel   do cliente")
open(p, "w", encoding="utf-8").write(t)
p = os.path.join(d, "evidence/raw/rdap.tsv")
t = open(p, encoding="utf-8").read()
# Registrador B has the most domains in the demo, so it is the one {{top.registrar.name}} puts in the heading
t = t.replace("Registrador B S.A.", "R&D <img src=x onerror=sample()> Ltda")
open(p, "w", encoding="utf-8").write(t)
case = load(d)
case.pop("registrar_short", None)
case["sections"][6]["title"] = "{{top.registrar.name}} registrou {{top.registrar.n}} dominios"
case.pop("asserts", None)
save(d, case)
code, out = build(d)
print(("ok   " if code == 0 else "FAIL ") + "untrusted raw text builds -> " + out.splitlines()[-1][:110])
if code != 0:
    fails.append("untrusted raw text builds")
else:
    html = open(os.path.join(d, "report.html"), encoding="utf-8").read()
    script = html[html.rindex("<script>"):]
    checks = {
        "one script block closes once": script.count("</script>") == 1,
        "no raw <!-- inside the data": "<!--" not in script,
        "no raw img tag from the registrar in the markup": "<img src=x onerror=sample()>" not in html,
        "registrar escaped in the heading": "<h2>R&amp;D &lt;img src=x onerror=sample()&gt; Ltda registrou" in html,
        "placeholder-looking text stays text": "@@CFG@@" in script and "@@WHATEVER@@" in script,
    }
    for k, v in checks.items():
        print(("ok   " if v else "FAIL ") + k)
        if not v:
            fails.append(k)

# ---- 2. authored fields that must stop the build
h0 = "acmepay-saque.hostgratis.example"
expect_refused("suspect host as an evidence link", lambda c, d: c["hosts"][0]["evidence"].append("https://" + h0 + "/"), "points at a host of the case")
expect_refused("sibling under the same registrable domain as a source",
               lambda c, d: c["sections"][-1]["items"].append({"label": "x", "url": "https://www.central-de-recebimentos.example/a"}), "points at a host of the case")
expect_refused("javascript: URL as a source", lambda c, d: c["sections"][-1]["items"].append({"label": "x", "url": "javascript:sample()"}), "is not an http(s) link")
expect_refused("javascript: href in authored text", lambda c, d: c["meta"].update(lead='<a href="javascript:sample()">x</a>'), "is not an http(s) link")
expect_refused("event attribute in authored text", lambda c, d: c["meta"].update(lead='<b onmouseover="sample()">x</b>'), "is not allowed")
expect_refused("img tag in authored text", lambda c, d: c["meta"].update(lead='<img src=x onerror=sample()>'), "is not allowed")
expect_refused("script tag in authored text", lambda c, d: c["meta"].update(lead='<script>sample()</script>'), "is not allowed")
expect_refused("style attribute in authored text", lambda c, d: c["meta"].update(lead='<span style="x">x</span>'), "is not allowed")
expect_refused("suspect host linked from an evidence window",
               lambda c, d: c["evidence"]["fluxo"]["items"][0]["src"].append(["https://" + h0 + "/x", "abrir"]), "points at a host of the case")


def bad_svg(c, d):
    p = os.path.join(d, "flow.svg")
    s = open(p, encoding="utf-8").read().replace("<svg ", '<svg onload="sample()" ', 1)
    open(p, "w", encoding="utf-8").write(s)


def svg_script(c, d):
    p = os.path.join(d, "flow.svg")
    s = open(p, encoding="utf-8").read().replace("</svg>", "<script>sample()</script></svg>")
    open(p, "w", encoding="utf-8").write(s)


expect_refused("event attribute in the figure", bad_svg, "event attribute")
expect_refused("script element in the figure", svg_script, "is not allowed")
expect_refused("bright accent with white text", lambda c, d: c.update(theme={"accent": "#00C4B4"}), "below 4.5")
expect_refused("theme value that is not a colour", lambda c, d: c.update(theme={"accent": "red;}</style>"}), "must be a #RRGGBB colour")
expect_refused("section id with markup", lambda c, d: c["sections"][0].update(id='a"><b'), "must be lowercase")

# ---- 3. counting: two hosts under one domain are one registration, failed lookups are not "offline"
d = fresh("counts")
p = os.path.join(d, "evidence/raw/check.tsv")
t = open(p, encoding="utf-8").read()
t += "login.central-de-recebimentos.example\t198.51.100.21\tns1.registrador-a.example\t200\t\tcloudflare\t\tOutro\t100\n"
t = t.replace("acmepay-estorno.example\t203.0.113.41\tns1.registrador-b.example, ns2.registrador-b.example\tno-connection\t\t\tConnectionRefusedError\t\t0",
              "acmepay-estorno.example\tlookup-failed\t\t\t\t\tSERVFAIL\t\t0")
open(p, "w", encoding="utf-8").write(t)
p = os.path.join(d, "evidence/raw/rdap.tsv")
t = open(p, encoding="utf-8").read().replace("\tRegistrador C\tverification-hold", "\t\tverification-hold")
open(p, "w", encoding="utf-8").write(t)
case = load(d)
case["hosts"].append({"host": "login.central-de-recebimentos.example", "group": 5, "origin": "name", "type": "unknown", "seen": "", "last_evidence": {"date": "", "source": ""}, "evidence": []})
case["asserts"] = {"n.total": 17, "n.dated": 10, "n.registrar_known": 9, "n.confirmed_nc": 1, "n.confirmed_off": 3, "n.confirmed_on": 5}
save(d, case)
code, out = build(d)
print(("ok   " if code == 0 else "FAIL ") + "per-domain and not-checked counts -> " + out.splitlines()[-1][:120])
if code != 0:
    fails.append("counts")
else:
    html = open(os.path.join(d, "report.html"), encoding="utf-8").read()
    for k, v in {"failed lookup is labelled in the evidence table": "consulta falhou" in html,
                 "host without registrar shows the no-data label": '"regTxt":"sem dado"' in html}.items():
        print(("ok   " if v else "FAIL ") + k)
        if not v:
            fails.append(k)

shutil.rmtree(WORK, ignore_errors=True)
# ---- 4. themes: dark brand colours build, and every group number reaches 4.5 on its colour
sys.path.insert(0, os.path.dirname(BUILD))
from build import contrast  # noqa: E402

for theme in ({"accent": "#004D40"}, {"accent": "#122E7D"}, {"accent": "#5B21B6"}, {"accent": "#991B1B"},
              {"warn": "#DC2626"}, {"warn": "#C2410C"}, {"accent": "#000000"}, {}):
    d = fresh("theme")
    case = load(d)
    case["theme"] = theme
    save(d, case)
    code, out = build(d)
    label = f"theme {theme or 'default'}"
    if code != 0:
        print("FAIL " + label + " -> " + out.splitlines()[-1][:110])
        fails.append(label)
        continue
    html = open(os.path.join(d, "report.html"), encoding="utf-8").read()
    cfg = json.loads(html[html.index("var CFG=") + 8:html.index(";\nvar EVD=")])
    worst = min(min(contrast(g["c"], g["b"]), contrast(g["i"], g["t"])) for g in cfg["groups"].values())
    ok = worst >= 4.5
    print(("ok   " if ok else "FAIL ") + label + f" -> lowest group contrast {worst:.2f}")
    if not ok:
        fails.append(label)


def low_number(c, d):
    c["groups"] = [{"id": 1, "name": "g", "confirmed": True, "color": "#8899AA", "tint": "#F5F6F8", "ink": "#3C4453", "on": "#FFFFFF"}]
    for h in c["hosts"]:
        h["group"] = 1
        h.setdefault("proof", "x")


expect_refused("group number colour written in the case and too faint", low_number, "below 4.5")

# ---- 5. no registrar known at all: the sentence still reads
d = fresh("noreg")
p = os.path.join(d, "evidence/raw/rdap.tsv")
rows = open(p, encoding="utf-8").read().split("\n")
rows = [r if r.startswith("#") or r.startswith("domain") or not r else "\t".join(c if i != 2 else "" for i, c in enumerate(r.split("\t"))) for r in rows]
open(p, "w", encoding="utf-8").write("\n".join(rows))
case = load(d)
case["sections"] = [s for s in case["sections"] if s["type"] != "infra"]
case["sections"][0]["messages"][0]["evidence"] = "registration"
case.pop("asserts", None)
save(d, case)
code, out = build(d)
html = open(os.path.join(d, "report.html"), encoding="utf-8").read() if code == 0 else ""
ok = code == 0 and "Por registrador: sem dado." in html and "Por registrador: ." not in html
print(("ok   " if ok else "FAIL ") + "no registrar known -> " + out.splitlines()[-1][:100])
if not ok:
    fails.append("no registrar known")

print("ALL OK" if not fails else "FAILED: " + ", ".join(fails))
sys.exit(1 if fails else 0)
