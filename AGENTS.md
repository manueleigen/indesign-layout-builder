# Notes for agents working on this repository

If a local `notes/` folder exists (it is not part of the repository), read `notes/AGENTS.md` first.

- The tools are generic: no template-, client- or project-specific names or values in `tools/`. Every
  style, master, object style, swatch, layer and geometry value comes from the layout profile
  (`profiles/example.yaml` documents every key; defaults in `tools/layout_profile.py`). A new value goes
  into both, with a comment.
- English everywhere: code, names (by role, not by appearance), docs, commit messages.
- `tools/builder.js` runs inside InDesign (UXP) as the body of an async function `(app, require, job,
  opts)`. Keep special characters as escapes (`\u00A0`, `\u00AD`, `\u2028`, `\uFFFC`): a literal U+2028
  breaks a regular expression literal. Check the syntax with
  `node -e "new (Object.getPrototypeOf(async function(){}).constructor)('app','require','job','opts',require('fs').readFileSync('tools/builder.js','utf8'))"`.
- InDesign scripting: set `userInteractionLevel` to never interact before opening documents; close
  scratch documents with `await`; `itemByID` returns a generic page item (use `getElements()[0]`).
- Never commit fonts, built documents, PDFs or source documents of real publications. Working notes go
  into `notes/` (ignored).
- When a change affects how the tool is used or works, update `README.md`, `HOW-IT-WORKS.md` and
  `NEXT-STEPS.md`.
