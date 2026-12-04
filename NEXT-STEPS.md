# Next steps

Every template-specific name and geometry value sits in a layout profile; the tool has been used with one
template so far. What is still needed before it is a general layout-building script, roughly in order of
importance:

## 1. Usable by someone else

- **A neutral sample template** in `templates/` (`.indt` plus `.idml` for readable diffs), with every
  style, master, object style and sample page the profile names, open fonts, and a matching
  `profiles/sample.yaml`.
- **A sample source** (`.docx` with headings, lists, a table, a pull-quote comment, timeline entries)
  and `examples/sample/publication.yaml`, so one command sequence builds a demo document.
- **`inspect` step** in `builder.js`: open a template and write a profile draft from it: style and
  character style names (and groups), masters, object, table and cell styles, swatches, layers, articles,
  text variables, baseline grid, page size, margins and columns per master. Writing a profile by hand is
  the biggest hurdle today.
- **Profile check before building:** report every style, master, object style, swatch, layer and
  preset the profile or plan names that the template lacks (today the build stops at the first missing
  style).
- **Schema and validation** for `publication.yaml` and the profile (JSON Schema), with errors that name
  the line, instead of Python tracebacks; a `version` in the job so builder and prepare can tell a stale
  `builder.txt`.
- **One command line:** `indesign-layout-builder intake|prepare|check|fit <folder>` (a `pyproject.toml`
  package), and a single "build" that drives all InDesign steps through the bridge.
- **Test `run-build.idjs`** from the Scripts panel (written, never run) and document installing it.

## 2. More kinds of templates

- **Read the geometry from the template** instead of the profile: baseline increment and start
  (`gridPreferences`), margins, column count and gutter per master (`marginPreferences`), foot line
  from the bottom margin, first baseline per master from its margin or a master text frame.
- **Baseline grid with an offset:** today line n is n × baseline from the top edge of the page; a grid
  that starts at the top margin or at another offset is not supported.
- **Other column set-ups:** one column, three or more, asymmetric columns (a narrow margin column for
  notes and captions), columns that differ per master. `cols` is built for exactly two linked frames.
- **Facing pages:** left and right pages with mirrored margins and masters (pages are added at the end
  with one set of columns today; spreads are untested).
- **Other page sizes** are read from the document, but heads, areas and labels assume an A4-like layout;
  check them with a small format and a landscape one.

## 3. More of the source

- **Footnotes and endnotes** from Word (`footnotes.xml`, `endnotes.xml`) as InDesign footnotes.
- **Images** from Word (`word/media`, with their alt text) and a real `figure` component: image frame in
  the column or full width, caption, credit, alt text for the accessible PDF. Today `figure` is a
  placeholder.
- **Hyperlinks** from Word (`w:hyperlink` targets are dropped; only their text is kept).
- **List levels** (`w:ilvl`), restarts and custom markers; **character formatting** beyond bold and
  italic (superscript, subscript, small caps) as character styles.
- **Tables:** merged cells, several header rows, cell paragraphs kept as paragraphs (joined with " / "
  today), column widths from the source when the template has no sample table.
- **Word style names** in other languages: heading and TOC styles are recognised by English and German
  names only; make the patterns configurable.
- **More formats:** Markdown and HTML (a clean route from Google Docs or a CMS).
- **PDF intake** is tuned by hand per document (sizes, regions, thresholds); keep it as a fallback.

## 4. More components

- **Table of contents** generated from the head areas and headings (InDesign's `createTOC` crashed in
  tests; build it as text with page references or cross-references).
- **Boxes and sidebars** in their own frames (today a box is an area behind running text).
- **Margin notes and pull quotes in a margin column.**
- **Full-page images and chapter openers.**
- **Fitting:** cover titles and heads fitted to their frame (size or tracking within limits).
- **Running headers per chapter:** section markers are per page; a long section with several chapters
  needs a "Running Header (Paragraph Style)" text variable in the template; document that.
- Keep `timeline` and `lessons` as optional components, and make their look depend only on the template
  and profile (they still encode one layout's proportions).

## 5. Working on a laid-out document

- **Update mode:** bring changed source text into a layout the designer has already polished. The state
  label holds every frame id per page and an anchor per block id; an `update` step could replace text
  block by block and report what no longer fits, instead of a rebuild.
- **Keep manual changes:** mark frames the designer changed, so a rebuild leaves them alone or reports
  them.

## 6. Quality and robustness

- **Tests:** unit tests for intake (small `.docx` fixtures), prepare (golden `job.txt` per example) and
  check; an InDesign integration test that builds the sample and compares its previews with reference
  images (as was done to verify this extraction).
- **Finding the document:** later steps find the built document by name (the active document first);
  use its id instead, so an open document of the same name can never be hit.
- **Failures:** close the untitled document when `start` or `build` fails, and report the flow item and
  page in plain words.
- **Performance:** the state label is rewritten after every flow item (fine for 20 pages, quadratic for
  200); write it less often or keep it in `globalThis` between bridge calls.
- **Accessibility:** paragraph language set from `lang` (not only through style twins), alt text for
  images, a PDF/UA check of the accessible PDF.

## 7. Project

- **Versioning and changelog**, once the job format and the profile keys are stable.
- **Docs:** a short guide "make a template builder-ready" (styles on the grid, sample pages, object
  styles, article, text variables), with screenshots of the sample template.
