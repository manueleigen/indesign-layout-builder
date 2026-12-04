"""Turn publication.yaml (the page plan) and build/content.json into build/job.txt for builder.js.

    python3 tools/prepare.py <publication folder>

The plan says which source text goes where and in which component; prepare resolves every reference to
the source's words, applies typographic quotes and the word-break fixes (fixes.json), computes the
timelines with the font, and writes one job the InDesign builder runs without further decisions. The job
carries the layout profile (style names, masters, geometry; see profiles/example.yaml). prepare also copies
builder.js to build/builder.txt (a bridge without file access reads both by placing them as text).

Text references: "=b039" is block b039 word for word; "=b039.caption", "=b013.heading" a field of it;
"=meta:main.title" a value the intake found; anything else is literal layout text (listed in
build/prepare-report.md as "not from the sources"). A cut takes part of a paragraph for a pull quote:
{cut: b041, start: "The main finding", end: "results.", cap: true}.

Inline marks in the job: **strong**, __emphasis__, ⟦cs:name⟧…⟦/⟧ any character style of the profile's
style group, ⟦nb⟧…⟦/⟧ No Break, U+00AD discretionary hyphen, a line feed a forced line break.
"""
import copy
import json
import os
import re
import shutil
import sys

import yaml

import layout_profile as profiles
import timeline

HERE = os.path.dirname(os.path.abspath(__file__))
NB0, NB1 = '⟦nb⟧', '⟦/⟧'
LITERAL = []


class Plan:
    def __init__(self, folder):
        self.folder = folder
        self.pub = yaml.safe_load(open(os.path.join(folder, 'publication.yaml'), encoding='utf-8'))
        self.prof = profiles.load(folder, self.pub)
        self.st = self.prof['styles']
        self.hyphenating = tuple(self.prof['hyphenating'])
        self.content = json.load(open(os.path.join(folder, 'build', 'content.json'), encoding='utf-8'))
        fx = os.path.join(folder, 'fixes.json')
        self.fixes = json.load(open(fx, encoding='utf-8')) if os.path.exists(fx) else {}
        self.blocks = {}
        for src in self.content['blocks'].values():
            for b in src:
                self.blocks[b['id']] = b
                for it in b.get('items', []):
                    self.blocks[it['id']] = it
        self.order = [b['id'] for src in self.content['blocks'].values() for b in src]
        self.used = set()
        self.smart = self.pub.get('smart_quotes', True)
        self.replace = self.pub.get('replace') or {}    # characters the font lacks: {"→": "–"}
        self.replaced = {}
        self.moved = {}                                 # block id -> passages set as call-outs in their place
        self.find_moves(self.pub.get('pages', []))

    def find_moves(self, x):
        """Cuts with move: true take their passage out of the paragraph (the call-out stands in its place)."""
        if isinstance(x, dict):
            if 'cut' in x and x.get('move'):
                t = self.blocks[x['cut']]['t'].replace('\n', ' ')
                a = t.index(x['start'])
                e = (t.index(x['end'], a) + len(x['end'])) if x.get('end') else len(t)
                self.moved.setdefault(x['cut'], []).append(t[a:e])
            for v in x.values():
                self.find_moves(v)
        elif isinstance(x, list):
            for v in x:
                self.find_moves(v)

    # ---------------------------------------------------------------- text
    def block(self, ref):
        ref = ref.lstrip('=')
        if ref not in self.blocks:
            sys.exit(f'unknown block {ref}')
        self.used.add(ref)
        return self.blocks[ref]

    def ids(self, spec):
        """'b040..b042' or ['b040', 'b041'] -> ids in document order."""
        if isinstance(spec, list):
            out = []
            for s in spec:
                out += self.ids(s)
            return out
        if '..' in spec:
            a, b = spec.split('..')
            return self.order[self.order.index(a):self.order.index(b) + 1]
        return [spec]

    def text(self, v, field='t'):
        """A text value of the plan: '=b009' (source text), '=b013.heading', a cut, or literal."""
        if isinstance(v, dict) and 'cut' in v:
            t = self.block(v['cut'])['t'].replace('\n', ' ')
            a = t.index(v['start'])
            e = (t.index(v['end'], a) + len(v['end'])) if v.get('end') else len(t)
            t = t[a:e].strip()
            if v.get('cap'):
                t = t[0].upper() + t[1:]
            if v.get('plain'):
                t = re.sub(r'\*\*|__', '', t)
            return self.smarten(t)
        if isinstance(v, str) and v.startswith('=meta:'):          # a field the intake found (title, kicker)
            return self.smarten(self.content['meta'].get(v[6:], ''))
        if isinstance(v, str) and re.fullmatch(r'=[\w.]+', v):
            ref = v[1:]
            if ref not in self.blocks and '.' in ref:
                ref, f = ref.rsplit('.', 1)
                return self.smarten(self.block(ref).get(f, ''))
            t = self.block(ref).get(field, '')
            for passage in self.moved.get(ref, []):      # set elsewhere as a call-out
                t = re.sub(r'\s+', ' ', t.replace('\n', ' ').replace(passage, '')).strip()
            return self.smarten(t)
        LITERAL.append(str(v))
        return self.smarten(str(v))

    def smarten(self, t):
        for a, b in self.replace.items():
            if a in t:
                self.replaced[a] = self.replaced.get(a, 0) + t.count(a)
                t = t.replace(a, b)
        if not self.smart:
            return t
        q = self.pub.get('quotes', '“”‘’')                 # opening and closing double, opening and closing single
        out = []
        for i, ch in enumerate(t):
            prev = t[i - 1] if i else ' '
            if ch == '"':
                out.append(q[0] if prev in ' \t\n([*_' else q[1])
            elif ch == "'":
                out.append(q[2] if prev in ' \t\n([*_' else q[3])
            else:
                out.append(ch)
        return ''.join(out)

    def fix(self, t, style):
        """Discretionary hyphens (only in styles that hyphenate) and No Break from fixes.json."""
        if not self.fixes:
            return t
        hy = style.startswith(self.hyphenating)

        def rep(m):
            w = m.group(0)
            pat = self.fixes.get(w.lower())
            if pat is None and '-' in w and hy:            # a compound breaks at its hyphen only
                return '-'.join(rep(re.match(r'.+', part)) if part.lower() in self.fixes else NB0 + part + NB1
                                for part in w.split('-'))
            if pat is None:
                return w
            if '~' in pat:
                if not hy:
                    return w
                out, i = '', 0
                for ch in pat:                          # keep the word's own capitals
                    if ch == '~':
                        out += '\u00ad'
                    else:
                        out += w[i]
                        i += 1
                return out
            return NB0 + w + NB1
        parts = re.split(r'(⟦[^⟧]*⟧)', t)               # never inside a mark
        return ''.join(p if p.startswith('⟦') else re.sub(r"[A-Za-zÀ-ÿĀ-ž]+(?:-[A-Za-zÀ-ÿĀ-ž]+)*", rep, p) for p in parts)

    def lang_style(self, s, lang):
        """The language twin of a style (profile `languages`: {de: {suffix: -de, styles: [body, …]}})."""
        cfg = self.prof['languages'].get(lang) if lang else None
        if cfg and s in cfg.get('styles', []) and not s.endswith(cfg['suffix']):
            return s + cfg['suffix']
        return s

    def para(self, v, defaults, lang=None):
        """A paragraph of the job: {s, t, id?, cb?, sb?, sa?, cont?}."""
        if isinstance(v, list):                         # [style, text, {options}]
            style, t = v[0], v[1]
            opts = v[2] if len(v) > 2 else {}
            p = {'s': style, 't': self.text(t)}
            if isinstance(t, str) and t.startswith('='):
                p['id'] = t[1:]
            if opts.get('cs'):
                p['t'] = f"⟦cs:{opts['cs']}⟧{p['t']}⟦/⟧"
            p.update({k: v_ for k, v_ in opts.items() if k != 'cs'})
        elif isinstance(v, dict) and 'ref' in v:
            b = self.block(v['ref'])
            style = v.get('style') or self.style_for(b, defaults, lang)
            p = {'s': style, 't': self.text('=' + v['ref']), 'id': v['ref']}
            for k in ('cb', 'sb', 'sa', 'wide'):
                if k in v:
                    p[k] = v[k]
        elif isinstance(v, dict) and 'cut' in v:
            p = {'s': v.get('style', self.st['callout']), 't': self.text(v), 'id': v['cut'], 'cut': True}
            for k in ('cb', 'sb'):
                if k in v:
                    p[k] = v[k]
        elif isinstance(v, dict) and 'text' in v:
            p = {'s': v.get('style', self.st['p']), 't': self.text(v['text'])}
            for k in ('cb', 'sb', 'sa'):
                if k in v:
                    p[k] = v[k]
        else:                                           # a block id
            b = self.block(v)
            p = {'s': self.style_for(b, defaults, lang), 't': self.text('=' + v), 'id': v}
        if b_ := self.blocks.get(p.get('id', '')):
            if b_.get('type') == 'li' and b_.get('marker') not in (None, 'bullet', '–', '•') \
                    and p['s'].startswith(self.st['li-number']) and not p.get('cut'):
                p['t'] = f"{b_['marker']}\t{p['t']}"
            if b_.get('type') in ('h1', 'h2', 'h3') and b_.get('n') and not p['t'].startswith(b_['n']):
                p['t'] = f"{b_['n']}\u2002{p['t']}"         # the section number, an en space
        p['t'] = self.fix(p['t'], p['s'])
        return p

    def style_for(self, b, defaults, lang):
        k = b['type']
        if k == 'li' and b.get('marker') not in (None, 'bullet', '–', '•'):
            k = 'li-number'
        if k == 'p' and b.get('bold'):
            k = 'p-bold'                                # a paragraph set bold as a whole: a run-in heading
        s = defaults.get(k) or self.st.get(k) or self.st['p']
        return self.lang_style(s, lang)

    def paras(self, spec, defaults, lang=None):
        out = []
        for v in (spec if isinstance(spec, list) else [spec]):
            if isinstance(v, str) and '..' in v:
                out += [self.para(i, defaults, lang) for i in self.ids(v)]
            elif isinstance(v, dict) and 'numbered' in v:
                out += self.numbered(v, defaults, lang)
            elif isinstance(v, dict) and 'abbreviations' in v:
                out += self.abbreviations(v)
            else:
                out.append(self.para(v, defaults, lang))
        return out

    def numbered(self, v, defaults, lang):
        """Numbered heads with a text each: pairs of blocks (head, text) or blocks "**Head.** text"."""
        ids = self.ids(v['numbered'])
        num = self.prof['char_styles']['number']
        head_style = self.lang_style(v.get('style', self.st['li-number']), lang)
        text_style = self.lang_style(self.st['li-number-text'], lang)
        out, n = [], 0
        pairs = [(ids[i], ids[i + 1]) for i in range(0, len(ids), 2)] if v.get('pairs') else [(i, None) for i in ids]
        for head, body in pairs:
            n += 1
            ht = self.text('=' + head)
            if body:
                ht = ht if ht.startswith('**') else f'**{ht}**'
            out.append({'s': head_style, 't': self.fix(f'⟦cs:{num}⟧{n}⟦/⟧\t{ht}', head_style), 'id': head})
            if body:
                out.append({'s': text_style, 't': self.fix(self.text('=' + body), text_style), 'id': body})
        return out

    def abbreviations(self, v):
        """Entries "AA = Federal Foreign Office (…)": a letter heading (layout text) before each initial."""
        out, letter = [], None
        sep = v.get('separator', ' = ')
        for i in self.ids(v['abbreviations']):
            t = self.text('=' + i)
            if sep not in t:
                continue
            k, d = t.split(sep, 1)
            if k[0].upper() != letter:
                letter = k[0].upper()
                out.append({'s': self.st['abbreviation-letter'], 't': letter, 'cb': False})
            out.append({'s': self.st['abbreviation'], 't': self.fix(f'{k}\t{d}', self.st['abbreviation']), 'id': i})
        return out

    # ---------------------------------------------------------------- pages
    def fixed(self, pg):
        job = {'k': 'fixed', 'sample': pg['fixed'], 'fill': [], 'images': dict(pg.get('images') or {}),
               'remove': pg.get('remove', [])}
        for key, paras in (pg.get('fill') or {}).items():
            job['fill'].append({'key': key, 'paras': [self.para(p, {}) for p in paras]})
        return job

    def auto(self, spec, defaults):
        """A first draft of a flow from a range of blocks: running text in two columns, headings in a wide
        style full width (with their number), tables, boxes (area, caption, content), figures (placeholder),
        quotes (wide call-out), the abstract (wide, on the area), names (in columns)."""
        items, run = [], []
        area = self.prof['auto']['area']
        cap_style = self.st['caption']

        def flush():
            if run:
                items.append({'cols': list(run)})
                run.clear()
        for i in self.ids(spec):
            b = self.blocks[i]
            k = b['type']
            if k == 'table':
                flush()
                if b.get('caption'):
                    items.append({'wide': [[cap_style, f"**{b.get('label', '')}** {b['caption']}".strip()]], 'keep': True})
                items.append({'table': {'ref': i}})
            elif k == 'box':
                flush()
                if area:
                    items.append({'area': area})
                items.append({'wide': [[cap_style, f"**{b.get('label', '')}** {b.get('caption', '')}".strip()]]})
                txt = [it['id'] for it in b['items'] if it['type'] != 'table']
                if txt:
                    items.append({'cols': txt})
                for it in b['items']:
                    if it['type'] == 'table':
                        items.append({'table': {'ref': it['id']}})
                if area:
                    items.append({'area': 'none'})
            elif k == 'figure':
                flush()
                items.append({'figure': i})
            elif k == 'names':
                flush()
                items.append({'wide': [[self.st['names-heading'], f'={i}.heading']]})
                items.append({'names': i})
            elif k == 'quote':
                flush()
                items.append({'wide': [{'ref': i, 'style': self.st['quote']}]})
            elif k == 'abstract':
                flush()
                ab = [{'wide': [{'ref': i, 'style': defaults.get('abstract', self.st['abstract'])}]}]
                items += ([{'area': area}] + ab + [{'area': 'none'}]) if area else ab
            elif k in ('h1', 'h2', 'h3') and (defaults.get(k) or self.st[k]) in self.prof['auto']['wide_styles']:
                flush()
                items.append({'wide': [i], 'keep': True})
            else:
                run.append(i)
        flush()
        return items

    def flow(self, items, defaults, lang):
        out = []
        expanded = []
        for it in items:
            if isinstance(it, dict) and 'auto' in it:
                expanded += self.auto(it['auto'], dict(defaults, **(it.get('styles') or {})))
            else:
                expanded.append(it)
        for it in expanded:
            if isinstance(it, str):
                it = {it: True}
            (k, v), = [(k, v) for k, v in it.items() if k not in ('align', 'lang', 'styles', 'gap', 'keep')]
            d = dict(defaults, **(it.get('styles') or {}))
            lg = it.get('lang', lang)
            o = {'k': k}
            for opt in ('align', 'gap', 'keep'):
                if opt in it:
                    o[opt] = it[opt]
            if k in ('cols', 'wide'):
                o['paras'] = self.paras(v, d, lg)
            elif k == 'area':
                o['area'] = v
            elif k == 'label':
                o['paras'] = [self.para(v if isinstance(v, (list, dict)) else [self.lang_style(self.st['label'], lg), v], d)]
            elif k == 'page':
                o['master'] = v if isinstance(v, str) else None
            elif k == 'space':
                o['lines'] = v
            elif k == 'timeline':
                ids = self.ids(v['entries'])
                head = self.text(v['heading'])
                g = timeline.compute([self.block(i)['t'] for i in ids], head.replace('**', ''), self.prof,
                                     flip=tuple(v.get('flip', ())), above=v.get('above'))
                for b in g['blocks']:                    # the lines are broken already: no fixes
                    for p in b['paras']:
                        p['t'] = self.smarten(p['t'])
                o.update(g)
                o['heading'] = {'s': v.get('heading_style', self.st['timeline-heading']), 't': head}
                if v.get('note'):
                    o['note'] = self.para([self.st['note'], v['note']] if not isinstance(v['note'], dict) else v['note'], d)
                    if v.get('link'):
                        o['note']['links'] = [v['link']]
            elif k == 'table':
                b = self.block(v['ref'] if isinstance(v, dict) else v)
                rows = b['rows'] if b['type'] == 'table' else next(x['rows'] for x in b['items'] if x['type'] == 'table')
                o['rows'] = [[self.fix(self.smarten(c), self.st['table-body']) for c in r] for r in rows]
                o['style'] = (v.get('style') if isinstance(v, dict) else None) or self.st['table']
                o['head'] = b.get('head', True)
                o['id'] = b['id']
                if isinstance(v, dict) and v.get('widths'):
                    o['widths'] = v['widths']
            elif k == 'lessons':
                o['rows'] = []
                for i in self.ids(v):
                    t = self.text('=' + i)
                    m = re.match(r'\*\*(.+?)\*\*\s*(.*)$', t, re.S)
                    if not m:
                        sys.exit(f'lessons: {i} does not start with a bold head')
                    o['rows'].append({'head': self.fix(m.group(1).strip(), self.st['lesson-head']),
                                      'body': self.fix(m.group(2).strip(), self.st['lesson-body']), 'id': i})
            elif k == 'names':
                b = self.block(v['ref'] if isinstance(v, dict) else v)
                o['names'] = [self.fix(self.smarten(n), self.st['names']) for n in b['names']]
                o['cols'] = (v.get('cols') if isinstance(v, dict) else None) or 3
            elif k == 'figure':
                b = self.block(v['ref'] if isinstance(v, dict) else v)
                o['label'] = b.get('label', '')
                o['caption'] = self.smarten(b.get('caption', ''))
                o['lines'] = [self.smarten(x) for x in b.get('lines', [])] or [json.dumps(b, ensure_ascii=False)[:400]]
                o['id'] = b['id']
            else:
                sys.exit(f'unknown flow item {k}')
            out.append(o)
        return out

    def section(self, pg):
        s = pg['section']
        m = self.prof['masters']
        defaults = dict(s.get('styles') or {})
        job = {'k': 'section', 'master': s.get('master', m['default_head'] if s.get('head') else m['default_next']),
               'next': s.get('next', m['default_next']), 'foot': s.get('foot', self.prof['grid']['foot'])}
        if s.get('head'):
            t = self.text(s['head'])
            for w in s.get('head_break', []):            # forced line breaks in the headline, after these words
                t = t.replace(w + ' ', w + '\n', 1)
            job['head'] = {'s': self.st['head'], 't': self.fix(t, self.st['head'])}
            if isinstance(s['head'], str) and s['head'].startswith('='):
                job['head']['id'] = s['head'][1:]
        if s.get('start'):
            job['start'] = s['start']
        if s.get('marker') is not None:
            job['marker'] = self.text(s['marker']).replace('**', '') if s['marker'] else ''
        job['flow'] = self.flow(s.get('flow', []), defaults, s.get('lang'))
        return job

    def build(self):
        pub = self.pub
        if not self.prof.get('template'):
            sys.exit('no template: set `template` in the profile or in publication.yaml')
        prof = copy.deepcopy(self.prof)                 # what the builder needs, without local paths
        tpl = os.path.relpath(prof.pop('template'), self.folder).replace(os.sep, '/')
        prof['fonts'].pop('dir', None)
        job = {'name': pub['name'], 'template': tpl, 'profile': prof,
               'meta': {k: self.text(v) if isinstance(v, str) else v for k, v in (pub.get('meta') or {}).items()},
               'pages': []}
        for pg in pub['pages']:
            if 'fixed' in pg:
                job['pages'].append(self.fixed(pg))
            elif 'section' in pg:
                job['pages'].append(self.section(pg))
            else:
                sys.exit(f'unknown page entry {list(pg)}')
        return job


def report(plan, job):
    lines = ['# Prepare report', '']
    unused = [i for i in plan.order if i not in plan.used and not any(u.startswith(i + '.') for u in plan.used)]
    lines += [f'{len(plan.used)} blocks placed, {len(unused)} not placed:', '']
    lines += [f"- `{i}` {plan.blocks[i]['type']}: {re.sub(r'[*_]', '', plan.blocks[i].get('t', '') or plan.blocks[i].get('caption', ''))[:80]}"
              for i in unused] + ['']
    for a, n in plan.replaced.items():
        lines += [f'Replaced {a!r} by {plan.replace[a]!r} {n} times (publication.yaml: replace).', '']
    lit = sorted(set(LITERAL))
    if lit:
        lines += ['Layout text, not from the sources:', ''] + [f'- {t[:90]!r}' for t in lit] + ['']
    return '\n'.join(lines)


def main(folder):
    plan = Plan(folder)
    job = plan.build()
    os.makedirs(os.path.join(folder, 'build'), exist_ok=True)
    os.makedirs(os.path.join(folder, 'previews'), exist_ok=True)
    s = json.dumps(job, ensure_ascii=True, separators=(',', ':'))
    open(os.path.join(folder, 'build', 'job.txt'), 'w', encoding='ascii').write(s)
    shutil.copy(os.path.join(HERE, 'builder.js'), os.path.join(folder, 'build', 'builder.txt'))
    rep = report(plan, job)
    open(os.path.join(folder, 'build', 'prepare-report.md'), 'w', encoding='utf-8').write(rep)
    print(rep.split('\n\n')[1] if '\n\n' in rep else rep)
    print(f"job: {len(job['pages'])} page entries, {len(s) // 1024} KB")


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
