# InDesign Layout Builder

Builds a first InDesign layout of a long document (a report, a policy paper, a white paper) from its Word
or PDF sources, on an existing InDesign template. A designer then works on the result in InDesign like on
any other file; a rebuild starts again from the source text.

The design lives only in the template: paragraph, character, object and table styles, swatches, masters
and sample pages. A **layout profile** (YAML) names those things and gives the few geometry values the
builder cannot read from the document. A **page plan** (`publication.yaml`) says, per publication, which
source text goes where and in which component. Python resolves sources and plan into one job; JavaScript
inside InDesign turns the job into pages, measuring every frame with InDesign's own composer.

```
sources (.docx / .pdf) ──intake.py──► build/content.json + intake-report.md
publication.yaml (page plan) ──┐
profile (template names)  ─────┤
fixes.json (word breaks)  ─────┼─prepare.py──► build/job.txt + build/builder.txt + prepare-report.md
build/content.json ────────────┘   (timeline.py)
build/job.txt ──builder.js (InDesign)──► <name>.indd, <name>.pdf, <name>_accessible.pdf, previews/
                       └─ step check ──► build/check.json ──check.py──► fixes.json (next build)
```

How it works inside: [HOW-IT-WORKS.md](HOW-IT-WORKS.md). What is missing for a general tool:
[NEXT-STEPS.md](NEXT-STEPS.md).

## Requirements

- **Adobe InDesign** with UXP scripting (built and tested with InDesign 2027).
- **A way to run the builder in InDesign:**
  - **InDesign MCP**, an MCP server with a UXP plugin ("InDesign Bridge") that runs JavaScript in
    InDesign: [manueleigen/indesign-mcp](https://github.com/manueleigen/indesign-mcp) (a fork of
    [theloniuser/indesign-uxp-server](https://github.com/theloniuser/indesign-uxp-server) with a
    one-command install on macOS and a packaged plugin). Set it up as its README describes, then send
    `tools/bridge-loader.js` through its `execute_indesign_code` tool;
  - or InDesign's **Scripts panel** with `tools/run-build.idjs` (all steps at once; not tested yet).
- **Python 3.8+** with the packages in `requirements.txt` (`pip install -r requirements.txt`).
- The **font files** of the template's text face (TTF/OTF) for the timeline and the missing-glyph check.
  Fonts are licensed: keep them out of git (`fonts/` is ignored).

## Repository

| Path | What |
| --- | --- |
| `tools/intake.py` | Reads the sources named in `publication.yaml` into typed blocks (`b000`, `b001` … word for word). Word: heading styles, lists, tables, bold/italic, tracked changes accepted, comments flagged. PDF (a Word export): sizes and regions from the plan, line-end hyphens resolved and listed. |
| `tools/prepare.py` | Resolves the page plan into one job: source text by block id, typographic quotes, word-break fixes, timelines computed with the font. Lists blocks the plan leaves out and every piece of layout text that is not from the sources. |
| `tools/layout_profile.py` | Loads a profile: defaults, the profile file, the publication's overrides. |
| `tools/timeline.py` | Horizontal timeline (marks to scale, blocks above and below the line, leaders), measured with the font files. |
| `tools/builder.js` | Runs in InDesign: opens the template as an untitled copy, fills the fixed pages, places the sections page by page, then reading order, bookmarks, links, check, export. |
| `tools/check.py` | Word breaks of a build (from step `check`) against the break rules; `--write` adds fixes to `fixes.json`. |
| `tools/fit_page.py` | Exported PDFs of A4 and larger open in Fit Page view. |
| `tools/bridge-loader.js` | Runs a step of `builder.js` through a bridge that cannot read files. |
| `tools/run-build.idjs` | All steps from InDesign's Scripts panel. |
| `profiles/example.yaml` | Every profile key with its default and a comment. |
| `examples/publication.yaml` | A page plan with every kind of page entry and flow item. |

## The template and its profile

The builder needs a template (`.indt`) that holds:
- paragraph styles for every role (body, headings, lists, call-outs, notes, table cells …), optionally in
  a style group, with "Align to Baseline Grid" set on the styles that sit on the grid;
- character styles for strong, emphasis, links and list numbers;
- masters: one for pages with a head area, one for following pages (more are fine);
- object styles for the head area, labels, timeline marks and leaders, dividers;
- **sample pages:** a cover, an about page, a back page … whose frames the plan refills (one page per
  master; frames are found by the style of their first paragraph), a sample table per table style
  (column widths, cell styles, insets), call-outs with their quotation icons as anchored objects;
- an article for the reading order and a text variable for the running title (both optional).

`profiles/example.yaml` lists every name and value the tools use. Write one profile per template; keys left
out take the defaults. Required: `grid.baseline`, `grid.columns`, `grid.wide`, `grid.foot`,
`masters.default_next`, and a `template`.

## A publication

A folder with `publication.yaml` and, after the first check, `fixes.json`; the build writes `build/`,
`previews/`, `<name>.indd` and the PDFs into it. `examples/publication.yaml` shows every option.

```yaml
name: annual-report
profile: ../profiles/my-template.yaml
sources:
  main: {file: ../source/report.docx}
pages:
  - fixed: A-Cover                 # a sample page of the template, by master; its frames refilled
    fill: {title: [[title, "Annual Report\n2026"], [subtitle, =b001]]}
  - section:                       # starts on a new page
      head: =b010                  # head area
      flow:
        - cols: b011..b020         # running text in two columns
        - table: {ref: b030}
```

Text: `=b039` is a block of the sources (`=b013.heading` a field of it, `=meta:main.title` a value the
intake found); anything else is layout text and listed in `prepare-report.md`. A pull quote is a cut:
`{cut: b041, start: "The main finding", end: "results.", cap: true, plain: true, style: callout-s, move: true}`
(`move`: the passage leaves its paragraph and the call-out stands in its place).

Flow items, top to bottom; the page breaks where it must:

| Item | Result |
| --- | --- |
| `cols: [b040, {ref: b025, style: callout-s, cb: true}]` or `cols: b040..b042` | running text, one frame per column, the two columns of a page linked; balanced; the rest goes on to the next page. `cb`: start in the next column. `align: bottom`: columns end on the foot line. |
| `wide: [[heading-m, =b023], b136]` | full-width text; `keep: true` keeps it with what follows |
| `area: tint` / `area: none` | background area from here / to here (runs on over a page break) |
| `label: English` | a language label beside the next heading |
| `page: B-Text` | a new page with this master |
| `space: 2` | two empty lines |
| `timeline: {heading: =b045, entries: b047..b053, note: =b046, link: {text: Appendix A, to: b139}, flip: [...], above: [...]}` | horizontal timeline from entries "**14:26 \| Owner**⏎text" |
| `table: {ref: b142, style: table-compact}` | table, widths and cell styles from the template's sample of that style; runs on over pages with its header row |
| `lessons: b117..b121` | numbered rows of "**Head.** text": number, head, text, a divider between rows |
| `cols: [{numbered: b029..b038, pairs: true}]` | numbered heads with a text each |
| `cols: [{abbreviations: abbr002..abbr036}]` | list of abbreviations with letter headings |
| `names: b013` | names in three columns |
| `figure: b036` | placeholder with the figure's caption and source lines |
| `auto: b000..b092` | first draft of a whole range: running text in columns, headings, tables, boxes on the area, figures, quotes, abstract, names |

Every item takes `gap: n` (lines before it), `styles: {…}` and `lang: …`.

## Running it

```
python3 tools/intake.py  <publication>
python3 tools/prepare.py <publication>
```

Then the steps of `builder.js` in InDesign, in order:

1. `start`: opens the template as an untitled copy, keeps the sample pages the plan uses and fills them;
2. `build`: places the sections; call it again until it answers `done: true` (it stops before the
   bridge's time limit and goes on where it stopped);
3. `finish`: reading order, bookmarks, internal links, saves `<name>.indd`;
4. `check`: overset, empty frames, every word broken at a line end (save the answer as
   `build/check.json`);
5. `export`: print PDF (preset from the profile), accessible PDF (tagged, reading order from the
   article), one JPG per page.

Through the bridge: set `BASE` and `STEP` in `tools/bridge-loader.js` and send the file. Afterwards
`python3 tools/check.py <publication> --write` (then prepare and build again if it found breaks) and
`python3 tools/fit_page.py <publication>/*.pdf`.

Scripting notes:
- the builder sets `app.scriptPreferences.userInteractionLevel` to never interact before opening
  anything: a font or alert dialog would otherwise block InDesign (and `close()` then does nothing);
- the interactive PDF export keeps the page range of the last document, so the builder sets all pages;
- close other open documents with the same name as the publication;
- InDesign gets slower with many open documents: close scratch documents.

## Status

Used with one template so far (documents of 5 to 19 pages; about 15 s for 19 pages). What other templates
and sources still need: [NEXT-STEPS.md](NEXT-STEPS.md).

## Licence

MIT, see [LICENSE](LICENSE).
