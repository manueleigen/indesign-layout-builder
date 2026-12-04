"""Read a publication's source files into build/content.json: the text as typed blocks, word for word.

    python3 tools/intake.py <publication folder>

The folder holds publication.yaml; its `sources` name the source files (paths relative to the folder):

    sources:
      main: {file: ../source/text.docx}                Word: styles, lists, tables, bold/italic runs
      de:   {file: ../source/summary_de.docx, comments: true}
      cs:   {file: ../source/text.pdf, pdf: {...}}      PDF (a Word export): see read_pdf()

Blocks of `main` get the ids b000, b001 …, blocks of every other source its key as prefix (de000 …).
Items inside a box get the box id and their index (b043.0). The source files are never changed.

Block types: h1 h2 h3 p li table box figure names quote abstract. Inline marks in `t`: **bold**,
__italic__; a manual line break of the Word file is kept as a line feed.

Also writes build/intake-report.md: blocks per type, words per source, every line-end hyphen the PDF
reader resolved, text that looks wrong (to check with the author; nothing is corrected), and characters the
profile's fonts do not have.
"""
import json
import os
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

import yaml

import layout_profile

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
REPORT = []


# ------------------------------------------------------------------ Word
def _runs(p, ital=True):
    """(text, bold) per run, without deleted text; italic runs wrapped in __ __."""
    out = []
    dead = {id(r) for d in p.iter(W + 'del') for r in d.iter(W + 'r')}
    for r in p.iter(W + 'r'):
        if id(r) in dead:
            continue
        s = ''
        for el in r:
            if el.tag == W + 't' and el.text:
                s += el.text
            elif el.tag == W + 'tab':
                s += '\t'
            elif el.tag == W + 'br':
                s += '\n'
        if not s:
            continue
        rpr = r.find(W + 'rPr')
        b = rpr.find(W + 'b') if rpr is not None else None
        it = rpr.find(W + 'i') if rpr is not None else None
        if ital and it is not None and it.get(W + 'val') not in ('0', 'false') and s.strip():
            core = s.strip()
            s = s[:len(s) - len(s.lstrip())] + '__' + core + '__' + s[len(s.rstrip()):]
        out.append((s, b is not None and b.get(W + 'val') not in ('0', 'false')))
    return out


def _text(p, mark=True):
    rs = _runs(p, mark)
    plain = ''.join(s for s, _ in rs).strip()
    all_bold = bool(plain) and all(b for s, b in rs if s.strip())
    if not mark or all_bold or not any(b for s, b in rs if s.strip()):
        return plain, all_bold
    out, on = '', False
    for s, b in rs:
        if b != on and s.strip():
            lead = len(s) - len(s.lstrip())
            out += (s[:lead] + '**' + s[lead:]) if b else ('**' + s)
            on = b
        else:
            out += s
    if on:
        out = out.rstrip() + '**'
    out = re.sub(r'\*\*([^*]*?)(\s+)\*\*', r'**\1**\2', out)      # a closing mark before the space
    return out.strip(), False


def _numbering(z):
    """numId -> {level: numFmt} from word/numbering.xml (bullet, decimal …)."""
    try:
        root = ET.fromstring(z.read('word/numbering.xml'))
    except KeyError:
        return {}
    absn = {}
    for a in root.findall(W + 'abstractNum'):
        lv = {}
        for l in a.findall(W + 'lvl'):
            f = l.find(W + 'numFmt')
            lv[l.get(W + 'ilvl')] = f.get(W + 'val') if f is not None else 'bullet'
        absn[a.get(W + 'abstractNumId')] = lv
    out = {}
    for n in root.findall(W + 'num'):
        a = n.find(W + 'abstractNumId')
        out[n.get(W + 'numId')] = absn.get(a.get(W + 'val'), {}) if a is not None else {}
    return out


def _level(style):
    m = re.search(r'(?:berschrift|[Hh]eading) ?(\d)', style or '')
    return int(m.group(1)) if m else 0


def read_docx(path, opts):
    """Paragraphs and tables of a Word file. Tracked changes accepted, Word's table of contents skipped
    (from its heading to the first real heading), comments only flagged (co: a comment starts here)."""
    z = zipfile.ZipFile(path)
    root = ET.fromstring(z.read('word/document.xml'))
    num = _numbering(z)
    out, in_toc = [], False
    for el in root.find(W + 'body'):
        if el.tag == W + 'p':
            t, bold = _text(el)
            if not t:
                continue
            t = t.replace('____', '')
            ppr = el.find(W + 'pPr')
            style, npr = '', None
            if ppr is not None:
                ps = ppr.find(W + 'pStyle')
                style = ps.get(W + 'val') if ps is not None else ''
                npr = ppr.find(W + 'numPr')
            if opts.get('toc', True) and (style.startswith('Inhaltsverzeichnis') or style.startswith('Verzeichnis')
                                          or style.startswith('TOC')):
                in_toc = True
                continue
            if in_toc:
                if not _level(style):
                    continue
                in_toc = False
            lv = _level(style)
            b = {'type': f'h{min(lv, 3)}' if lv else 'p', 't': t, 'style': style}
            if npr is not None and not lv:
                nid = npr.find(W + 'numId')
                il = npr.find(W + 'ilvl')
                fmt = num.get(nid.get(W + 'val') if nid is not None else '', {}).get(
                    il.get(W + 'val') if il is not None else '0', 'bullet')
                b['type'] = 'li'
                b['marker'] = 'bullet' if fmt in ('bullet', 'none') else 'number'
            if bold:
                b['bold'] = True
            if opts.get('comments') and el.find('.//' + W + 'commentRangeStart') is not None:
                b['co'] = True
            out.append(b)
        elif el.tag == W + 'tbl':
            rows = [[' / '.join(_text(p, False)[0] for p in tc.iter(W + 'p') if _text(p, False)[0])
                     for tc in tr.findall(W + 'tc')] for tr in el.iter(W + 'tr')]
            out.append({'type': 'table', 'rows': rows, 'head': True})
    return out


# ------------------------------------------------------------------ PDF (Word exports)
def _pdf_lines(path):
    """Lines per page: (x0, y0, x1, size, [(text, bold)])."""
    import pymupdf
    pages = []
    for pg in pymupdf.open(path):
        ls = []
        for b in pg.get_text('dict')['blocks']:
            for ln in b.get('lines', []):
                segs = [(s['text'], 'Bold' in s['font'] or bool(s['flags'] & 16)) for s in ln['spans']]
                if not ''.join(t for t, _ in segs).strip():
                    continue
                ls.append((ln['bbox'][0], ln['bbox'][1], ln['bbox'][2], round(ln['spans'][0]['size'], 1), segs))
        ls.sort(key=lambda l: (round(l[1] / 3), l[0]))
        pages.append(ls)
    return pages


def _join(parts, known):
    """Join line fragments, resolving line-end hyphens: a hyphenated word that also occurs with its hyphen
    elsewhere in the file keeps it, otherwise the hyphen goes. Every decision goes into the report."""
    out = ''
    for frag in parts:
        frag = frag.strip()
        if not frag:
            continue
        if out.endswith('-**') and frag.startswith('**'):
            out, frag = out[:-2], frag[2:]
        if out.endswith('-') and re.search(r'[A-Za-zÀ-ÿ]-$', out) and re.match(r'[a-zà-ÿ]', frag):
            a = re.search(r"([A-Za-zÀ-ÿ’'-]+)-$", out).group(1)
            b = re.match(r"[A-Za-zÀ-ÿ’'-]+", frag).group(0)
            keep = re.search(r'(?<![\w-])' + re.escape(a + '-' + b) + r'(?![\w])', known) is not None
            REPORT.append(('hyphen', (a + '-' + b) if keep else (a + b), 'kept' if keep else 'joined'))
            out = out if keep else out[:-1]
            out += frag
        elif out.endswith('–') or (out.endswith('-') and not re.search(r'[A-Za-zÀ-ÿ]-$', out)):
            out += ' ' + frag
        else:
            out += (' ' if out else '') + frag
    return re.sub(r'\s+', ' ', out).strip()


def _marked(segs):
    s = ''
    for t, b in segs:
        s += ('**' + t.strip() + '**' + (' ' if t.endswith(' ') else '')) if b and t.strip() else t
    return re.sub(r'\*\*\s*\*\*', ' ', s).rstrip()


def _merge_bold(t):
    t = re.sub(r'\*\*\s+\*\*', ' ', t)
    return re.sub(r'\*\*(\S[^*]*?)-\*\* ?\*\*', r'**\1-', t)


def _plain(l):
    return ''.join(t for t, _ in l[4]).strip()


def _paragraphs(lines, known, right=500, indent=(86, 92), item_x=95, gap=19, list_x=75, dash_x=80):
    """Group body lines into paragraphs and list items (markers: (1), 1., – ). In pt from the page's left
    and top edge: right, a line ending left of it ends its paragraph (after a full stop); indent, a line
    starting between the two values starts a paragraph (first-line indent); item_x, a list item's further
    lines start right of it; gap, more space than this between two lines starts a paragraph; list_x and
    dash_x, a numbered or dashed item starts right of these."""
    items, cur = [], None

    def close():
        nonlocal cur
        if cur:
            cur['t'] = _merge_bold(_join(cur.pop('parts'), known))
            for k in ('x1', 'y', 'page'):
                cur.pop(k, None)
            items.append(cur)
        cur = None

    for (x0, y0, x1, size, segs, page) in lines:
        text = _marked(segs)
        plain = ''.join(t for t, _ in segs).strip()
        if re.fullmatch(r'\(\d+\)|\d+\.', plain):
            close()
            cur = {'type': 'li', 'marker': plain, 'parts': [], 'x1': x1, 'y': y0, 'page': page}
            continue
        m = re.match(r'^(\(\d+\)|\d+\.)\s+(.*)$', plain)
        if m and x0 > list_x and not text.startswith('**'):
            close()
            cur = {'type': 'li', 'marker': m.group(1), 'parts': [text[len(m.group(1)):].strip()], 'x1': x1, 'y': y0,
                   'page': page}
            continue
        if plain.startswith('–') and x0 > dash_x:
            close()
            cur = {'type': 'li', 'marker': '–', 'parts': [text.lstrip('– ')], 'x1': x1, 'y': y0, 'page': page}
            continue
        if cur and cur['type'] == 'li':
            if x0 > item_x and (page != cur['page'] or y0 - cur['y'] < gap):
                cur['parts'].append(text)
                cur['x1'], cur['y'], cur['page'] = x1, y0, page
                continue
            close()
        new = cur is None
        if cur is not None:
            g = y0 - cur['y'] if page == cur['page'] else 16
            prev = re.sub(r'\*', '', cur['parts'][-1] if cur['parts'] else '')
            ended = bool(re.search(r'[.!?:”"]\)?$', prev))
            new = (g > gap or indent[0] < x0 < indent[1] or (ended and cur['x1'] < right)
                   or (text.startswith('**') and ended))
        if new:
            close()
            cur = {'type': 'p', 'parts': [text], 'x1': x1, 'y': y0, 'page': page}
        else:
            cur['parts'].append(text)
            cur['x1'], cur['y'], cur['page'] = x1, y0, page
    close()
    return items


def _two_col(lines, xr, known, row_gap=13):
    """A table of two columns: rows start with a line in the left column; xr = x of the right column; a left
    line less than row_gap pt below the previous one goes on in the same row."""
    rows, cur = [], None
    for l in sorted(lines, key=lambda a: (round(a[1] / 4), a[0])):
        if l[0] < xr - 5:
            if cur and l[1] - cur['ly'] < row_gap:
                cur['l'].append(_marked(l[4]))
                cur['ly'] = l[1]
                continue
            if cur:
                rows.append(cur)
            cur = {'l': [_marked(l[4])], 'r': [], 'ly': l[1]}
        elif cur:
            cur['r'].append(_marked(l[4]))
    if cur:
        rows.append(cur)
    clean = lambda s: _join([re.sub(r'\*\*', '', p) for p in s], known)
    return [[clean(r['l']), clean(r['r'])] for r in rows]


def read_pdf(path, opts):
    """A Word export as PDF. opts (all sizes in pt as the PDF reports them, positions in pt from the top):
        sizes: {title: 22.0, kicker: 9.5, h1: 12.5, body: [10.6], abstract: 10.0, quote: 12.5}
        quote_x: 90            a line in the quote size right of this x is the pull quote, else a heading
        margins: [40, 790]     lines above/below are running heads and folios
        names: "Signed in a personal capacity by"     from this line on: a list of names in columns
        regions: [{page: 5, y: [145, 310], kind: figure|box|table, label: "Figure 1", col_x: 208}]
        paragraphs: {right: 500, indent: [86, 92], item_x: 95, gap: 19, list_x: 75, dash_x: 80}   see _paragraphs()
    Numbered headings ("1 | Title") become h1 with n. Returns blocks and meta found (title, kicker)."""
    pages = _pdf_lines(path)
    known = ' '.join(_plain(l) for ls in pages for l in ls if not _plain(l).endswith('-'))
    sz = opts.get('sizes', {})
    par = opts.get('paragraphs', {})
    par = dict(par, indent=tuple(par['indent'])) if 'indent' in par else par
    top, bot = opts.get('margins', [40, 790])
    regions = opts.get('regions', [])
    stream, reg, names, in_names = [], {}, [], False
    for pn, ls in enumerate(pages):
        for l in ls:
            if l[1] < top or l[1] > bot:
                continue
            if opts.get('names') and _plain(l) == opts['names']:
                in_names = True
                continue
            if in_names:
                names.append((l[0], l[1], _plain(l)))
                continue
            k = next((i for i, r in enumerate(regions) if r['page'] - 1 == pn and r['y'][0] <= l[1] <= r['y'][1]), None)
            if k is not None:
                reg.setdefault(k, []).append(l)
            else:
                stream.append(l + (pn,))
    meta = {}
    if sz.get('title'):
        meta['title'] = _join([_plain(s) for s in stream if s[3] == sz['title']], known)
    if sz.get('kicker'):
        meta['kicker'] = next((_plain(s) for s in stream if s[3] == sz['kicker']), '')
    built = {}
    for k, r in enumerate(regions):
        ls = reg.get(k, [])
        lab = r.get('label', '')
        cl = next((l for l in ls if lab and _plain(l).startswith(lab)), None)
        cap = re.sub(r'^' + re.escape(lab) + r'\s*', '', _plain(cl)).strip() if cl else ''
        body = [l for l in ls if l is not cl]
        if r['kind'] == 'table':
            built[k] = {'type': 'table', 'label': lab, 'caption': cap, 'head': True,
                        'rows': _two_col(body, r['col_x'], known, r.get('row_gap', 13))}
        elif r['kind'] == 'box':
            if r.get('col_x'):
                items = [{'type': 'table', 'head': True, 'rows': _two_col(body, r['col_x'], known, r.get('row_gap', 13))}]
            else:
                items = _paragraphs([l + (0,) for l in body], known, **dict(par, right=r.get('right', 490),
                                    indent=tuple(r.get('indent', (100, 104))), item_x=r.get('item_x', par.get('item_x', 95))))
            built[k] = {'type': 'box', 'label': lab, 'caption': cap, 'items': items}
        else:                                         # a figure: kept as its lines, to be redrawn
            built[k] = {'type': 'figure', 'label': lab, 'caption': cap,
                        'lines': [_plain(l) for l in sorted(body, key=lambda a: (round(a[1] / 4), a[0]))]}
    marks = sorted(((r['page'] - 1, r['y'][0], k) for k, r in enumerate(regions)))
    out, buf, seen = [], [], set()
    body_sizes = sz.get('body', [10.6])
    body_sizes = body_sizes if isinstance(body_sizes, list) else [body_sizes]

    def flush():
        nonlocal buf
        if buf:
            out.extend(_paragraphs(buf, known, **par))
            buf = []

    abstract = []
    for s in stream:
        x0, y0, x1, size, segs, pn = s
        for p, a, k in marks:
            if k not in seen and (pn, y0) > (p, a):
                flush()
                out.append(built[k])
                seen.add(k)
        if size in (sz.get('title'), sz.get('kicker')):
            continue
        if sz.get('abstract') and size == sz['abstract'] and pn == 0:
            abstract.append(_marked(segs))
            continue
        t = _plain(s)
        if size == sz.get('quote') and x0 > opts.get('quote_x', 90):
            flush()
            out.append({'type': 'quote', 't': t})
            continue
        if size == sz.get('h1'):
            flush()
            m = re.match(r'^(\d+)\s*(.*)$', t)
            if m and not m.group(2):
                out.append({'type': 'h1', 'n': m.group(1), 't': ''})
            elif out and out[-1]['type'] == 'h1' and not out[-1]['t']:
                out[-1]['t'] = t
            else:
                out.append({'type': 'h1', 'n': m.group(1), 't': m.group(2)} if m else {'type': 'h1', 't': t})
            continue
        if size not in body_sizes:
            REPORT.append(('size', f'p. {pn + 1}: {size} pt line read as body', t[:60]))
        buf.append(s)
    flush()
    for k in built:
        if k not in seen:
            out.append(built[k])
    if abstract:
        out.insert(0, {'type': 'abstract', 't': _join(abstract, known)})
    if names:
        cols = sorted({round(x) for x, _, _ in names})
        ordered = [n for c in cols for (x, y, n) in sorted(names, key=lambda a: a[1]) if round(x) == c]
        out.append({'type': 'names', 'heading': opts['names'], 'names': ordered})
    return out, meta


# ------------------------------------------------------------------ checks
def suspicious(blocks):
    """Text that may be wrong: listed for the editor, never changed."""
    found = []
    for b in walk(blocks):
        for t in ([b.get('t', '')] + [c for r in b.get('rows', []) for c in r] + b.get('names', [])):
            for pat, why in ((r'\s[,.;:]', 'space before punctuation'), (r'\w -\w', 'space before a hyphen'),
                             (r'  ', 'double space'), (r'\(\s|\s\)', 'space inside brackets'),
                             (r'[^\s(“‘"\'–-]“', 'opening quote after a letter')):
                for m in re.finditer(pat, t):
                    found.append((b['id'], why, t[max(0, m.start() - 25):m.end() + 25]))
    return found


def walk(blocks):
    for b in blocks:
        yield b
        if b.get('items'):
            yield from walk(b['items'])


def words(blocks):
    n = 0
    for b in walk(blocks):
        n += len(re.sub(r'[*_]', '', b.get('t', '')).split())
        n += sum(len(c.split()) for r in b.get('rows', []) for c in r)
        n += sum(len(x.split()) for x in b.get('names', []))
        n += len(b.get('caption', '').split())
    return n


def main(folder):
    pub = yaml.safe_load(open(os.path.join(folder, 'publication.yaml'), encoding='utf-8'))
    content = {'sources': {}, 'blocks': {}, 'meta': {}}
    lines = ['# Intake report', '']
    for key, src in pub['sources'].items():
        path = os.path.normpath(os.path.join(folder, src['file']))
        if path.endswith('.docx'):
            blocks, meta = read_docx(path, src), {}
        elif path.endswith('.pdf'):
            blocks, meta = read_pdf(path, src.get('pdf', {}))
        else:
            sys.exit(f'{key}: unknown file type {path}')
        prefix = 'b' if key == 'main' else key
        for i, b in enumerate(blocks):
            b['id'] = f'{prefix}{i:03d}'
            for j, it in enumerate(b.get('items', [])):
                it['id'] = f"{b['id']}.{j}"
        content['sources'][key] = os.path.relpath(path, folder)
        content['blocks'][key] = blocks
        content['meta'].update({f'{key}.{k}': v for k, v in meta.items()})
        types = {}
        for b in walk(blocks):
            types[b['type']] = types.get(b['type'], 0) + 1
        lines += [f'## {key}: {os.path.basename(path)}', '',
                  f'{len(blocks)} blocks, {words(blocks)} words: ' + ', '.join(f'{v} {k}' for k, v in sorted(types.items())), '']
        for b in blocks:
            t = b.get('t') or b.get('caption') or b.get('heading') or ''
            extra = (f" [{b['marker']}]" if b.get('marker') else '') + (' (bold)' if b.get('bold') else '') + \
                    (' (comment)' if b.get('co') else '') + (f" {len(b['rows'])}×{len(b['rows'][0])}" if b.get('rows') else '')
            lines.append(f"- `{b['id']}` {b['type']}{extra}: {re.sub(r'[*_]', '', t)[:90]}")
        lines.append('')
        sus = suspicious(blocks)
        if sus:
            lines += ['Check with the author (not changed):', ''] + [f'- `{i}` {w}: …{c}…' for i, w, c in sus] + ['']
    prof = layout_profile.load(folder, pub, strict=False)
    text = json.dumps(content['blocks'], ensure_ascii=False)
    for weight in ('regular', 'bold'):            # characters the fonts do not have (missing glyphs in the PDF)
        font = layout_profile.font_file(prof, weight)
        if not font:
            continue
        from fontTools.ttLib import TTFont
        cmap = set(TTFont(font).getBestCmap())
        miss = sorted({c for c in text if ord(c) > 0x7e and ord(c) not in cmap and c not in '\u00a0\u00ad\u2028'})
        if miss:
            lines += [f'## Characters {os.path.basename(font)} does not have', '',
                      'Replace them in publication.yaml (`replace:`) or set them in another font:', ''] + \
                     [f'- {c} (U+{ord(c):04X}), {text.count(c)}×' for c in miss] + ['']
    hy = [r for r in REPORT if r[0] == 'hyphen']
    if hy:
        lines += ['## Line-end hyphens resolved (PDF)', ''] + [f'- {w} ({how})' for _, w, how in hy] + ['']
    other = [r for r in REPORT if r[0] != 'hyphen']
    if other:
        lines += ['## Notes', ''] + [f'- {a}: {b}' for _, a, b in other] + ['']
    os.makedirs(os.path.join(folder, 'build'), exist_ok=True)
    json.dump(content, open(os.path.join(folder, 'build', 'content.json'), 'w', encoding='utf-8'), indent=1,
              ensure_ascii=False)
    open(os.path.join(folder, 'build', 'intake-report.md'), 'w', encoding='utf-8').write('\n'.join(lines))
    print('\n'.join(l for l in lines if l.startswith('#') or 'blocks,' in l))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
