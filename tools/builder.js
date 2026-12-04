// InDesign Layout Builder: build/job.txt (from prepare.py) -> InDesign document.
//
// Runs inside InDesign (UXP). Called with (app, require, job, opts) by run-build.idjs or bridge-loader.js:
//   opts.base   folder of the publication (ends with /); paths in the job are relative to it
//   opts.doc    name of the document being built (after 'start')
//   opts.step   'start'    open the template as an untitled copy, keep the sample pages the plan fills, fill them
//               'build'    place the page entries of the plan, from where the last call stopped; returns
//                          {done:false} when the time budget (opts.budget ms, default 20000) is used up
//               'finish'   reading order, bookmarks, internal links, save <name>.indd in opts.base
//               'check'    report: overset, empty frames, words broken at line ends (for check.py)
//               'export'   <name>.pdf (print), <name>_accessible.pdf (interactive, tagged), previews/
// Every frame of running text holds one column; the two columns of a page are linked to each other only.
// Names and geometry come from job.profile (see profiles/example.yaml); positions are lines of the
// baseline grid (B mm) counted from the top of the page.

const I = require('indesign');
const P = job.profile;
const B = P.grid.baseline;
const T0 = Date.now();
const COL = P.grid.columns;              // mm, the two text columns
const WIDE = P.grid.wide;                // mm, full width
const SP = P.spacing;
const TAG = 'layout-builder';            // labels of the document and of helper frames
const d0 = opts.doc ? app.documents.itemByName(opts.doc) : null;

// ------------------------------------------------------------------ helpers
const _ps = {}, _cs = {};
function S(d, n) {
  if (_ps[n]) return _ps[n];
  const coll = P.style_group ? d.paragraphStyleGroups.itemByName(P.style_group).paragraphStyles : d.paragraphStyles;
  const s = coll.itemByName(n);
  if (!s.isValid) throw new Error('no paragraph style ' + (P.style_group ? P.style_group + '/' : '') + n);
  return (_ps[n] = s);
}
function CS(d, n) {
  if (_cs[n]) return _cs[n];
  const coll = P.style_group ? d.characterStyleGroups.itemByName(P.style_group).characterStyles : d.characterStyles;
  const s = coll.itemByName(n);
  if (!s.isValid) throw new Error('no character style ' + (P.style_group ? P.style_group + '/' : '') + n);
  return (_cs[n] = s);
}
function allStyles(d) {
  return (P.style_group ? d.paragraphStyleGroups.itemByName(P.style_group).paragraphStyles : d.paragraphStyles).everyItem().getElements();
}
function OS(d, n) { return d.objectStyles.itemByName(n); }
function SW(d, n) { return d.swatches.itemByName(n); }
function byId(d, id) {                       // the item itself (TextFrame, Rectangle …), or null
  const it = d.pageItems.itemByID(id);
  return it.isValid ? it.getElements()[0] : null;
}
const _grid = {};
function offGrid(d, style) {                 // a style not aligned to the baseline grid (or no style: a table)
  if (!style) return true;
  if (!(style in _grid)) {
    if (P.off_grid) _grid[style] = new RegExp(P.off_grid).test(style);
    else { try { _grid[style] = !S(d, style).alignToBaseline; } catch (e) { _grid[style] = false; } }
  }
  return _grid[style];
}

// inline marks -> plain text and ranges
function parse(t) {
  let plain = '', st = { b: 0, i: 0, cs: null, nb: 0 }, stack = [], ranges = [];
  const re = /\*\*|__|⟦cs:([^⟧]+)⟧|⟦nb⟧|⟦\/⟧/g;
  let last = 0, m;
  const push = (txt) => {
    if (!txt) return;
    const a = plain.length; plain += txt;
    if (st.b || st.i || st.cs || st.nb) ranges.push({ a: a, b: plain.length, b_: st.b, i: st.i, cs: st.cs, nb: st.nb });
  };
  while ((m = re.exec(t))) {
    push(t.slice(last, m.index)); last = re.lastIndex;
    if (m[0] === '**') st.b ^= 1;
    else if (m[0] === '__') st.i ^= 1;
    else if (m[0] === '⟦nb⟧') { stack.push('nb'); st.nb = 1; }
    else if (m[1]) { stack.push('cs'); st.cs = m[1]; }
    else { const k = stack.pop(); if (k === 'nb') st.nb = 0; else st.cs = null; }
  }
  push(t.slice(last));
  return { plain: plain, ranges: ranges };
}

// the markup of t from plain offset `at` on, with the marks open at that point opened again
function sliceMarkup(t, at) {
  const re = /\*\*|__|⟦cs:[^⟧]+⟧|⟦nb⟧|⟦\/⟧/g;
  let pos = 0, last = 0, m, open = [];
  while ((m = re.exec(t))) {
    const n = m.index - last;
    if (pos + n >= at) break;
    pos += n; last = re.lastIndex;
    if (m[0] === '**' || m[0] === '__') { const k = open.indexOf(m[0]); if (k >= 0) open.splice(k, 1); else open.push(m[0]); }
    else if (m[0] === '⟦/⟧') open.pop();
    else open.push(m[0]);
  }
  return open.join('') + t.slice(last + (at - pos));
}

function charStyleFor(r) {
  const c = P.char_styles;
  if (r.cs) return r.cs;
  if (r.b_ && r.i) return c['strong-emphasis'];
  if (r.b_) return c.strong;
  if (r.i) return c.emphasis;
  return null;
}
function applyRanges(d, chars, ranges, off) {
  for (const r of ranges) {
    const rng = chars.itemByRange(off + r.a, off + r.b - 1);
    const cs = charStyleFor(r);
    if (cs) rng.appliedCharacterStyle = CS(d, cs);
    if (r.nb) rng.noBreak = true;
  }
}

function framePrefs(tf, cols) {
  const p = tf.textFramePreferences;
  p.firstBaselineOffset = I.FirstBaseline.FIXED_HEIGHT;
  p.minimumFirstBaselineOffset = 0;
  p.insetSpacing = [0, 0, 0, 0];
  p.textColumnCount = cols || 1;
  p.verticalJustification = I.VerticalJustification.TOP_ALIGN;
  p.autoSizingType = I.AutoSizingTypeEnum.OFF;
}
function autoHeight(tf) {
  const p = tf.textFramePreferences;
  p.autoSizingReferencePoint = I.AutoSizingReferenceEnum.TOP_CENTER_POINT;
  p.autoSizingType = I.AutoSizingTypeEnum.HEIGHT_ONLY;
}
function lastBaseline(tf) {
  const n = tf.lines.length;
  return n ? tf.lines.item(n - 1).baseline / B : null;
}
function firstBaseline(tf) { return tf.lines.length ? tf.lines.item(0).baseline / B : null; }
function setBottom(tf, mm) { const g = tf.geometricBounds; tf.geometricBounds = [g[0], g[1], mm, g[3]]; }

// set the paragraphs of a frame's story; returns the story
function setParas(d, tf, paras, assets) {
  const segs = paras.map(p => parse(p.t));
  tf.contents = segs.map(s => s.plain).join('\r');
  const st = tf.parentStory;
  const PA = st.paragraphs.everyItem().getElements();
  let off = 0;
  const callouts = [];
  for (let k = 0; k < paras.length; k++) {
    const p = paras[k], par = PA[k];
    if (!par) throw new Error('paragraph count: ' + JSON.stringify(p).slice(0, 80));
    par.applyParagraphStyle(S(d, p.s), true);
    if (p.sb !== undefined) par.spaceBefore = p.sb * B;
    if (p.sa !== undefined) par.spaceAfter = p.sa * B;
    if (p.cb) par.startParagraph = I.StartParagraph.NEXT_COLUMN;
    if (p.cont) {                              // the rest of a paragraph split between pages
      par.spaceBefore = 0;
      if (par.bulletsAndNumberingListType !== I.ListType.NO_LIST) par.bulletsAndNumberingListType = I.ListType.NO_LIST;
      if (par.firstLineIndent < 0) par.firstLineIndent = 0;
    }
    applyRanges(d, st.characters, segs[k].ranges, off);
    const cp = P.callouts.prefix;
    if (cp && p.s.indexOf(cp) === 0 && !p.cont && assets) callouts.push({ k: k, size: p.s.indexOf(P.callouts.large) === 0 ? 'l' : 's' });
    off += segs[k].plain.length + 1;
  }
  // quotation icons of the call-outs: [icon] NBSP text NBSP [icon], copied from the template's own call-outs
  for (let c = callouts.length - 1; c >= 0; c--) {
    const k = callouts[c].k, ic = assets[callouts[c].size];
    if (!ic) continue;
    const P_ = () => st.paragraphs.item(k);
    const n = P_().characters.length;
    const end = P_().characters.item(n - 1).contents === '\r' ? n - 1 : n;
    P_().insertionPoints.item(end).contents = '\u00A0';
    ic.close.duplicate(I.LocationOptions.BEFORE, P_().insertionPoints.item(end + 1));
    P_().insertionPoints.item(0).contents = '\u00A0';
    ic.open.duplicate(I.LocationOptions.BEFORE, P_().insertionPoints.item(0));
  }
  return st;
}

function pageById(d, id) {
  try { const p = d.pages.itemByID(id); if (p.isValid) return p; } catch (e) {}
  for (let i = 0; i < d.pages.length; i++) if (d.pages.item(i).id === id) return d.pages.item(i);
  return null;
}
function pageBox(d) {                        // page size and bleed, mm
  const dp = d.documentPreferences;
  return { w: dp.pageWidth, h: dp.pageHeight, top: dp.documentBleedTopOffset, bottom: dp.documentBleedBottomOffset,
    left: dp.documentBleedInsideOrLeftOffset, right: dp.documentBleedOutsideOrRightOffset };
}

// ------------------------------------------------------------------ state
function loadState(d) { const s = d.extractLabel(TAG); return s ? JSON.parse(s) : null; }
function saveState(d, st) { d.insertLabel(TAG, JSON.stringify(st)); }
function theDoc() {                         // the active document first: another one may have the same name
  if (opts.doc && app.documents.length && app.activeDocument.name === opts.doc) return app.activeDocument;
  return d0 && d0.isValid ? d0 : app.activeDocument;
}

// ------------------------------------------------------------------ start
async function start() {
  app.scriptPreferences.userInteractionLevel = I.UserInteractionLevels.NEVER_INTERACT;   // dialogs would block
  const d = await app.open(opts.base + job.template, true);
  const name = d.name;
  if (P.fonts.default) {
    try { d.paragraphStyles.itemByName('[Basic Paragraph]').appliedFont = P.fonts.default; d.textDefaults.appliedFont = P.fonts.default; } catch (e) {}
  }
  d.viewPreferences.rulerOrigin = I.RulerOrigin.PAGE_ORIGIN;
  d.zeroPoint = [0, 0];
  const st = { doc: name, i: 0, frames: {}, anchors: {}, heads: [], fixedArticle: {}, log: [] };
  // fixed pages: keep one sample page per fixed entry (by master), delete the rest afterwards
  const keep = {};
  job.pages.forEach((pg, k) => {
    if (pg.k !== 'fixed') return;
    for (let i = 0; i < d.pages.length; i++) {
      const p = d.pages.item(i);
      if (p.appliedMaster.isValid && p.appliedMaster.name === pg.sample && !Object.values(keep).includes(p.id)) { keep[k] = p.id; break; }
    }
    if (!keep[k]) throw new Error('no sample page with master ' + pg.sample);
  });
  const keepIds = Object.values(keep);
  // assets from the sample pages (call-out icons, labels, tables), parked on the pasteboard of a kept page
  const pb = keepIds.length ? pageById(d, keepIds[0]) : d.pages.item(0);
  const assetFrame = pb.textFrames.add({ geometricBounds: [0, -120, 60, -20] });
  assetFrame.label = TAG + ':assets';
  st.assets = assetFrame.id;
  assetFrame.contents = 'S\rL';
  const ast = assetFrame.parentStory;
  const found = {};
  if (P.callouts.prefix) {
    for (const s of d.stories.everyItem().getElements()) {
      for (const p of s.paragraphs.everyItem().getElements()) {
        const n = p.appliedParagraphStyle.name;
        if (n.indexOf(P.callouts.prefix) !== 0 || p.characters.length < 4 || p.characters.item(0).contents !== '\uFFFC') continue;
        const k = n.indexOf(P.callouts.large) === 0 ? 1 : 0;
        if (found[k]) continue;
        const last = p.characters.length - (p.characters.lastItem().contents === '\r' ? 2 : 1);
        p.characters.item(last).duplicate(I.LocationOptions.BEFORE, ast.paragraphs.item(k).insertionPoints.item(1));
        p.characters.item(0).duplicate(I.LocationOptions.BEFORE, ast.paragraphs.item(k).insertionPoints.item(1));
        found[k] = true;
      }
    }
  }
  const samples = {};
  for (let i = 0; i < d.pages.length; i++) {
    for (const tf of d.pages.item(i).textFrames.everyItem().getElements()) {
      if (!tf.paragraphs.length) continue;
      let key = null;
      try { if (tf.appliedObjectStyle.name === P.object_styles.label) key = tf.paragraphs.item(0).appliedParagraphStyle.name; } catch (e) {}
      if (tf.tables.length) key = 'table:' + tf.tables.item(0).appliedTableStyle.name;
      if (key && !samples[key]) {
        const dup = tf.duplicate();
        dup.move(pb.parent);
        const g = dup.geometricBounds, n = Object.keys(samples).length;
        dup.geometricBounds = [70 + n * 70, -260, 70 + n * 70 + (g[2] - g[0]), -260 + (g[3] - g[1])];
        dup.label = TAG + ':sample:' + key;
        samples[key] = dup.id;
      }
    }
  }
  st.samples = samples;
  const art = d.articles.itemByName(P.article);
  if (art.isValid) {
    for (const m of art.articleMembers.everyItem().getElements()) {
      try {
        const it = m.itemRef; const pg = it.parentPage;
        if (pg && keepIds.includes(pg.id)) (st.fixedArticle[pg.id] = st.fixedArticle[pg.id] || []).push(it.id);
      } catch (e) {}
    }
  }
  for (let i = d.pages.length - 1; i >= 0; i--) {
    const p = d.pages.item(i);
    if (!keepIds.includes(p.id)) p.remove();
  }
  if (art.isValid) while (art.articleMembers.length) art.articleMembers.item(0).remove();
  st.keep = keep;
  // the document
  const meta = job.meta || {};
  if (meta['running-title'] && P.running_title_variable) {
    const v = d.textVariables.itemByName(P.running_title_variable);
    if (v.isValid) v.variableOptions.contents = meta['running-title'];
  }
  const dp = d.metadataPreferences;
  if (meta.title) dp.documentTitle = meta.title;
  if (meta.author) dp.author = meta.author;
  // no hyphen at the end of a column or page (the columns are separate stories), "keep all lines together"
  // only works with "keep lines together" switched on, and the word-break rule of the profile
  const hy = P.hyphenation;
  for (const s of allStyles(d)) {
    try { s.hyphenateAcrossColumns = false; } catch (e) {}
    try { if (s.keepAllLinesTogether && !s.keepLinesTogether) s.keepLinesTogether = true; } catch (e) {}
    if (hy) try { if (s.hyphenation) { s.hyphenateWordsLongerThan = hy.min_word; s.hyphenateAfterFirst = hy.before; s.hyphenateBeforeLast = hy.after; } } catch (e) {}
  }
  job.pages.forEach((pg, k) => { if (pg.k === 'fixed') fillFixed(d, pg, keep[k], st); });
  saveState(d, st);
  return { doc: name, kept: keep, samples: samples, log: st.log, ms: Date.now() - T0 };
}

function fillFixed(d, pg, pageId, st) {
  const page = pageById(d, pageId);
  const frames = page.textFrames.everyItem().getElements();
  const keyOf = (tf) => {
    if (!tf.isValid || !tf.paragraphs.length) return [];
    const p0 = tf.paragraphs.item(0);
    const s = p0.appliedParagraphStyle.name;
    return [s, s + ':' + p0.contents.replace(/[\r\n\u2028]/g, ' ').trim()];
  };
  for (const f of pg.fill) {
    const tf = frames.find(fr => keyOf(fr).some(k => k === f.key || k.indexOf(f.key) === 0 && f.key.indexOf(':') > 0));
    if (!tf) { st.log.push('fixed ' + pg.sample + ': no frame ' + f.key); continue; }
    if (!f.paras.length) { tf.remove(); continue; }
    setParas(d, tf, f.paras, null);
    links(d, tf.parentStory);
  }
  for (const key of (pg.remove || [])) {
    const tf = frames.find(fr => keyOf(fr).some(k => k === key || k.indexOf(key) === 0));
    if (tf && tf.isValid) tf.remove();
  }
  for (const [key, path] of Object.entries(pg.images || {})) {
    for (const r of page.allPageItems) {
      try {
        if (r.appliedObjectStyle && r.appliedObjectStyle.name === key) {
          r.place(opts.base + path);
          r.fit(I.FitOptions.FILL_PROPORTIONALLY); r.fit(I.FitOptions.CENTER_CONTENT);
        }
      } catch (e) {}
    }
  }
}

// e-mail and web addresses set in the profile's link character style become hyperlinks
function links(d, story) {
  for (const r of story.textStyleRanges.everyItem().getElements()) {
    if (r.appliedCharacterStyle.name !== P.char_styles.link) continue;
    const t = r.contents.replace(/[\r\s]+$/, '');
    if (!t) continue;
    const url = t.indexOf('@') > 0 ? 'mailto:' + t : (t.indexOf('http') === 0 ? t : 'https://' + t);
    try {
      const src = d.hyperlinkTextSources.add(r);
      const dst = d.hyperlinkURLDestinations.add(url, { hidden: true });
      d.hyperlinks.add(src, dst, { name: t + ' ' + src.id });
    } catch (e) {}
  }
}

// ------------------------------------------------------------------ build
function Builder(d, st) {
  this.d = d; this.st = st;
  this.layer = d.layers.itemByName(P.layers.text);
  if (!this.layer.isValid) this.layer = d.layers.item(0);
  this.bg = d.layers.itemByName(P.layers.background);
  if (!this.bg.isValid) this.bg = this.layer;
  this.box = pageBox(d);
  this.x0 = -this.box.left; this.x1 = this.box.w + this.box.right;     // from bleed to bleed
  const af = st.assets ? byId(d, st.assets) : null;
  this.assets = {};
  if (af) {
    const PA = af.parentStory.paragraphs;
    for (const [k, n] of [['s', 0], ['l', 1]]) {
      const cs = PA.item(n).characters.everyItem().getElements().filter(c => c.contents === '\uFFFC');
      if (cs.length >= 2) this.assets[k] = { open: cs[0], close: cs[1] };
    }
    if (!this.assets.l && this.assets.s) this.assets.l = this.assets.s;
    if (!this.assets.s && this.assets.l) this.assets.s = this.assets.l;
  }
}
const BP = Builder.prototype;

// a text frame whose first baseline stands on line `y`: with a fixed first-baseline offset of 0 a paragraph on
// the grid takes the first grid line below the frame's top, one off the grid sits on the top itself
BP.frame = function (page, x, y, bottom, cols, style) {
  const top = offGrid(this.d, style) ? y * B : (y - 1) * B + 0.01;
  const tf = page.textFrames.add({ geometricBounds: [top, x[0], bottom * B + 2, x[1]], itemLayer: this.layer });
  framePrefs(tf, cols);
  this.reg(page, tf);
  return tf;
};
BP.reg = function (page, it) { (this.st.frames[page.id] = this.st.frames[page.id] || []).push(it.id); };
BP.anchor = function (tf, paras) {
  paras.forEach((p, k) => { if (p.id && !this.st.anchors[p.id]) this.st.anchors[p.id] = [tf.id, k]; });
};

BP.newPage = function (master) {
  const d = this.d;
  const p = d.pages.add(I.LocationOptions.AT_END);
  const ms = d.masterSpreads.itemByName(master);
  if (!ms.isValid) throw new Error('no master ' + master);
  p.appliedMaster = ms;
  const s = this.st.cur;
  if (s.area) this.areaRect(p, null, null);     // an open area runs on from the top edge
  s.pageId = p.id; s.master = master;
  const st0 = P.masters.start[master];
  s.y = st0 !== undefined ? st0 : P.masters.default_start;
  s.fresh = true; s.top = true;
  return p;
};
BP.page = function () { return pageById(this.d, this.st.cur.pageId); };

// background area from line `top` (null: the bleed) to line `bottom` (null: the bleed)
BP.areaRect = function (page, top, bottom) {
  const bx = this.box;
  const r = page.rectangles.add({ geometricBounds: [top === null ? -bx.top : top * B, this.x0,
    bottom === null ? bx.h + bx.bottom : bottom * B, this.x1], itemLayer: this.bg });
  const sw = P.areas[this.st.cur.area] || this.st.cur.area;
  r.fillColor = SW(this.d, sw);
  r.strokeColor = SW(this.d, P.swatches.none);
  r.sendToBack();
  this.st.cur.areaId = r.id;
  return r;
};
BP.areaEnd = function (line) {               // close the open area at `line`
  const r = byId(this.d, this.st.cur.areaId);
  if (r) setBottom(r, line * B);
};

// first baseline of the next item: page start, after a head area, or after the previous item
BP.place = function (style, gap) {
  const s = this.st.cur;
  const g = gap !== undefined ? gap : (SP.gap[style] !== undefined ? SP.gap[style] : SP.default_gap);
  const asc = SP.ascent[style] || 1;
  const foot = this.st.sec.foot;
  let y;
  if (s.top) {
    y = s.y;
  } else if (s.pending === 'area-start') {   // the area begins area_pad lines above the item's ascent
    y = Math.ceil(s.y + SP.area_pad + g + asc - 1 - 1e-6);
    if (y <= foot - 1) this.areaRect(this.page(), y - asc - SP.area_pad, null);
  } else if (s.pending === 'area-end') {     // and ends area_pad lines below the last baseline
    const end = Math.ceil(s.y + SP.area_pad - 1e-6);
    this.areaEnd(end);
    y = end + SP.after_area;
  } else {
    y = Math.ceil(s.y + g - 1e-6);
  }
  s.top = false; s.pending = null;
  if (y > foot - 1) {                        // no room left on this page (an open area starts again at the top)
    this.newPage(this.st.sec.next);
    s.top = false;
    return s.y;
  }
  return y;
};

BP.item = function (it) {
  const s = this.st.cur;
  switch (it.k) {
    case 'area':
      if (it.area === 'none' || it.area === false) {
        if (s.area) { if (s.top) this.areaEnd(s.y - SP.area_pad); else s.pending = 'area-end'; }
        s.area = null;
      } else {
        s.area = it.area;
        if (s.top) this.areaRect(this.page(), null, null); else s.pending = 'area-start';
      }
      return;
    case 'page': this.newPage(it.master || this.st.sec.next); return;
    case 'space': s.y += it.lines; return;
    case 'label': s.label = it.paras[0]; return;
    case 'wide': return this.wide(it);
    case 'cols': return this.cols(it);
    case 'timeline': return this.timeline(it);
    case 'table': return this.table(it);
    case 'lessons': return this.lessons(it);
    case 'names': return this.names(it);
    case 'figure': return this.figure(it);
  }
  throw new Error('unknown item ' + it.k);
};

BP.label = function (y) {
  const s = this.st.cur;
  if (!s.label) return;
  const key = s.label.s;
  const sid = this.st.samples[key];
  const smp = sid ? byId(this.d, sid) : null;
  const page = this.page();
  let tf;
  if (smp) { tf = smp.duplicate(); tf.move(page); tf.parentStory.contents = s.label.t; }
  else {
    tf = page.textFrames.add({ itemLayer: this.layer }); tf.contents = s.label.t;
    tf.paragraphs.item(0).applyParagraphStyle(S(this.d, key), true);
    tf.applyObjectStyle(OS(this.d, P.object_styles.label), true);
  }
  tf.label = '';
  const g = tf.geometricBounds, w = g[3] - g[1], h = g[2] - g[0];
  const top = (y - P.labels.raise) * B;
  tf.geometricBounds = [top, P.labels.right - w, top + h, P.labels.right];
  this.reg(page, tf);
  s.label = null;
};

BP.wide = function (it) {
  const s = this.st.cur, d = this.d;
  const y = this.place(it.paras[0].s, it.gap);
  let page = this.page();
  let tf = this.frame(page, WIDE, y, this.st.sec.foot, 1, it.paras[0].s);
  setParas(d, tf, it.paras, this.assets);
  const tooLow = it.keep && (this.st.sec.foot - (lastBaseline(tf) || y)) < SP.keep_lines;   // keeps with what follows
  if ((tf.overflows || tooLow) && !s.fresh) {
    tf.remove(); this.st.frames[page.id].pop();
    page = this.newPage(this.st.sec.next);
    const y2 = this.place(it.paras[0].s, it.gap);
    tf = this.frame(page, WIDE, y2, this.st.sec.foot, 1, it.paras[0].s);
    setParas(d, tf, it.paras, this.assets);
  }
  if (tf.overflows) this.st.log.push('overset: wide ' + it.paras[0].t.slice(0, 40));
  this.anchor(tf, it.paras);
  const lb = lastBaseline(tf) || y;
  setBottom(tf, lb * B + 2);
  this.label(firstBaseline(tf) || y);
  s.y = lb; s.fresh = false;
};

// two columns, one frame each, linked to each other only; the rest goes on to the next page
BP.cols = function (it) {
  const s = this.st.cur, d = this.d;
  let queue = it.paras.slice();
  while (queue.length) {
    let y = this.place(queue[0].s, it.gap);
    const foot = this.st.sec.foot;
    if (y > foot - 2) { this.newPage(this.st.sec.next); y = this.place(queue[0].s, it.gap); }
    const page = this.page();
    const L = this.frame(page, COL[0], y, foot, 1, queue[0].s), R = this.frame(page, COL[1], y, foot, 1, queue[0].s);
    L.nextTextFrame = R;
    const story = setParas(d, L, queue, this.assets);
    this.label(y);
    if (R.overflows) {
      const lastIdx = R.characters.length ? R.characters.lastItem().index : (L.characters.length ? L.characters.lastItem().index : -1);
      const starts = story.paragraphs.everyItem().index;
      let cut = lastIdx + 1;
      const total = story.characters.length;
      let k = starts.length - 1;
      while (k > 0 && starts[k] > cut) k--;
      let at = cut - starts[k];
      if (at > 0) {                          // never split a word: the whole word goes on
        const txt = story.paragraphs.item(k).contents;
        let a = at;
        while (a > 0 && !/[\s\u2028\-–—\/]/.test(txt[a - 1])) a--;
        if (a < at) { cut -= (at - a); at = a; }
      }
      if (cut <= 0) throw new Error('nothing fits in the columns on page ' + page.name);
      const from = at === 0 ? cut - 1 : cut;   // at a paragraph start: its return goes too
      story.characters.itemByRange(from, total - 1).remove();
      this.anchor(L, queue.slice(0, at === 0 ? k : k + 1));
      const rest = queue.slice(k);
      if (at > 0) rest[0] = Object.assign({}, rest[0], { t: sliceMarkup(rest[0].t, at), cont: true, cb: false });
      queue = rest;
      if (it.align === 'bottom') this.alignBottom(L, R, foot);
      s.fresh = false;
      this.newPage(this.st.sec.next);
    } else {
      this.anchor(L, queue);
      let lo = y, hi = foot;                 // balance: the lowest common bottom that still holds the text
      while (lo < hi) {
        const m = (lo + hi) >> 1;
        setBottom(L, m * B + 2); setBottom(R, m * B + 2);
        if (R.overflows) lo = m + 1; else hi = m;
      }
      setBottom(L, lo * B + 2); setBottom(R, lo * B + 2);
      if (it.align === 'bottom') this.alignBottom(L, R, foot);
      const lb = Math.max(lastBaseline(L) || y, lastBaseline(R) || y);
      if (!R.characters.length) R.remove();
      s.y = lb; s.fresh = false;
      queue = [];
    }
  }
};
BP.alignBottom = function (L, R, foot) {
  for (const f of [L, R]) {
    if (!f.isValid || !f.lines.length) continue;
    const dy = Math.round(foot - lastBaseline(f)) * B;
    if (dy > 0.01) { const g = f.geometricBounds; f.geometricBounds = [g[0] + dy, g[1], g[2] + dy, g[3]]; }
  }
};

BP.timeline = function (it) {
  const s = this.st.cur, d = this.d, T = P.components.timeline;
  const y = this.place('timeline', it.gap);
  const l0 = (y - 1) * B;                    // mm of the timeline's line 0
  const page = this.page();
  const h = this.frame(page, WIDE, y, y + 2, 1, it.heading.s); setParas(d, h, [it.heading], null);
  const ax = page.rectangles.add({ geometricBounds: [l0 + it.axis[0], this.x0, l0 + it.axis[1], this.x1], itemLayer: this.layer });
  ax.fillColor = SW(d, P.swatches.axis); ax.strokeColor = SW(d, P.swatches.none);
  for (const x of it.marks) {
    const r = page.rectangles.add({ geometricBounds: [l0 + it.axis[0], x, l0 + it.axis[1], x + T.mark_width], itemLayer: this.layer });
    r.applyObjectStyle(OS(d, P.object_styles.timeline_mark), true);
  }
  for (const [x1, y1, x2, y2] of it.leaders) {
    const ln = page.graphicLines.add({ itemLayer: this.layer });
    ln.paths.item(0).entirePath = [[x1, l0 + y1], [x2, l0 + y2]];
    ln.applyObjectStyle(OS(d, P.object_styles.timeline_leader), true);
  }
  for (const b of it.blocks) {
    const top = l0 + b.baseline;
    const tf = page.textFrames.add({ geometricBounds: [top, b.x, top + 40, b.x + b.w], itemLayer: this.layer });
    framePrefs(tf, 1);
    setParas(d, tf, b.paras, null);
    autoHeight(tf);
    if (b.flip) tf.paragraphs.everyItem().justification = I.Justification.LEFT_ALIGN;
    this.reg(page, tf);
  }
  s.y = y - 1 + it.note_line - 1;
  s.fresh = false;
  if (it.note) {                             // the note below the timeline, its baseline on note_line
    const n = this.frame(page, WIDE, y - 1 + it.note_line, y - 1 + it.note_line + 2, 1, it.note.s);
    setParas(d, n, [it.note], null);
    if (it.note.links) this.st.links = (this.st.links || []).concat(it.note.links.map(l => Object.assign({ frame: n.id }, l)));
    s.y = lastBaseline(n);
  }
};

BP.table = function (it) {
  const s = this.st.cur, d = this.d;
  const y = this.place('table', it.gap);
  const page = this.page();
  const foot = this.st.sec.foot;
  const tf = this.frame(page, WIDE, y, foot, 1, null);
  tf.textFramePreferences.firstBaselineOffset = I.FirstBaseline.ASCENT_OFFSET;
  const smpId = this.st.samples['table:' + it.style];
  const smp = smpId ? byId(d, smpId) : null;
  const rows = it.rows, nc = rows[0].length, width = WIDE[1] - WIDE[0];
  const tab = tf.parentStory.insertionPoints.item(0).tables.add({ columnCount: nc, bodyRowCount: rows.length - (it.head ? 1 : 0), headerRowCount: it.head ? 1 : 0 });
  const ts = d.tableStyles.itemByName(it.style);
  if (ts.isValid) tab.appliedTableStyle = ts;
  tab.contents = [].concat.apply([], rows);
  tab.cells.everyItem().clearCellStyleOverrides(true);
  if (smp && smp.tables && smp.tables.length) {
    // column widths, paragraph style and insets per column from the template's sample table of this style
    const st0 = smp.tables.item(0);
    const sw = st0.columns.everyItem().getElements().map(c => c.width), total = sw.reduce((a, b) => a + b, 0);
    if (sw.length === nc) tab.columns.everyItem().getElements().forEach((c, i) => { c.width = sw[i] / total * width; });
    else tab.columns.everyItem().getElements().forEach(c => { c.width = width / nc; });
    const ref = st0.rows.item(Math.min(1, st0.rows.length - 1));
    for (let c = 0; c < nc; c++) {
      const sc = Math.min(c, st0.columns.length - 1);
      const hp = st0.rows.item(0).cells.item(sc).texts.item(0).appliedParagraphStyle;
      const bp = ref.cells.item(sc).texts.item(0).appliedParagraphStyle;
      const rc = ref.cells.item(sc);
      for (let r = 0; r < tab.rows.length; r++) {
        const cell = tab.rows.item(r).cells.item(c);
        cell.texts.item(0).applyParagraphStyle((r === 0 && it.head) ? hp : bp, true);
        cell.topInset = rc.topInset; cell.bottomInset = rc.bottomInset; cell.leftInset = rc.leftInset; cell.rightInset = rc.rightInset;
      }
    }
  } else {
    if (it.widths) tab.columns.everyItem().getElements().forEach((c, i) => { c.width = it.widths[i]; });
    else tab.columns.everyItem().getElements().forEach(c => { c.width = width / nc; });
    tab.cells.everyItem().getElements().forEach((c, k) => {
      try { c.texts.item(0).applyParagraphStyle(S(d, k < nc && it.head ? P.styles['table-head'] : P.styles['table-body']), true); } catch (e) {}
    });
  }
  for (const c of tab.cells.everyItem().getElements()) {    // inline marks inside cells
    const t = c.contents;
    if (t.indexOf('**') >= 0 || t.indexOf('__') >= 0 || t.indexOf('⟦') >= 0) {
      const pr = parse(t); c.contents = pr.plain;
      applyRanges(d, c.characters, pr.ranges, 0);
    }
  }
  let f = tf;
  while (f.overflows) {                      // on into frames on new pages, the header row repeats
    const p2 = this.newPage(this.st.sec.next);
    this.st.cur.top = false;
    const nf = this.frame(p2, WIDE, this.st.cur.y, foot, 1, null);
    nf.textFramePreferences.firstBaselineOffset = I.FirstBaseline.ASCENT_OFFSET;
    f.nextTextFrame = nf; f = nf;
  }
  let lo = f.geometricBounds[0] + 2, hi = f.geometricBounds[2];   // the last frame as high as its rows
  for (let k = 0; k < 14 && hi - lo > 0.3; k++) {
    const m = (lo + hi) / 2; setBottom(f, m);
    if (f.overflows) lo = m; else hi = m;
  }
  setBottom(f, hi + 0.2);
  s.y = Math.ceil((hi + 0.2) / B);
  this.anchor(tf, [{ id: it.id }]);
  s.fresh = false;
};

// numbered statements in rows: number, head and text side by side, a divider between rows
BP.lessons = function (it) {
  const s = this.st.cur, d = this.d, L = P.components.lessons;
  const y = this.place(P.styles['lesson-head'], SP.after_head);
  const page = this.page();
  let D = y + L.first;
  it.rows.forEach((r, k) => {
    if (k) {
      const ln = page.graphicLines.add({ itemLayer: this.layer });
      ln.paths.item(0).entirePath = [[WIDE[0], D * B], [WIDE[1], D * B]];
      ln.applyObjectStyle(OS(d, P.object_styles.divider), true);
    }
    const mk = (x, base, style, t) => {
      const tf = page.textFrames.add({ geometricBounds: [base * B, x[0], base * B + 40, x[1]], itemLayer: this.layer });
      framePrefs(tf, 1); setParas(d, tf, [{ s: style, t: t }], null);
      autoHeight(tf);
      this.reg(page, tf); return tf;
    };
    mk(L.number_x, D + L.number, P.styles['lesson-number'], String(k + 1));
    const h = mk(L.head_x, D + L.head, P.styles['lesson-head'], r.head);
    const b = mk(L.body_x, D + L.body, P.styles['lesson-body'], r.body);
    this.anchor(h, [{ id: r.id }]);
    D = Math.max(lastBaseline(h), lastBaseline(b)) + L.next;
  });
  s.y = D - L.next; s.fresh = false;
};

BP.names = function (it) {
  const s = this.st.cur, d = this.d, style = P.styles.names;
  const y = this.place(style, it.gap);
  const page = this.page();
  const tf = this.frame(page, WIDE, y, this.st.sec.foot, it.cols, style);
  tf.textFramePreferences.textColumnGutter = COL[1][0] - COL[0][1];
  setParas(d, tf, it.names.map(n => ({ s: style, t: n, sb: 0 })), null);
  let lo = y, hi = this.st.sec.foot;
  while (lo < hi) { const m = (lo + hi) >> 1; setBottom(tf, m * B + 2); if (tf.overflows) lo = m + 1; else hi = m; }
  setBottom(tf, lo * B + 2);
  s.y = lo; s.fresh = false;
};

BP.figure = function (it) {                  // a placeholder until the figure is drawn
  this.wide({ k: 'wide', paras: [{ s: P.styles.caption, t: (it.label ? '**' + it.label + '** ' : '') + it.caption, id: it.id },
    { s: P.styles.note, t: 'Figure to be drawn. Source: ' + it.lines.join(' · ') }] });
};

BP.sectionStart = function (sec) {
  const d = this.d;
  this.st.sec = { foot: sec.foot || P.grid.foot, next: sec.next || P.masters.default_next };
  this.st.cur = this.st.cur || {};
  this.st.cur.area = null; this.st.cur.pending = null; this.st.cur.label = null;
  const page = this.newPage(sec.master);
  if (sec.start) this.st.cur.y = sec.start;
  if (sec.head) {                            // the head area grows with its lines (object style, auto height)
    const top = P.head.top_line * B;
    const hf = page.textFrames.add({ geometricBounds: [top, this.x0, top + 20, this.x1], itemLayer: this.layer });
    hf.contents = parse(sec.head.t).plain;
    hf.paragraphs.item(0).applyParagraphStyle(S(d, sec.head.s), true);
    hf.applyObjectStyle(OS(d, P.object_styles.head), true, false);
    this.reg(page, hf);
    if (sec.head.id) this.st.anchors[sec.head.id] = [hf.id, 0];
    this.st.heads.push(hf.id);
    this.st.cur.y = Math.round(hf.geometricBounds[2] / B) + SP.after_head;
  }
  if (sec.marker !== undefined) {
    try { d.sections.add(page, { marker: sec.marker, continueNumbering: true, includeSectionPrefix: false }); }
    catch (e) { try { page.appliedSection.marker = sec.marker; } catch (e2) {} }
  }
};
BP.sectionEnd = function () {
  // an open area runs to the bleed when the text nearly reaches the foot, else it closes below the text
  if (this.st.cur.area && this.st.sec.foot - this.st.cur.y >= 2 * SP.area_pad) this.areaEnd(this.st.cur.y + SP.area_pad);
  this.st.cur.area = null;
};

async function build() {
  const d = theDoc();
  const st = loadState(d);
  const b = new Builder(d, st);
  const budget = opts.budget || 20000;
  while (st.i < job.pages.length) {
    if (Date.now() - T0 > budget) break;
    const pg = job.pages[st.i];
    try {
      if (pg.k === 'fixed') {
        pageById(d, st.keep[st.i]).move(I.LocationOptions.AT_END);
      } else {
        if (st.j === undefined || st.j === null) { b.sectionStart(pg); st.j = 0; saveState(d, st); }
        while (st.j < pg.flow.length) {      // item by item, so that a long section can resume
          if (Date.now() - T0 > budget) { saveState(d, st); return { done: false, i: st.i, j: st.j, of: job.pages.length, pages: d.pages.length, log: st.log, ms: Date.now() - T0 }; }
          b.item(pg.flow[st.j]);
          st.j++;
          saveState(d, st);
        }
        b.sectionEnd();
        st.j = null;
      }
    } catch (e) {
      saveState(d, st);
      return { error: String(e), stack: String(e.stack).split('\n').slice(0, 6).join(' | '), i: st.i, j: st.j, pages: d.pages.length, log: st.log };
    }
    st.i++;
    saveState(d, st);
  }
  return { done: st.i >= job.pages.length, i: st.i, of: job.pages.length, pages: d.pages.length, log: st.log, ms: Date.now() - T0 };
}

// ------------------------------------------------------------------ finish
async function finish() {
  const d = theDoc();
  const st = loadState(d);
  const art = d.articles.itemByName(P.article);  // reading order: template order on fixed pages, build order elsewhere
  if (art.isValid) {
    while (art.articleMembers.length) art.articleMembers.item(0).remove();
    for (let i = 0; i < d.pages.length; i++) {
      const p = d.pages.item(i);
      const ids = st.fixedArticle[p.id] || (st.frames[p.id] || []);
      for (const id of ids) {
        const it = byId(d, id);
        try { if (it && (it.constructor.name !== 'TextFrame' || it.contents.length)) art.articleMembers.add(it); } catch (e) {}
      }
    }
  }
  try { while (d.bookmarks.length) d.bookmarks.item(0).remove(); } catch (e) {}
  for (const id of st.heads) {                    // a bookmark per head area
    const hf = byId(d, id);
    if (!hf) continue;
    try {
      const dst = d.hyperlinkTextDestinations.add(hf.parentStory.insertionPoints.item(0), { name: hf.contents.replace(/\s+/g, ' ').slice(0, 60) });
      d.bookmarks.add(dst, { name: hf.contents.replace(/[\s\u2028]+/g, ' ').trim() });
    } catch (e) { st.log.push('bookmark: ' + e); }
  }
  for (const l of (st.links || [])) {             // internal links to the paragraph of a block
    try {
      const n = byId(d, l.frame);
      const a = st.anchors[l.to];
      if (!a || !n) { st.log.push('link: no anchor ' + l.to); continue; }
      const tgt = byId(d, a[0]);
      const t = n.parentStory.contents, at = t.indexOf(l.text);
      if (at < 0) continue;
      const src = d.hyperlinkTextSources.add(n.parentStory.characters.itemByRange(at, at + l.text.length - 1));
      let dst = d.hyperlinkTextDestinations.itemByName(l.to);
      if (!dst.isValid) dst = d.hyperlinkTextDestinations.add(tgt.parentStory.paragraphs.item(a[1]).insertionPoints.item(0), { name: l.to });
      d.hyperlinks.add(src, dst, { name: l.text + ' ' + src.id });
    } catch (e) { st.log.push('link: ' + e); }
  }
  for (const it of d.pageItems.everyItem().getElements()) {   // helper frames go
    try { if (String(it.label).indexOf(TAG + ':') === 0) it.remove(); } catch (e) {}
  }
  saveState(d, st);
  await d.save(opts.base + job.name + '.indd');
  return { saved: opts.base + job.name + '.indd', pages: d.pages.length, log: st.log, ms: Date.now() - T0 };
}

// ------------------------------------------------------------------ check
function check() {
  const d = theDoc();
  const out = { overset: [], empty: [], breaks: [], lastWord: [] };
  for (const tf of d.textFrames.everyItem().getElements()) {
    let pg = null; try { pg = tf.parentPage; } catch (e) {}
    if (!pg || !pg.isValid || pg.parent.constructor.name === 'MasterSpread') continue;   // pasteboard, masters
    if (tf.overflows && !(tf.nextTextFrame && tf.nextTextFrame.isValid)) out.overset.push(pg.name + ': ' + tf.parentStory.contents.slice(0, 40));
    if (!tf.parentStory.contents.length) out.empty.push(pg.name);
  }
  const L = 'A-Za-zÀ-ɏ';
  const endIn = new RegExp('[' + L + '\u00AD-]$'), startIn = new RegExp('^[' + L + ']');
  for (const st of d.stories.everyItem().getElements()) {
    const n = st.lines.length;
    if (n < 2) continue;
    const lines = st.lines.everyItem().contents;
    let frames = null;
    for (let k = 0; k < n - 1; k++) {
      const a = lines[k], b = lines[k + 1];
      if (/[\r\u2028\n]$/.test(a)) continue;
      if (endIn.test(a) && startIn.test(b)) {     // a line that ends inside a word
        if (!frames) frames = st.lines.everyItem().parentTextFrames;
        let page = '?'; try { page = frames[k][0].parentPage.name; } catch (e) {}
        const w0 = (a.match(new RegExp('[' + L + '\u00AD-]+$')) || [''])[0].replace(/\u00AD/g, '');
        const w1 = (b.match(new RegExp('^[' + L + '\u00AD-]+')) || [''])[0].replace(/\u00AD/g, '');
        out.breaks.push([page, w0 + '|' + w1]);
        if ((k + 2 === n || /[\r\u2028\n]$/.test(b)) && b.replace(/[\r\u2028\n\s]+$/, '').split(/\s+/).length === 1) out.lastWord.push([page, w0 + w1]);
      }
    }
  }
  return out;
}

// ------------------------------------------------------------------ export
async function exportAll() {
  const d = theDoc();
  const base = opts.base + job.name;
  const res = {};
  app.scriptPreferences.userInteractionLevel = I.UserInteractionLevels.NEVER_INTERACT;   // an alert cancels, never blocks
  let pr = app.pdfExportPresets.itemByName(P.export.print_preset);
  if (!pr.isValid) pr = app.pdfExportPresets.itemByName('[PDF/X-4:2008]');
  const pp = app.pdfExportPreferences;
  pp.viewPDF = false; pp.pageRange = I.PageRange.ALL_PAGES;
  try { await d.exportFile(I.ExportFormat.PDF_TYPE, base + '.pdf', false, pr); res.print = base + '.pdf'; }
  catch (e) { res.printError = String(e) + ' (an alert, e.g. a glyph missing in the font)'; }
  try {
    const ip = app.interactivePDFExportPreferences;
    ip.pdfMagnification = I.PdfMagnificationOptions.FIT_PAGE;
    ip.pdfDisplayTitle = I.PdfDisplayTitleOptions.DISPLAY_DOCUMENT_TITLE;
    ip.generateThumbnails = false;
    ip.includeStructure = true;
    ip.usePDFStructureForTabOrder = true;
    ip.exportReaderSpreads = false;
    ip.viewPDF = false;
    ip.pageRange = I.PageRange.ALL_PAGES;    // a range left from another document would export nothing
    d.taggedPDFPreferences.structureOrder = I.TaggedPDFStructureOrderOptions.USE_ARTICLES;
    await d.exportFile(I.ExportFormat.INTERACTIVE_PDF, base + '_accessible.pdf', false);
    res.accessible = base + '_accessible.pdf';
  } catch (e) { res.accessibleError = String(e); }
  if (opts.previews !== false) {
    const jp = app.jpegExportPreferences;
    jp.jpegExportRange = I.ExportRangeOrAllPages.EXPORT_RANGE; jp.exportResolution = 72; jp.jpegQuality = I.JPEGOptionsQuality.HIGH;
    for (let i = 1; i <= d.pages.length; i++) {
      jp.pageString = '+' + i;
      await d.exportFile(I.ExportFormat.JPG, opts.base + 'previews/' + job.name + '_' + String(i).padStart(2, '0') + '.jpg', false);
    }
    res.previews = d.pages.length;
  }
  res.ms = Date.now() - T0;
  return res;
}

if (opts.step === 'start') return await start();
if (opts.step === 'build') return await build();
if (opts.step === 'finish') return await finish();
if (opts.step === 'check') return check();
if (opts.step === 'export') return await exportAll();
throw new Error('unknown step ' + opts.step);
