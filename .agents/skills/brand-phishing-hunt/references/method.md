# Method reference

## What each source sees

| Source | Tool | Finds | Does not find |
|---|---|---|---|
| Name variation | [dnstwist](https://github.com/elceef/dnstwist) (Apache-2.0) for the names, a public DNS resolver and one page request for the answers | Names built from the brand keyword: typos, hyphens, brand plus a word, on the TLDs and free-hosting suffixes listed | Names outside the listed words and TLDs, and kits on domains without the brand in the name |
| Public captures | urlscan.io search API, anonymous | Pages somebody already scanned in public, by name or by fingerprint (title, path, backend) | Pages nobody scanned. Private scans |
| Certificate logs | crt.sh | Host names that received a TLS certificate | Recent names when the service lags, and hosts behind a shared wildcard certificate, which is the case of free hosting |
| Registration | RDAP, asked to the registry of each TLD (IANA bootstrap list), with rdap.org as fallback | Registration date, registrar and name servers of a domain | Free-hosting subdomains, TLDs without RDAP, and registries that omit the registration date |

No single open source tool covers the four. dnstwist is the engine of the first one. The other three are small scripts over public APIs, kept in this skill so the raw answers stay on disk in one format.

For lists above a few thousand names, [dnsx](https://github.com/projectdiscovery/dnsx) and [httpx](https://github.com/projectdiscovery/httpx) do the work of `resolve.py` and `probe.py` faster. If you use them, write their output in the same columns, because `build.py` reads those files.

## brand.json

| Field | Meaning |
|---|---|
| `name` | Brand name as it should read in the report |
| `official_domains` | Domains that belong to the brand. A host equal to one of them, or under it, is never a candidate |
| `keywords` | How the brand appears inside a host name, lowercase, without spaces |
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
| `fingerprints.raw_queries` | Full urlscan queries, used as they are |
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
| `crtsh-names.tsv`, `crtsh-summary.json` | `crtsh.py` | Names, and how many patterns answered |
| `check.tsv` | `probe.py` | `host`, `dns`, `ns`, `code`, `location`, `server`, `platform_error`, `title`, `size`, with `# checked_at=` |
| `rdap.tsv` | `rdap.py` | `domain`, `registered_at_utc`, `registrar`, `nameservers`, `status` |

## How a check row becomes a state

`build.py` applies these rules, first match wins:

| Raw answer | State |
|---|---|
| Name servers of a suspended domain | Deactivated |
| DNS lookup failed or gave no answer about the name (timeout, SERVFAIL, REFUSED) | Not checked |
| No address in public DNS | Offline |
| Has an address, the HTTPS request fails | Offline |
| A 52x error from the network in front of the site | Offline |
| A hosting-platform error that means the site was removed or disabled | Deactivated |
| A redirect or any other HTTP answer | Answers |

"Answers" means the server returns something. It does not mean the scam is on that page: many kits show a blank or disguised home page and keep the scam on an inner path. That is why the state and the group are separate fields.

When a host needs a state the rules cannot derive, set `state_override` in `case.json` with the state and a note that says what was observed. The drawer of that host shows that the state was set by hand.
