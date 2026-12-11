---
name: brand-phishing-hunt
description: Finds websites that impersonate a brand using public sources only (name variation with dnstwist, public urlscan.io captures, certificate logs, RDAP), looks at each candidate, checks which ones answer, and records the evidence and the decisions in a case folder. Use when asked to look for phishing sites, fake sites, clones or lookalike domains of a brand, to check whether known fake sites are still online, or to repeat a previous hunt.
---

# Brand phishing hunt

The goal is a list of hosts where each one has a state, a reason and a piece of evidence a third person can open. Names that merely look like the brand are cheap to produce and prove nothing, so the work is split in two: scripts collect candidates and raw answers, and you look at each candidate before calling it anything.

Two results matter more than the size of the list. The first is the sites nobody has reported yet: a hunt that only confirms what a public scanner already holds has found nothing new. The second is not accusing the wrong site: a report that sends a removal request against a student project or a recruiter is worse than a shorter report.

Read the safety rules in `AGENTS.md` at the repository root first. They apply to every step.

All commands run from the repository root. `S` stands for `.agents/skills/brand-phishing-hunt/scripts`, `CASE` for `cases/<brand>-<YYYY-MM-DD>` and `RAW` for `CASE/evidence/raw`.

Every script writes a line to `CASE/runs.jsonl` when it ends. If a script says that every request failed before reaching the network, you are in a sandbox without network access: run the same command again with network access. Do not go on with an empty result.

## 1. Set up the case

1. If `.venv` does not exist: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`.
2. Copy `brand.example.json` to `brand.json` and fill it: brand name, `official_domains`, `keywords` (every way the brand appears inside a host name, including nicknames and short forms), `words` (terms seen next to the brand in fake sites, in the victims' language), `tlds`, and `fingerprints` if earlier cases left any. Field by field: [references/method.md](references/method.md).
3. Record how you filled it:

```bash
.venv/bin/python S/note.py --case CASE --kind brand "official domains from the analyst plus the country variants; keywords x and y; words from complaints"
```

## 2. Collect candidates

Run the three searches. They are independent, and each one sees what the others miss.

```bash
.venv/bin/python S/permute.py --brand brand.json --out RAW
.venv/bin/python S/resolve.py --names RAW/names-domains.txt --out RAW/dns-domains.tsv
.venv/bin/python S/probe.py --hosts RAW/names-freehost.txt --out RAW/probe-freehost.tsv --brand brand.json
```

Name variation. `permute.py` uses dnstwist to build typos and brand-plus-word names over the TLDs you listed, and builds the same combinations under free-hosting suffixes. Domains are judged by DNS. Free-hosting names are judged by one page request, because those suffixes answer DNS for any name. This is the search that finds what nobody reported.

```bash
.venv/bin/python S/urlscan_search.py --brand brand.json --out RAW --days 120
```

Public captures. Searches urlscan.io by name and by the fingerprints in `brand.json` (page titles, URL paths, shared backends, raw queries). Fingerprints find kits on domains that do not carry the brand in the name. Each query is read in pages up to `--max`. The script prints when a query was cut or refused. Say so in the report.

```bash
.venv/bin/python S/crtsh.py --brand brand.json --out RAW --days 60
```

Certificate logs. Only names with a certificate inside the window are kept. crt.sh is slow and often fails: the summary file records how many patterns answered and how recent the newest certificate is. Report that coverage as it is.

### Second pass

The first pass only knows the words you gave it. Now ask what the captures revealed:

```bash
.venv/bin/python S/suggest_words.py --brand brand.json --case CASE
```

Add to `brand.json` the nicknames and words that make sense, add as fingerprints the titles and paths that repeat, and run the three searches again. Stop when a pass brings nothing new. Record what you added with `note.py --kind brand`.

## 3. Triage: every candidate is in the case or out with a reason

```bash
.venv/bin/python S/seed_case.py --brand brand.json --case CASE
.venv/bin/python S/triage.py status --case CASE
```

`seed_case.py` gathers every candidate of every search into `CASE/triage.tsv`. Nothing enters the case and nothing is dropped silently: each row ends as `case`, or as `out` with one of the fixed reasons listed in `triage.py`. Decide in bulk:

```bash
.venv/bin/python S/triage.py decide --case CASE --decision out --reason parked --signal-regex "for sale|parked"
.venv/bin/python S/triage.py decide --case CASE --decision case --hosts a.example,b.example
```

To decide well you need to look. Download the third-party screenshots of the candidates that have a capture, and read them as images:

```bash
.venv/bin/python S/fetch_captures.py --case CASE
```

When a case has a size limit, keep in this order: hosts that answer and show the brand in a capture or in the returned title, then hosts with a capture, then the newest registrations. Everything else leaves with `--reason over-cap`. Record the rule you used with `note.py --kind triage`.

A host you decide to take out after it entered the case is changed with `triage.py decide --force`. Run `seed_case.py` again: it removes the entry if you had written nothing in it, and tells you when you had, because then removing it from `case.json` is your call.

Then bring the chosen ones into the case and check them:

```bash
.venv/bin/python S/seed_case.py --brand brand.json --case CASE
.venv/bin/python S/probe.py --hosts CASE/hosts.txt --out RAW/check.tsv --brand brand.json
.venv/bin/python S/rdap.py --hosts CASE/hosts.txt --out RAW/rdap.tsv --brand brand.json
.venv/bin/python S/urlscan_search.py --brand brand.json --out RAW --exact CASE/hosts.txt
```

Hosts the analyst already knows (from complaints, tickets, earlier cases) are added to `case.json` by hand with origin `initial` before the check.

`check.tsv` is the single source of each host's state. Run `probe.py` once, at the end, over the final list, so every state in the report has the same timestamp. If hosts are added later, run it again for the whole list. `urlscan-exact.tsv` is the proof behind "no public scan": a host missing from a search that was cut proves nothing.

## 4. Look at every host of the case

This step decides the quality of the result. For each host, look at an image of the page, in this order of preference:

1. The third-party screenshot, when a capture exists (`RAW/third-party-shots/`).
2. The page itself, seen once without interaction, when no capture exists or the capture is old. Use the browser if the analyst is approving each page, or `capture.py`:

```bash
.venv/bin/python S/capture.py --case CASE --hosts-file CASE/to-see.txt
```

`capture.py` loads each page once in a fresh headless browser, with no clicks and no typing, and saves a screenshot. Captures add up in `capture.tsv` across runs, and a page that did not load gets no image. The page's scripts run in that browser on this machine. Use it when the analyst asked for pages to be looked at, or when the instructions of the run allow it. If neither is the case, do not look, and say so at the top of the report.

A live host found by name variation whose returned title carries the brand must be seen before the case closes. Those are the unreported sites the hunt exists to find. If they could not be seen, the report says in its first lines how many were left unseen and why.

### What counts as confirmed

A host is confirmed (groups 1 to 3) only when all three are true:

1. You saw the page as an image: in the browser, in a capture made in this hunt, or in a third-party screenshot. A title or a record is not enough.
2. The investigated brand is on the page itself: logo, name, layout. The brand in the host name alone does not count.
3. The image itself shows the page asking for something of value, or the terms of it: a login form or link, a checkout, a price with payment terms, a field for a document or other sensitive data, a fee. A lone button such as "buy", "redeem" or "take part", with nothing else around it, is not a harm step: you cannot see where it leads.

What does not make a host confirmed, and where it goes:

| What you see | Where it goes |
|---|---|
| A static copy with signs of study, portfolio or demonstration: "project" or a person's name in the address, an expired campaign, a footer that says so, no path to login or payment | Out of the case with reason `study-or-demo`, or group 6 if it is worth keeping on record |
| The brand used by something that is clearly not a scam: a fan forum, a reseller, a recruiter that asks for nothing beyond a contact | Out of the case with reason `legit-third-party`, or group 6 if it is worth keeping on record |
| The brand used with no harm step in view, and you cannot tell what it is: a sign-up page, a form, an offer with a lone button | Group 5, with a note for the brand team. Not a phishing finding |
| Another brand on the page, and the investigated brand only in the host name | Group 5 |
| Only a phishing warning from the network in front of the site, page not seen | Group 4 |
| A capture that showed the scam, and a check that now returns a different page (a hosting panel, a parking page) | Group 3, and `seen` says the content changed. The report gives it the state "answers with other content" and keeps it out of the hosts that answer |

A phishing warning in front of a page you did see in a capture does not contradict the capture: the site is still up behind the warning. That host stays in group 2, and its state says it answers behind a warning. Group 3 is for a host that no longer answers or that now returns a different page of its own.

When in doubt, choose the weaker group and write in `seen` what is missing. A missing confirmation costs a second look. A wrong one can cost someone their site.

Group 5 does not mean innocent. A prize quiz, an offer far below the price or a sign-up page in the brand's name, with the harm step out of view, is a suspect worth a second look. Say in `seen` what the lure is, so whoever looks next knows what to check.

| Group | Meaning | Confirmed |
|---|---|---|
| 1 | Seen in this hunt (browser or capture), brand and harm step on the page | yes |
| 2 | Answers now, brand and harm step in a third-party screenshot, and the check does not contradict the capture | yes |
| 3 | Brand and harm step in a screenshot, host no longer answers or now shows something else | yes |
| 4 | Reported by a victim or an article, or flagged by a phishing warning, page not seen | no |
| 5 | Suspect: by name only, or seen with no harm step | no |
| 6 | Discarded after looking, kept for the record | no |

Fill each host in `case.json`:

- `group`, and `type`: what the page tries to do to the victim. Define the types of the case in `case.json` as they appear.
- `reviewed_via`: `browser`, `capture`, `third-party-image`, `third-party-record` (title only), `check-only`, or empty. The build refuses a confirmed host that was not seen as an image.
- `seen`: one sentence, what was on the screen, with no interpretation.
- `proof`: for confirmed hosts, what shows the brand and the harm step, and when it was seen.
- `hosting` and `hosting_basis`: leave empty when the address suffix or the `server` header already says it. Fill both when the hosting comes from somewhere else.
- `family`: set it when two or more hosts share a title, a layout, a path or a backend, and write in the family what they share.
- `last_evidence`, `evidence` (links to third-party captures and public reports), `shots`. A third-party screenshot copied into `shots/` needs a caption that says whose capture it is and its date.
- `highlight: true` for hosts that answer, are confirmed, and have zero scans in `urlscan-exact.tsv`: what this hunt found before anyone reported it.

Record each borderline call with `note.py --kind classification`, and each thing you could not do with `--kind limit`.

## 5. Hand over

When every host has a group and a `seen`, and every candidate has a decision, read the run back:

```bash
.venv/bin/python S/timeline.py --case CASE
```

Fix what its flags point at, or record why it stands with `note.py --kind deviation`. Then use the `evidence-report-site` skill to write the report sections and build the page.

Tell the analyst, in plain numbers: candidates found, hosts in the case, confirmed, confirmed that answer, how many live unreported hosts were seen and how many were not, and which searches were cut or failed.
