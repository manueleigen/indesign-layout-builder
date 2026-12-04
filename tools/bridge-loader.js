// Runs one step of builder.js through an InDesign scripting bridge that cannot read files (no require('fs')),
// e.g. InDesign MCP, https://github.com/manueleigen/indesign-mcp (its execute_indesign_code tool).
// Set the constants, send the whole file as the code to execute. Each call should stay under the bridge's
// time limit: run 'build' again until it answers done:true.
//   step: start | build | finish | check | export
const BASE = '/path/to/publication/';  // the publication folder (holds publication.yaml and build/), ends with /
const STEP = 'start';
const RELOAD = false;                  // true after prepare.py or an edit of builder.js
const BUDGET = 20000;                  // ms per 'build' call, below the bridge's time limit
const FONT = '';                       // optional: a font the template uses, set in the scratch document that
                                       // reads the files (avoids a missing-font warning for [Basic Paragraph])

const I = require('indesign');
async function read(path) {            // place the text file into a scratch document and take its text
  app.scriptPreferences.userInteractionLevel = I.UserInteractionLevels.NEVER_INTERACT;   // no dialogs
  const tmp = app.documents.add(false);
  if (FONT) try { tmp.paragraphStyles.itemByName('[Basic Paragraph]').appliedFont = FONT; } catch (e) {}
  const tf = tmp.pages.item(0).textFrames.add({ geometricBounds: [0, 0, 280, 200] });
  const tp = app.textImportPreferences;
  tp.characterSet = I.TextImportCharacterSet.UTF8;
  tp.useTypographersQuotes = false;
  tp.convertSpacesIntoTabs = false;
  tp.stripReturnsBetweenLines = false;
  tp.stripReturnsBetweenParagraphs = false;
  tf.place(path);
  const s = tf.parentStory.contents;
  await tmp.close(I.SaveOptions.NO);
  return s;
}
const g = globalThis;
if (RELOAD || !g.__layoutBuilder || g.__layoutBuilder.base !== BASE) {
  g.__layoutBuilder = { base: BASE, src: await read(BASE + 'build/builder.txt'), job: JSON.parse(await read(BASE + 'build/job.txt')) };
}
const L = g.__layoutBuilder;
const AF = Object.getPrototypeOf(async function () {}).constructor;
const run = new AF('app', 'require', 'job', 'opts', L.src);
const res = await run(app, require, L.job, { base: BASE, step: STEP, doc: L.doc, budget: BUDGET });
if (res && res.doc) L.doc = res.doc;
return JSON.stringify(res);
