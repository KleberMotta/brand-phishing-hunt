---
name: evidence-report-site
description: Builds a single-file interactive HTML report from a brand-impersonation case, where every number, state and chart opens the evidence behind it. Use when asked to write up, present or share the findings of a phishing or fake-site hunt as a page, a report or a site, or to rebuild a report after the case data changed.
---

# Evidence report site

The output is one `.html` file that opens from disk, reads well for someone with five minutes, and lets a sceptical reader check any claim in one click. `build.py` computes every count, state and date from the raw evidence. You write the sentences and choose what the page says first.

Input: a case folder produced by the `brand-phishing-hunt` skill (`case.json`, `evidence/raw/`, `shots/`). The full contract is in [references/data-contract.md](references/data-contract.md). A complete working case is in `examples/demo/`.

## What the page has

- A fixed side rail with one item per section, scroll tracking and a search box that filters the host table.
- An opening with the conclusion as the title, up to four numbers, a caveat about what was actually seen, and a glossary.
- A radar of all hosts: ring by strength of evidence, sector by hosting, height by state, lines between hosts of the same family. It is 3D when Three.js loads and 2D otherwise, with the same data and the same clicks.
- A table of all hosts with search, group chips, state, type, hosting and origin filters, and sortable columns.
- A drawer per host: what was seen and how it was looked at, state with the raw answer, registration, capture record, embedded screenshots, family, links to third-party evidence. The host itself is text, never a link.
- Sections for the summary, the searches, how the scam works (your diagram plus a breakdown by type), hosts that answer, families, infrastructure (registration timeline, hosting and registrar bars), detection signals, priorities, open items and sources.
- An "Evidence" button next to every number and figure. It opens a window with how it was measured, the command, and the raw rows.
- A CSV of the host list next to the report.

## Steps

1. Read `case.json`, the summaries in `evidence/raw/` and the output of `timeline.py`. Decide the three things the reader must leave with. They become the title, the summary messages and the first priority.
2. Write the report keys of `case.json`: `meta`, `kpis`, `caveat`, `glossary`, `sections`, and `evidence` for the claims the built-in windows do not cover. Start from `examples/demo/case.json` and keep the section order unless the case asks for another.
3. Draw the flow of the scam as an SVG file in the case folder and point the `flow` section at it. One diagram, the path a victim follows, with the step where the fake page enters marked. Use `var(--accent)`, `var(--warn)` and the other theme variables for colour, so the figure follows the theme.
4. Build:

```bash
.venv/bin/python .agents/skills/evidence-report-site/scripts/build.py cases/<case>
```

5. Fix what the build refuses, then check in a browser:

```bash
.venv/bin/python .agents/skills/evidence-report-site/scripts/check.py cases/<case>/report.html --shots cases/<case>/check
```

6. Look at the screenshots the check saved, at desktop and phone width. Then read the page once as someone who was not in the hunt.

## Rules of the text

- Numbers come from tokens. Write `{{n.confirmed_on}}`, not the digit. The build fails on an unknown token and prints the list of valid ones. A number that has no token is a number the data does not support yet: add the data, or drop the sentence.
- Pin the headline numbers in `asserts`. If a later check changes a count, the build stops and you reread the sentences that depended on it.
- Titles state the conclusion. "Five confirmed sites still answer", not "Active sites".
- Every number carries its base and its date in the same sentence or in the detail under it.
- Say what was seen and what was not. A page that answers but was not seen is not described as a scam page. An estimate is called an estimate. When live hosts found by name variation were not seen, the first lines of the page say how many and why.
- Keep the action queues apart. A removal request is suggested only for confirmed hosts that answer with no block. Hosts behind a phishing warning go to "confirm the takedown". Suspects, reported hosts and brand use with no harm step go to "look in an isolated environment" or to the brand team. They never enter a removal queue.
- Each fact lives in one section. Other sections link to it.
- Limits go in the `open` section, each with an owner or "no owner": what was not seen, which searches were cut or failed, what the method cannot find.
- Candidates that were found and left out are in `triage.tsv`, each with a reason. The page shows them in a collapsed table, and the built-in `triage` window counts them by reason. Cite those counts with the `search.triage_out.<reason>` tokens.
- No personal data from scam pages or from victims' reports. No instructions on how to build or run a scam page.
- The report describes findings. It does not narrate how the work went, and it does not name tools or people that are not sources.
- If the case sets `meta.forbid_chars`, the build rejects those characters in authored text. The demo forbids the em dash, the en dash and the semicolon.

## Rules of the page

- Theme: set `theme.accent`, `theme.warn` and `theme.ok` in `case.json` to the brand's colours. Inks and tints are derived. The build fails if the accent or a derived text colour falls below 4.5:1 on the card: the accent carries white text on buttons, so a bright brand colour needs its darker shade here. The default is a neutral blue. Fonts default to the system stack. Set `theme.font_css_url` and `theme.font_family` to load a web font.
- Logo: `theme.logo` takes the path of an SVG file the analyst provides. Without it the rail shows only the title. Do not draw a logo.
- Do not edit the built `report.html`. Change `case.json` or, for something every report needs, `assets/template.html` and `assets/labels.<lang>.json`.
- The template follows the `antislop` rules (third-party skill by Miqdad Badjuber, copied in `.agents/skills/antislop`, see its `NOTICE.md`). Load that skill before changing the template or the labels, and keep to it: no uppercase tracking labels, no coloured side stripes, no entrance animation, tables and lists instead of walls of identical cards, native buttons in table rows, visible labels on inputs.
- Accessibility is part of done: one `h1`, landmarks, focus visible, the drawer keeps Tab inside and closes with Escape like the windows, filters keep the keyboard focus when they change, rail items keep their names when the rail shrinks to dots, colour is never the only signal (groups carry a number, states carry a word), touch targets of 44px on coarse pointers, and reduced motion stops the radar spin.
- The page must work from `file://` with the network off. The only external resource is Three.js for the 3D radar, loaded with an integrity hash and a second CDN as fallback.

## Before handing over

Read the lines that `build.py` prints starting with `review:` and settle each one. Then run `check.py` and read its output. It opens every evidence window and every drawer, exercises the filters, looks for horizontal scroll at four widths and loads the page with the network blocked. Report what it printed. If you could not run it, say so.

Give the analyst the path of `report.html` and `hosts.csv`, the three conclusions of the page, and what is in the open section. The report stays on the analyst's machine until they decide where it goes.
