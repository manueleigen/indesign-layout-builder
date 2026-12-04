# How the InDesign Layout Builder works

A technical write-up of `tools/`. For using it, see [README.md](README.md).

## The idea in one paragraph

The builder separates three things: **the source text** (read once, word for word, into typed blocks),
**the layout decisions for one publication** (a short page plan in YAML that says which blocks go where
and in which component), and **the design** (only in the InDesign template: styles, masters, object and
table styles, sample pages). A **layout profile** connects tools and template: it names the template's
styles, masters and object styles and holds the few geometry values that cannot be read from the
document. Python resolves text and plan into one job file; JavaScript inside InDesign turns the job into
pages, measuring every frame with InDesign's own composer. Nothing in the job carries a size, colour or
font. Geometry is written as lines of the baseline grid, and the template decides what a line is.

```
sources/*.docx|*.pdf ──intake.py──► build/content.json ──┐
publication.yaml ─────────────────────────────────────────┤
profile.yaml ─────────────────────────────────────────────┼─prepare.py─► build/job.txt ──┐
fixes.json ───────────────────────────────────────────────┘ (timeline.py)               │
template.indt ──────────────────────────────────────────────────────────────────────────┤
                                                           builder.js in InDesign ◄─────┘
                    start → build (resumable) → finish → check → export
                                    │                      │
                                    ▼                      ▼
                     <name>.indd, PDFs, previews    build/check.json ─check.py─► fixes.json
```

## 0. The profile (`layout_profile.py`)

`load(folder, pub)` merges three layers: the defaults in `layout_profile.py`, the profile file named by
`profile:` in `publication.yaml`, and `profile_overrides:` from the publication. Paths in the profile
(template, font folder) are relative to the profile file; `template:` in the publication overrides the
profile's. A few values are derived when left empty: the right edge of labels (the wide measure), the
x ranges of the `lessons` rows (from the columns), the default master of a section with a head, and the
area of `auto` flows. `prepare.py` writes the profile into the job (without local paths), so the builder
reads every name from `job.profile`.

## 1. Intake (`intake.py`)

Reads every source named in `publication.yaml` and writes `build/content.json`: a list of blocks per
source, each with an id (`b000`… for `main`, the source key as prefix for others: `de003`, `abbr012`;
items inside a box `b043.2`).

Block types: `h1 h2 h3 p li table box figure names quote abstract`. Text keeps inline marks: `**bold**`,
`__italic__`, a manual line break as a line feed.

**Word** (`.docx`): the XML of `word/document.xml` is parsed directly (no Word library). Runs inside
`<w:del>` are dropped, so tracked changes count as accepted. A paragraph is `h1`–`h3` by its style name
(`Heading N` / `Überschrift N`). It is `li` when it has numbering properties; `numbering.xml` tells
bullet from number. A paragraph set bold as a whole gets `bold: true`. Word's table of contents is
skipped, from its heading up to the first real heading. With `comments: true`, a paragraph where a
comment starts gets `co: true` (an author can mark a pull quote that way). Tables become rows of cell
texts.

**PDF** (a Word export, for documents without a Word file): pymupdf yields lines with size and bold per
span. Sizes from the plan tell the title, kicker, headings, abstract and quote apart. A heading "1 | Title"
becomes `h1` with `n: 1`. Lines are grouped into paragraphs by vertical gap, first-line indent, and a
short line ending a sentence (thresholds in `pdf.paragraphs`). `(1)`, `1.` and `–` start list items.
`regions` cut tables, boxes and figures out of the running text:
- tables are split into two columns at `col_x`;
- boxes become paragraphs, or a table when they have a `col_x`;
- figures are kept as their source lines.

A line-end hyphen is removed unless the hyphenated word also occurs with its hyphen elsewhere in the
file. Every such decision goes into the report. Names after a given line (signatories) are read column
by column.

**Report** (`build/intake-report.md`): blocks per type and words per source, every block with its id and
a short excerpt. It also lists every line-end hyphen resolved, text that looks wrong (space before
punctuation and the like, listed and never corrected), and characters the profile's font files do not
have (fontTools).

## 2. Prepare (`prepare.py`, `timeline.py`)

Turns the page plan into `build/job.txt`. The plan is the only file with layout decisions per
publication:

```yaml
pages:
  - fixed: A-Cover                     # a sample page of the template, its frames refilled
    fill: {title: [[title, "Annual Report\n2026"], [subtitle, =b001]]}
  - section:                           # starts a new page
      head: =b039                      # head area
      marker: =b043                    # chapter in the footer
      flow:                            # top to bottom
        - cols: b040..b042
        - wide: [{cut: b041, start: "The main finding", style: callout-s, move: true}]
        - area: tint
        - timeline: {heading: =b045, entries: b047..b053, note: =b046}
```

What prepare does:
- **Text references.** `=b039` is a block. `b040..b042` is a range in document order.
  `=b013.heading` is a field. `=meta:main.title` is a value the intake found. Anything else is literal
  layout text and listed in `prepare-report.md`, as are blocks the plan leaves out.
- **Cuts.** `{cut: b041, start, end, cap, plain}` takes a passage for a pull quote. With `move: true`
  the passage leaves its paragraph and the call-out stands in its place. These moves are found in a
  first pass over the whole plan, so the source paragraph is shortened wherever it appears.
- **Typography.** Straight quotes become typographic ones (`quotes:` sets the four characters).
  `replace` swaps characters the font lacks.
- **Fixes.** `fixes.json` maps a word to a pattern: `capa~bil~i~ties` inserts soft hyphens (only in
  styles that hyphenate, profile `hyphenating`), a word without `~` gets No Break. A hyphenated compound
  without its own entry gets No Break on each part, so it breaks at its hyphen only. Marks are never
  touched.
- **Styles.** Block type → paragraph style from the profile's `styles` (`p` → `body`, `h2` →
  `heading-s`, `li` → `list-bullet`, a numbered `li` → `list-number`, a bold paragraph → `p-bold`).
  Each section and item can override this with `styles:`, and `lang:` picks the language twins the
  profile lists under `languages`.
- **Generated paragraphs.**
  - `numbered`: number in the profile's number character style, tab, bold head, then the text paragraph.
  - `abbreviations`: a letter heading before each initial, then "AA⇥Meaning".
  - `auto`: a whole range becomes a first-draft flow: text in columns, headings in a wide style as
    full-width items, tables, boxes on the area, figures as placeholders, quotes, abstract, names.
- **Timelines** (`timeline.py`). Entries "**14:26 | Owner**⏎text" are grouped by time and placed on a
  horizontal line to scale. For every combination of sides (above/below) and block widths it computes the
  line breaks, using the advance widths of the profile's font files (fontTools, no kerning, so slightly
  wider than set). Blocks keep clear of the other marks' leaders, and the layout that reaches least far
  down wins. The result is geometry in mm relative to the timeline's own line 0: axis, mark x, leaders
  (with elbows for blocks left of their leader), and blocks with x, width, first baseline and
  pre-broken paragraphs. InDesign only draws it.

The job is JSON written with `ensure_ascii` (so it survives being read through InDesign). Inline marks in
the job: `**strong**`, `__emphasis__`, `⟦cs:name⟧…⟦/⟧` for any character style, `⟦nb⟧…⟦/⟧` for No
Break, U+00AD for a discretionary hyphen, a line feed for a forced line break.

## 3. Build (`builder.js`, runs in InDesign)

### Execution model

`builder.js` is the body of an async function `(app, require, job, opts)`. It is run with
`new AsyncFunction(…)` by `run-build.idjs` (Scripts panel, reads files with UXP storage) or by
`bridge-loader.js`. A bridge's scripts may not be allowed `require('fs')`, so the loader reads a text file
by placing it into a scratch frame and taking its contents, and the job is cached in `globalThis` between
calls. `opts.step` selects the step; `opts.base` is the publication folder, and every path in the job is
relative to it.

A bridge stops a call after a time limit (30 s for [InDesign MCP](https://github.com/manueleigen/indesign-mcp)), so **build is resumable**. All
state lives in a label on the document (`layout-builder`, JSON): the next page entry `i`, the next flow
item `j`, the cursor, the open area, every frame id per page, and anchors (block id → frame and
paragraph). The loop checks the time budget (`opts.budget`) before each flow item and returns
`{done: false}`; the next call goes on from there. From the Scripts panel the budget is unlimited.

### start

1. Sets the script preferences to never interact. A dialog would otherwise block InDesign; with it,
   an alert cancels the operation instead.
2. Opens the `.indt`, which gives an untitled copy.
3. Keeps one sample page per `fixed` entry, matched by master. Before deleting the other sample pages
   it copies what the build reuses to the pasteboard of a kept page:
   - the quotation icons of a small and a large call-out (the anchored first and last character);
   - the label frames (by object style);
   - one sample table per table style.
4. Empties the reading-order article and remembers the template's order on the kept pages.
5. Sets document settings for the flow:
   - [Basic Paragraph] in the profile's default font;
   - no hyphen at a column end;
   - "keep lines together" on wherever "all lines together" is set (it has no effect otherwise);
   - the profile's word-break rule (e.g. words of 8+ letters, 3 before / 4 after).
6. Fills the fixed pages. A frame is found by the first paragraph's style, or style and text
   (`cover-label:Author`). Its contents are replaced, or the frame is removed. Images go into frames by
   object style. Text in the profile's link character style becomes a hyperlink.

### build: the cursor

A section opens a new page with its master and, if it has one, a head area: a frame from line
`head.top_line` into the bleed with the head object style, which grows with its lines. The first baseline
then stands `after_head` lines below the head area's bottom. Otherwise it stands on the master's start
line (`masters.start`). A section marker on that page names the chapter in the footer.

The cursor is the line of the last baseline set. `place(style)` returns the first baseline of the next
item:
- `default_gap` lines by default, or the gap the profile gives the item's first style;
- an area that starts here: `area_pad` lines of padding plus the style's ascent, and the area's
  rectangle is drawn;
- after an area that ended: `after_area` lines below its end;
- no room left: a new page with the section's `next` master, where an open area starts again at the
  top.

**Frame rule.** With a fixed first-baseline offset of 0, a paragraph on the grid takes the first grid
line *below* the frame's top, and one off the grid sits *on* the top. So a frame for baseline line *n*
starts at `(n−1)·B + 0.01` mm, or at `n·B` for off-grid styles (read from the style's "Align to Baseline
Grid", or the profile's `off_grid` pattern). Its bottom is the last allowed baseline + 2 mm. Space before
is ignored at the top of a frame, as in InDesign generally.

**Text.** `setParas` turns the marked text into plain text and ranges, and sets the frame's contents in
one go (one `\r` per paragraph). Then, per paragraph:
- it applies the paragraph style, clearing overrides;
- it sets local spacing (`sb`, `sa`, in lines);
- it sets "start in next column" (`cb`);
- it applies character styles and No Break to each range.

Call-outs get their icons last: NBSP + copy of the template's anchored icon at both ends.

### build: components

| Item | How |
| --- | --- |
| `cols` | One frame per column, `L.nextTextFrame = R`, nothing linked across pages. All remaining paragraphs go into L. If R overflows, the last character in R marks the cut: the cut moves back to a word start (never a split word), the overflow is deleted, and the rest is queued for the next page. A paragraph cut in the middle goes on as `cont`: no space before, no new bullet, no first-line indent. Without overflow the band is balanced: binary search for the lowest common bottom line that still holds the text. `align: bottom` moves each column down until its last baseline is the foot line. |
| `wide` | A full-width frame, filled, shrunk to its last baseline. On overflow it moves to a new page. `keep` sends it on when fewer than `keep_lines` lines would follow it. |
| `area` | A rectangle in the area's swatch on the background layer, behind everything, from bleed to bleed. It runs over a page break to the bleed and starts again at the top of the next page. It closes `area_pad` lines below the last baseline, or at the bleed if the section ends near the foot. |
| `label` | A copy of the template's label frame, its right edge on `labels.right`, on the line of the next heading. |
| `timeline` | Heading on its line, axis across the page in the axis swatch, marks and leaders (drawn as paths) with their object styles, block frames at their first baseline with auto height; the note on its grid line, with an internal link. |
| `table` | `insertionPoint.tables.add` with header row and table style. Column widths and the paragraph style and insets per column come from the template's sample table of the same style. On overflow the table runs on into frames on new pages with its header row. The last frame is shrunk by binary search. |
| `lessons` | Per row: number, head and text frames at the profile's offsets from the row line, a divider between rows; the next row starts `next` lines below the lower of head and text. |
| `names` | One frame with columns, balanced. |
| `figure` | A placeholder: caption, the source lines as a note. |

### finish

- **Reading order:** the article is rebuilt page by page, with the template's order on fixed pages and
  creation order elsewhere. The accessible PDF follows it (`USE_ARTICLES`).
- **Bookmarks:** one text destination and bookmark per head area. (`createTOC` crashed InDesign in
  tests and is not used.)
- **Internal links:** text sources to the paragraph anchored for a block id, one destination shared by
  several links.
- **Clean-up and save:** asset and sample frames are deleted, the file is saved as `<name>.indd`.

### check and export

- **check:**
  - frames with overset text and empty frames on pages;
  - every line of every story that ends inside a word and is followed by a letter (auto hyphenation,
    a discretionary hyphen, or a compound's hyphen), with page and the two halves;
  - the rest of a broken word alone on a paragraph's last line.

  The answer is saved as `build/check.json` (by `run-build.idjs`; through a bridge without file access,
  export a text frame holding it as text-only, with typographer's quotes off so the JSON stays valid).
- **export:**
  - print PDF with the profile's preset, else `[PDF/X-4:2008]`. An alert (a missing glyph, say)
    cancels it rather than waiting;
  - accessible PDF as interactive PDF: tags, tab order from the structure, fit page, all pages. The page
    range of the previous document would otherwise carry over;
  - one JPG per page.

## 4. After the build (`check.py`, `fit_page.py`)

`check.py` judges every break in `check.json`:
- the dictionary must allow it (pyphen; other dictionaries for words of listed sources and, optionally,
  for words in italics);
- at least `before` letters before and `after` after the break, shorter words than `min_word` never
  break (profile `hyphenation`);
- names never break; a compound only at its hyphen;
- no single word alone on a last line.

`--write` adds a pattern for each offending word to `fixes.json`. The next prepare and build apply it;
two rounds usually leave none.

`fit_page.py` sets OpenAction `/Fit` and single-page layout in PDFs of A4 and larger (pikepdf).

## 5. What it costs and where it stops

- **Speed:** 19 pages with two timelines and three tables take about 3 s to open and 11 s to build.
  InDesign gets much slower with many documents open; scratch documents must be closed.
- **Template contract:** everything the builder needs from a template is named in the profile
  (`profiles/example.yaml`). Geometry the builder holds itself (columns, start lines per master, gaps,
  the `lessons` offsets) also comes from the profile; reading more of it from the template is in
  [NEXT-STEPS.md](NEXT-STEPS.md).
- **Adding a component:** an item type in `prepare.py` (`flow()`, resolve text to paragraphs or compute
  geometry), and a method on the builder that uses `place()` for its first line and sets `cur.y` to its
  last. Styles and object styles it needs go into the template first, their names into the profile.
