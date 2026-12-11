# Data contract of a case

`build.py <case dir>` reads `case.json` and the files under `evidence/raw/`, and writes `report.html` and `hosts.csv`. Raw file formats are in the `brand-phishing-hunt` skill (`references/method.md`). `check.tsv` is required. `rdap.tsv`, `urlscan-hosts.tsv`, `urlscan-exact.tsv`, `capture.tsv`, the search summaries and `triage.tsv` (in the case folder) are used when present.

Text fields of `case.json` are inline HTML, limited to a short list of tags (`em`, `b`, `strong`, `i`, `code`, `span`, `a`, `br`, `p`, lists, `small`, `sub`, `sup`, `div`, table tags, `h3`, `h4`, `dl`, `abbr`, `kbd`) and attributes (`class`, `href`, `title`, `colspan`, `rowspan`, `lang`, `target`, `rel`). The build stops on anything else, including `style` and every `on...` attribute. A literal `&` or `<` must be written as an entity. Values that come from hosts and third parties (names, titles, headers, registrars) are escaped by the build, also when they arrive through a token.

Links: every `href` and every URL in `evidence`, `src`, `sources` and table cells must be `http` or `https`, or a `#section` link where the page links to itself. A URL whose host is a host of the case or a candidate left out in the triage, or sits under the same registrable domain, stops the build: suspect addresses are text.

Figures (`figure.file`, `theme.logo`) are inline SVG. The build refuses `script`, `style`, `foreignObject`, `a`, animation elements, `on...` attributes and any `href` that leaves the file.

## Top-level keys

| Key | Required | Content |
|---|---|---|
| `meta` | yes | `brand`, `lang` (default `pt-BR`), `title` (the `h1`, wrap the key numbers in `<em>`), `kicker`, `lead`, `nav_title`, `nav_sub`, `page_title`, `footer`, `scan_result_url` (pattern with `{id}`), `forbid_chars` |
| `hosts` | yes | One object per host, below |
| `sections` | yes | Ordered list, below. One section of type `hosts` is required |
| `kpis` | no | Up to four: `value`, `label`, `detail`, `tone` (`p` accent, `o` warning, `g` ok), `evidence` |
| `caveat` | no | `html`, `evidence` |
| `glossary` | no | List of `[term, definition]` |
| `types` | no | `{key: {name, desc}}`. What the page tries to do to the victim |
| `families` | no | `{key: {name, desc, common}}`. `common` is the trait the hosts share |
| `origins` | no | `{key: label}`. Default keys: `initial`, `name`, `fingerprint`, `certificate` |
| `origin_base` | no | The origin that is not a proactive search. Default `initial` |
| `groups` | no | Replaces the six default groups. Ids `1..n`, strongest first, each with `name`, `confirmed`, `color`, `tint`, `ink`, optionally `live` (its hosts must answer) or `gone` (a host of it that answers gets the state "answers with other content"), and optionally `on`, the colour of the number drawn on `color`. Without `on` the build picks white or the ink, and darkens a mid-tone `color` until the number reaches 4.5:1 |
| `discarded` | no | List of `{host, via, seen, why}` for results explained one by one. Candidates left out in `triage.tsv` join the same table on the page |
| `evidence` | no | Extra evidence windows, below |
| `asserts` | no | `{token: expected value}`. The build stops when the data disagrees |
| `theme` | no | `accent`, `warn`, `ok` as `#RRGGBB`, `font_css_url` (https), `font_family`, `mono_family`, `logo` |
| `free_hosting` | no | Extra free-hosting suffixes for this case |
| `extra_public_suffixes` | no | Two-label suffixes to treat as a public suffix, such as `co.jp` |
| `registrar_short` | no | `{name in RDAP: short name}` for tables and charts |
| `recent_days` | no | Window of "recently registered". Default 90 |
| `labels` | no | Overrides for strings of `assets/labels.<lang>.json` |

## Host

| Field | Content |
|---|---|
| `host` | The address, lowercase. Must have a row in `check.tsv` |
| `group` | Group id. Confirmed groups require `proof` and an image-based `reviewed_via`. The live group (2 by default) requires a host that answers |
| `reviewed_via` | How the page was looked at: `browser`, `capture`, `third-party-image`, `third-party-record`, `check-only` or empty. `capture` requires a screenshot of the host in `capture.tsv` |
| `origin` | Key of `origins`: how the host was found |
| `type` | Key of `types` |
| `seen` | One sentence: what was on the screen or in the capture |
| `proof` | What shows the impersonation and when it was seen |
| `hosting`, `hosting_basis` | Fill both, or neither. When empty, the build derives the hosting from the address suffix or the `server` header and writes the basis itself |
| `family` | Key of `families` |
| `last_evidence` | `{date: "YYYY-MM-DD", source}` |
| `evidence` | Links to third-party captures and public reports. Never the host itself |
| `shots` | List of `{file, caption}`, paths relative to the case folder. Embedded in the page |
| `highlight` | `true` for confirmed hosts that answer and have zero scans in `urlscan-exact.tsv`. The build refuses it without that row |
| `list_as_active` | `true` to list a non-confirmed host that answers in the active table |
| `note` | Free text shown in the drawer |
| `state_override` | `{state, note}` when the state cannot be derived from the raw files. States: `on`, `warn`, `chg`, `down`, `off`, `nc` |

State, registration date, registrar, capture record and radar position are never typed: they come from the raw files.

## Sections

Every section has `type`, `id`, `nav` (one to four words), `title`, and optionally `sub`, `evidence` and `details`.

`evidence` is a key, or a list of `{key, label}` for two buttons. `details` is a list of collapsed blocks: `{summary, small, html | list | table: {cols, rows, host_col}, evidence}`.

| Type | Extra fields | What the build adds |
|---|---|---|
| `summary` | `messages: [{tag, title, text, evidence}]` (three), `start: {title, links: [{href, text}], decision}` | |
| `search` | `methods: [{origin, title, text}]`, `highlight_title` | The count per origin, the table of highlighted hosts, the collapsed table of discarded results |
| `radar` | | Radar, filters and legend |
| `flow` | `figure: {file, caption, evidence, min_width}`, `breakdown: true` | The split of confirmed hosts by type |
| `active` | | Table of hosts that answer, with or without a phishing warning, and are confirmed or `list_as_active`. The state of each row is shown |
| `families` | | One row per family with its hosts |
| `infra` | `highlight_family`, `timeline_days`, `timeline_max_group` | Registration timeline, hosting bars, registrar bars |
| `hosts` | | The full table with filters |
| `signals` | `rows: [{signal, text, evidence}]` | |
| `priorities` | `items: [{title, text}]` | |
| `open` | `groups: [{title, items: [{title, text, owner}]}]` | "no owner" when `owner` is missing |
| `sources` | `items: [{label, url, date}]` | |
| `text` | `html`, `figure` | A free block, for what the case needs and no type covers |

## Evidence windows

Built in, ready to use as a key: `base`, `confirmed`, `reviewed`, `state`, `state-confirmed`, `state-on`, `hosting`, `hosting-active`, `registration`, `types`, `families`, `triage`, `discarded`, `opened`.

Your own, under `evidence`:

```json
"my-key": {"title": "...", "items": [
  {"h": "Heading", "p": ["Paragraph."], "ul": ["Item."], "cmd": "command to copy",
   "auto": "list", "filter": {"origin": "name"},
   "shots_of": ["host-a.example"],
   "src": [["https://third-party.example/page", "Button label"]]}
]}
```

`p`, `ul`, `cmd` and `h` are plain text. `auto` adds a table computed from the data: `check`, `hosting`, `registration`, `proof`, `reviewed`, `types`, `list`, `titles`, `families`, `sources`, `queries`, `noscan`, `triage`, `discarded`. `filter` narrows the hosts: `confirmed`, `group: [ids]`, `state`, `origin`, `family`, `type`, `active`, `highlight`, `opened`, `new`, `hosts: [names]`. For a table of your own, use `"table": {"cols": [...], "rows": [[...]]}`. A cell can be `{"u": url, "l": label}` to link a third-party page.

A window that no button opens stops the build, and so does a button that opens a missing window.

## Tokens

Use as `{{token}}` in any text field.

| Token | Value |
|---|---|
| `n.total`, `n.confirmed`, `n.on`, `n.warn` | Hosts, confirmed hosts, hosts that answer with no block, hosts that answer behind a phishing warning |
| `n.confirmed_on`, `n.confirmed_warn`, `n.confirmed_changed`, `n.confirmed_down`, `n.confirmed_no_address`, `n.confirmed_nc` | Confirmed hosts by state: answers with no block, answers behind a phishing warning, answers with other content, deactivated, offline, not checked |
| `n.confirmed_off` | Deactivated plus offline. Not-checked hosts are not in it |
| `n.active`, `n.active_on`, `n.active_warn`, `n.active_free`, `n.active_other` | Rows of the active table, how many answer with no block, how many are behind a warning, how many are free-hosting subdomains, and how many are not confirmed |
| `n.reviewed.browser`, `n.reviewed.capture`, `n.reviewed.third-party-image`, `n.reviewed.third-party-record`, `n.reviewed.check-only`, `n.reviewed.none` | Hosts by how they were looked at |
| `search.candidates_total`, `search.triage_case`, `search.triage_out`, `search.triage_out.<reason>` | Candidates the searches found, how many entered the case, how many stayed out, and how many per reason (`official`, `other-brand`, `other-country`, `legit-third-party`, `study-or-demo`, `parked`, `no-site`, `stale`, `not-checkable`, `over-cap`, `duplicate`, `other`) |
| `n.highlight`, `n.opened`, `n.discarded` | Highlighted hosts, pages seen in this hunt (browser or capture), results left out (triage plus `discarded`) |
| `n.initial`, `n.new`, `n.new_confirmed` | Hosts of the base origin, of the proactive searches, and the confirmed among those |
| `n.group.<id>`, `n.on.group.<id>` | Hosts per group, and those that answer |
| `n.type.<key>` | Confirmed hosts per type |
| `n.origin.<key>`, `n.family.<key>`, `n.families`, `n.family_max` | Per origin, per family, families, size of the largest |
| `n.dated`, `n.recent`, `recent.days`, `recent.since` | Registrable domains with a registration date, and those inside the recent window. Two hosts under one domain count once |
| `n.registrar_known` | Domains whose registration answer names the registrar |
| `top.hosting.name`, `top.hosting.n`, `top.registrar.name`, `top.registrar.n` | Most common hosting among confirmed hosts, most common registrar |
| `check.date`, `check.day`, `check.time`, `check.tz` | When `check.tsv` was produced, in its own timezone |
| `search.names_domains`, `search.names_freehost` | Names generated |
| `search.dns_total`, `search.dns_address`, `search.dns_no_address`, `search.dns_nxdomain`, `search.dns_servfail`, `search.dns_fail` | DNS answers of the domain names |
| `search.free_total`, `search.free_page`, `search.free_not_found`, `search.free_other`, `search.free_no_connection` | Page requests of the free-hosting names |
| `search.urlscan_queries`, `search.urlscan_cut` | Queries sent, and how many returned fewer results than exist |
| `search.crt_patterns`, `search.crt_answered`, `search.crt_names`, `search.crt_names_in_window`, `search.crt_newest` | Certificate log coverage |
| `brand` | `meta.brand` |

When `top.hosting.n` is a tie, the first name in alphabetical order wins. Check the hosting chart before writing a title around it.

## Other languages

Every fixed string of the page is in `assets/labels.pt-BR.json`. For another language, copy it to `labels.<lang>.json`, translate the values, keep the keys and the `{placeholders}`, and set `meta.lang`.
