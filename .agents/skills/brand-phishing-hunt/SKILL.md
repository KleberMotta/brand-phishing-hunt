---
name: brand-phishing-hunt
description: Finds websites that impersonate a brand using public sources only (name variation with dnstwist, public urlscan.io captures, certificate logs, RDAP), checks which ones answer, and records the evidence for each host in a case folder. Use when asked to look for phishing sites, fake sites, clones or lookalike domains of a brand, to check whether known fake sites are still online, or to repeat a previous hunt.
---

# Brand phishing hunt

The goal is a list of hosts where each one has a state, a reason and a piece of evidence a third person can open. Names that merely look like the brand are cheap to produce and prove nothing, so the work is split in two: scripts collect candidates and raw answers, and you look at each candidate before calling it anything.

Read the safety rules in `AGENTS.md` at the repository root first. They apply to every step.

All commands run from the repository root. `S` stands for `.agents/skills/brand-phishing-hunt/scripts`.

## 1. Set up the case

1. If `.venv` does not exist: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`.
2. Copy `brand.example.json` to `brand.json` and fill it with the analyst: brand name, `official_domains`, `keywords` (how the brand appears inside a host name), `words` (terms seen next to the brand in fake sites, in the victims' language), `tlds`, and `fingerprints` if earlier cases left any. Field by field: [references/method.md](references/method.md).
3. Create `cases/<brand>-<YYYY-MM-DD>/`. `RAW` below is `cases/<case>/evidence/raw`.

## 2. Collect candidates

Run the three searches. They are independent, and each one sees what the others miss.

```bash
.venv/bin/python S/permute.py --brand brand.json --out RAW
.venv/bin/python S/resolve.py --names RAW/names-domains.txt --out RAW/dns-domains.tsv
.venv/bin/python S/probe.py --hosts RAW/names-freehost.txt --out RAW/probe-freehost.tsv --brand brand.json
```

Name variation. `permute.py` uses dnstwist to build typos and brand-plus-word names over the TLDs you listed, and builds the same combinations under free-hosting suffixes. Domains are judged by DNS. Free-hosting names are judged by one page request, because those suffixes answer DNS for any name. This search does not depend on anyone having reported the site.

```bash
.venv/bin/python S/urlscan_search.py --brand brand.json --out RAW
```

Public captures. Searches urlscan.io by name and by the fingerprints in `brand.json` (page titles, URL paths, shared backends). Fingerprints find kits on domains that do not carry the brand in the name. The script prints when a query was cut. Say so in the report.

```bash
.venv/bin/python S/crtsh.py --brand brand.json --out RAW
```

Certificate logs. crt.sh is slow and often fails. The summary file records how many patterns answered and how recent the newest certificate is. Report that coverage as it is.

## 3. Build the host list and check it

```bash
.venv/bin/python S/seed_case.py --brand brand.json --case cases/<case>
.venv/bin/python S/probe.py --hosts cases/<case>/hosts.txt --out RAW/check.tsv --brand brand.json
.venv/bin/python S/rdap.py --hosts cases/<case>/hosts.txt --out RAW/rdap.tsv --brand brand.json
```

`seed_case.py` writes `hosts.txt` and adds every new candidate to `case.json` in group 5, with empty judgement fields. Hosts the analyst already knows (from complaints, tickets, earlier cases) are added to `case.json` by hand with origin `initial`, then the check runs for all of them.

`check.tsv` is the single source of each host's state. Run `probe.py` once, at the end, over the final list, so every state in the report has the same timestamp. If hosts are added later, run it again for the whole list.

## 4. Look at every candidate

This step decides the quality of the result. For each host, in this order:

1. Read its line in `check.tsv` and its capture in `urlscan-hosts.tsv`, if there is one. Open the capture page of the third-party service and read what it shows.
2. If the host answers and there is no capture, or the capture is old, open the page in the browser. Look only. Take a screenshot into `cases/<case>/shots/` when the page shows the brand.
3. Fill the host in `case.json`:
   - `group`: how strong the evidence is (table below).
   - `type`: what the page tries to do to the victim. Define the types of the case in `case.json` as they appear.
   - `seen`: one sentence, what was on the screen or in the capture, with no interpretation.
   - `proof`: for confirmed hosts, what shows the impersonation and when it was seen.
   - `opened`: true only if you opened it in the browser yourself.
   - `hosting` and `hosting_basis`: leave empty when the address suffix or the `server` header already says it. Fill both when the hosting comes from somewhere else.
   - `family`: set it when two or more hosts share a title, a layout, a path or a backend, and write in the family what they share.
   - `last_evidence`, `evidence` (links to third-party captures and public reports), `shots`.
4. A result that is not about the brand, belongs to the brand, targets another country or is a parked name leaves `hosts` and goes to `discarded` in `case.json`, with how it appeared and why it is out. `seed_case.py` does not bring a discarded host back.

| Group | Meaning | Counts as confirmed |
|---|---|---|
| 1 | Opened in the browser during this hunt, impersonation on screen | yes |
| 2 | Answers now, impersonation seen in a third-party capture | yes |
| 3 | Impersonation seen in a capture, host no longer answers | yes |
| 4 | Reported by a victim or an article, page not seen | no |
| 5 | Suspect by name only | no |
| 6 | Discarded after looking, kept for the record | no |

When a page that answers could not be opened (browser warning, proxy block, provider interstitial), it does not move to group 1. Record the block in `seen` and list the host in the "open" section of the report.

Mark with `"highlight": true` the hosts that answer, show the impersonation and had no public capture: they are what this hunt found before anyone reported it.

## 5. Hand over

When every host has a group and a `seen`, and every discarded result has a reason, use the `evidence-report-site` skill to write the report sections and build the page.

Tell the analyst, in plain numbers: how many hosts, how many confirmed, how many of those answer, how many pages you opened and how many you could not, and which searches were cut or failed.
