# Method reference

## What each source sees

| Source | Tool | Finds | Does not find |
|---|---|---|---|
| Name variation | [dnstwist](https://github.com/elceef/dnstwist) (Apache-2.0) for the names, a public DNS resolver and one page request for the answers | Names built from the brand keyword: typos, hyphens, brand plus a word, on the TLDs and free-hosting suffixes listed | Names outside the listed words and TLDs, and kits on domains without the brand in the name |
| Public captures | urlscan.io search API, anonymous, read in pages | Pages somebody already scanned in public, by name or by fingerprint (title, path, backend) | Pages nobody scanned. Private scans. Names with the keyword in the middle, because the anonymous search refuses a wildcard at the start of a term |
| Certificate logs | crt.sh, unexpired certificates inside a window of days | Host names that received a TLS certificate recently, scanned or not | Anything when the service lags or truncates a large answer, and hosts behind a shared wildcard certificate, which is the case of free hosting |
| Own page view | `capture.py`, one load in a fresh headless browser, no interaction | What a page that nobody captured shows right now | Pages behind a login, an inner path or a block. It runs the page's scripts, so it is used on purpose |
| Registration | RDAP, asked to the registry of each TLD (IANA bootstrap list), with rdap.org as fallback | Registration date, registrar and name servers of a domain | Free-hosting subdomains, TLDs without RDAP, and registries that omit the registration date |

No single open source tool covers them all. dnstwist is the engine of the first one. The others are small scripts over public APIs, kept in this skill so the raw answers stay on disk in one format.

Only two of these can find a site nobody reported: the name variation and the certificate logs. The public captures, by definition, only return what somebody already scanned. A case whose confirmed hosts all come from public captures has confirmed nothing new, and the report should say so.

For lists above a few thousand names, [dnsx](https://github.com/projectdiscovery/dnsx) and [httpx](https://github.com/projectdiscovery/httpx) do the work of `resolve.py` and `probe.py` faster. If you use them, write their output in the same columns, because `build.py` reads those files.

## brand.json

| Field | Meaning |
|---|---|
| `name` | Brand name as it should read in the report |
| `official_domains` | Domains that belong to the brand. A host equal to one of them, or under it, is never a candidate |
| `keywords` | Every way the brand appears inside a host name, lowercase, without spaces: the full name, short forms and nicknames. A nickname left out is a blind spot of the name variation. `suggest_words.py` lists the ones the captures reveal |
| `words` | Terms seen next to the brand in fake sites, in the victims' language: payment, secure, login, delivery and so on. Start with what earlier cases and complaints show |
| `tlds` | TLDs to combine with the keywords. The first one also receives the typo variations |
| `homoglyphs` | `true` adds lookalike-character names. It multiplies the list by ten or more |
| `fuzzers` | Optional list of dnstwist fuzzers, to replace the default set |
| `free_hosting` | Optional list of free-hosting suffixes. `permute.py` uses it in place of the built-in list. `probe.py`, `rdap.py` and the report add it to the built-in list when deciding whether a host has a registration of its own |
| `extra_public_suffixes` | Two-label suffixes to treat as a public suffix when finding the registrable domain, such as `co.jp` |
| `title_keywords` | Words to search in page titles. Defaults to `keywords` |
| `fingerprints.titles` | Exact page titles seen in fake pages |
| `fingerprints.paths` | URL paths where the kits keep the scam page |
| `fingerprints.backends` | Domains the kits call, such as a shared database project |
| `fingerprints.raw_queries` | Full urlscan queries. A query without its own `date:` filter gets the window of the run. A term cannot start with a wildcard in the anonymous search |
| `cert_patterns` | Optional crt.sh patterns (`%` is the wildcard), to replace the default ones |

Fingerprints grow with the case. When you see a title or a path repeated in two hosts, add it and run `urlscan_search.py` again.

## Raw files

Everything under `evidence/raw/` is written by a script and read by `build.py`. Each TSV starts with `# key=value` lines that carry the time and the method.

| File | Written by | Content |
|---|---|---|
| `names-domains.txt`, `names-freehost.txt`, `names-stats.json` | `permute.py` | Candidate names and how many each fuzzer produced |
| `dns-domains.tsv` | `resolve.py` | `name`, `status`, `a_records` |
| `probe-freehost.tsv` | `probe.py` | Same columns as `check.tsv`, for the free-hosting names |
| `urlscan-<query>.json`, `urlscan-hosts.tsv`, `urlscan-queries.json` | `urlscan_search.py` | Raw answers, the newest capture per host, and each query with returned and total counts |
| `urlscan-exact.tsv` | `urlscan_search.py --exact` | `host`, `public_scans`, `newest_time`, `newest_id`: whether each host was ever scanned in public |
| `third-party-shots/`, `third-party-shots.tsv` | `fetch_captures.py` | The screenshot of the newest public capture of each host, and which capture it came from |
| `capture.tsv` | `capture.py` | `host`, `captured_at`, `http`, `final_url`, `title`, `shot`, `note`: pages seen in this hunt |
| `crtsh-names.tsv`, `crtsh-summary.json` | `crtsh.py` | Names with a certificate inside the window, and a summary with the total, how many patterns answered and the newest certificate |
| `check.tsv` | `probe.py` | `host`, `dns`, `ns`, `code`, `location`, `server`, `platform_error`, `title`, `size`, with `# checked_at=` |
| `rdap.tsv` | `rdap.py` | `domain`, `registered_at_utc`, `registrar`, `nameservers`, `status` |

## How a check row becomes a state

`build.py` applies these rules, first match wins:

| Raw answer | State |
|---|---|
| Name servers of a suspended domain, in the check or in RDAP | Deactivated |
| DNS lookup failed or gave no answer about the name (timeout, SERVFAIL, REFUSED) | Not checked |
| No address or no connection, and RDAP shows `client hold` or `server hold` | Deactivated |
| No address in public DNS | Offline |
| Has an address, the HTTPS request fails | Offline |
| Answers with a phishing warning from the network in front of the site | Answers with a phishing warning |
| Answers, and the analyst placed the host in the group for hosts that are gone or changed | Answers with other content |
| A 52x error from the network in front of the site | Offline |
| A hosting-platform error that means the site was removed or disabled | Deactivated |
| A redirect or any other HTTP answer | Answers |

"Answers" means the server returns something. It does not mean the scam is on that page: many kits show a blank or disguised home page and keep the scam on an inner path. That is why the state and the group are separate fields.

A phishing warning is shown by a third party and the site behind it is still up. A host in that state stays in the action list of the report, to confirm the takedown with the host and the registrar. It is counted apart from the hosts that answer with no block.

`build.py` prints a line starting with `review:` when a host of the live group returns a title that differs from the title of its capture. Look at it again: if the page changed, the host belongs in the group for hosts that no longer show the scam. There it gets the state "answers with other content", leaves the count of hosts that answer and leaves the action list. The opposite also prints a line: a host in that group that still returns the title of its capture.

When a host needs a state the rules cannot derive, set `state_override` in `case.json` with the state and a note that says what was observed. The drawer of that host shows that the state was set by hand.

## Analyst files and the run log

These live in the case folder, next to `case.json`. They are yours, not raw evidence.

| File | Written by | Content |
|---|---|---|
| `triage.tsv` | `seed_case.py` and `triage.py` | One row per candidate: `host`, `origin`, `sources`, `signal`, `decision` (`case` or `out`), `reason`, `note`. The build stops while a row has no decision |
| `runs.jsonl` | every script | One line per run: script, arguments, start, end, duration, exit code, a hash of `brand.json`, the files written with their row counts, and the key numbers of the run. Notes are lines of kind `note` |
| `decisions.md` | `note.py` | The same notes, for people |

`timeline.py` prints the log as a timeline and adds flags: a script that failed, a search repeated with `brand.json` changed in between, a check or a registration lookup older than the host list, hosts of the case without a check, domains of the case without a registration lookup, confirmed hosts without an image review, a report built and never checked, cut queries, a run with no notes, and `seed_case.py` never run.

What the log cannot see: commands typed by hand, helper scripts kept outside the workspace, files edited directly, and a script run whose input and output are both outside the case folder. That is why a step done outside the scripts needs a note, and why `note.py --session` records the id of the agent conversation.
