"""Horizontal timeline: the geometry of timed entries across the page, computed with the font itself.

Entries are paragraphs "**14:26 | Owner**\ntext" (time, a vertical bar, who; then the text). The result is
frames, marks and leaders in mm, relative to the timeline's own line l0 = 0 (the builder adds the line where
the timeline starts). Rules: a line across the whole page, the marks at their real times (to scale within the
type area); each text block right of a leader that runs from its mark to the middle of the capitals of the
block's line farthest from the line; entries at the same time share one mark and one block; a block left of
its leader (flip) gets an elbow; the layout tries every side for every mark and the block widths and keeps the
one that reaches least far down.

All sizes come from the layout profile (grid, components.timeline, fonts, styles). The text is measured
with the advance widths of the profile's regular and bold font files (fontTools, no kerning: a little wider
than set).
"""
import math
import os
import re

from fontTools.ttLib import TTFont

_fonts = {}


class Metrics:
    """The profile's values for one timeline, in mm unless noted."""

    def __init__(self, prof):
        T, g = prof['components']['timeline'], prof['grid']
        self.B = g['baseline']                      # one line of the baseline grid
        self.X0, self.RIGHT = g['wide']             # the type area
        self.SIZE = T['size']                       # pt, time and entry styles
        self.L = T['leading'] * self.B              # one line of a block
        self.HEAD_SIZE = T['heading_size']          # pt, the timeline's heading
        self.GUT = T['gutter']                      # at least between a block and a later mark it must clear
        self.AXIS = T['axis_height']                # height of the line
        self.GAP = T['gap']                         # line to the nearest cap height (below) or baseline (above)
        self.TX = T['text_offset']                  # left edge of a mark to its text
        self.HEAD = T['head_lines']                 # lines between the heading's baseline and the highest cap height
        self.SEP = T['separation']                  # L from the baseline of one block to the cap height of the next
        self.EGAP = T['entry_gap']                  # B of extra space between the entries of one mark
        self.W = range(*T['widths'])                # block widths tried
        self.WF = range(*T['flip_widths'])          # widths tried for blocks left of their leader
        self.UP_PEN = T['up_penalty']               # added for a mark with several entries above the line
        self.MARK_W = T['mark_width']
        self.LX = self.MARK_W / 2                   # the leader runs at the middle of the mark
        self.regular = os.path.join(prof['fonts']['dir'], prof['fonts']['regular'] or '')
        self.bold = os.path.join(prof['fonts']['dir'], prof['fonts']['bold'] or prof['fonts']['regular'] or '')
        for f in (self.regular, self.bold):
            if not os.path.isfile(f):
                raise SystemExit(f'timeline: font file not found: {f} (profile fonts.dir, fonts.regular, fonts.bold)')
        self.CAP = T.get('cap_height') or cap_height(self.regular)   # cap height in em
        st = prof['styles']
        self.TIME, self.ENTRY = st['timeline-time'], st['timeline-entry']


def cap_height(path):
    """Cap height of a font in em (OS/2 sCapHeight, else the height of H)."""
    f = TTFont(path)
    upm = f['head'].unitsPerEm
    os2 = f['OS/2'] if 'OS/2' in f else None
    if os2 is not None and getattr(os2, 'sCapHeight', 0):
        return os2.sCapHeight / upm
    name = f.getBestCmap().get(ord('H'))
    if name and 'glyf' in f:
        g = f['glyf'][name]
        return g.yMax / upm
    return 0.7


def width(t, path, size):
    """Width of a text in mm, from the advance widths of the font file."""
    if path not in _fonts:
        f = TTFont(path)
        _fonts[path] = (f.getBestCmap(), f['hmtx'], f['head'].unitsPerEm)
    cmap, hmtx, upm = _fonts[path]
    t = re.sub(r'__|\*\*', '', t)
    adv = sum(hmtx[cmap.get(ord(c), cmap.get(32))][0] for c in t)
    return adv / upm * size * 25.4 / 72


def _minutes(when):
    h, m = when.split(':')
    return int(h) * 60 + int(m)


def parse(entries):
    """Entries '**14:26 | Owner**\\ntext' -> groups of {when, owner, txt} at the same time (a span: its start)."""
    groups = []
    for t in entries:
        head, txt = t.split('\n', 1)
        when, owner = [s.strip() for s in head.strip().strip('*').split('|')]
        when = when.split('→')[0].strip()
        e = dict(when=when, owner=owner, txt=txt.strip(), t=_minutes(when))
        if groups and groups[-1][0]['t'] == e['t']:
            groups[-1].append(e)
        else:
            groups.append([e])
    return groups


def compute(entries, heading, prof, flip=(), above=None):
    """Returns dict(heading=…, axis=[top, bottom], marks=[x], leaders=[[x1, y1, x2, y2]], blocks=[{x, w,
    baseline, paras}], note_line=n): y in mm from the timeline's line 0, the note's baseline on grid line n."""
    M = Metrics(prof)
    B, X0, RIGHT, SIZE, L, GUT, AXIS, GAP, TX = M.B, M.X0, M.RIGHT, M.SIZE, M.L, M.GUT, M.AXIS, M.GAP, M.TX
    HEAD, SEP, EGAP, W, WF, UP_PEN, LX, CAP = M.HEAD, M.SEP, M.EGAP, M.W, M.WF, M.UP_PEN, M.LX, M.CAP
    wd = lambda t, b=False: width(t, M.bold if b else M.regular, SIZE)
    cap = CAP * SIZE * 25.4 / 72
    sep = SEP * L
    groups = parse(entries)
    G = len(groups)
    tA, tZ = groups[0][0]['t'], groups[-1][0]['t']
    cache = {}

    def wrap(txt, w):
        lines = ['']
        for word in txt.split():
            parts = re.findall(r'[^-]+-(?=\w)|.+?$', word) if '_' not in word else [word]
            for n, part in enumerate(parts):
                trial = lines[-1] + ('' if n or not lines[-1] else ' ') + part
                if wd(trial) <= w or not lines[-1]:
                    lines[-1] = trial
                else:
                    lines.append(part)
        return lines

    def mixed(owner, txt, w):
        words = [(o, True) for o in f'{owner}:'.split()] + [(t, False) for t in txt.split()]
        lines = [[]]
        lw = lambda ln: (wd(' '.join(t for t, b in ln if b), True) + wd(' '.join(t for t, b in ln if not b))
                         + (wd(' ') if any(b for _, b in ln) and not all(b for _, b in ln) else 0))
        for x in words:
            if not lines[-1] or lw(lines[-1] + [x]) <= w:
                lines[-1].append(x)
            else:
                lines.append([x])
        out = []
        for ln in lines:
            bold = ' '.join(t for t, b in ln if b)
            reg = ' '.join(t for t, b in ln if not b)
            out.append((f'**{bold}**' if bold else '') + (' ' if bold and reg else '') + reg)
        return out, len(lines), max(lw(ln) for ln in lines), int(len(lines) > 1 and len(lines[-1]) == 1)

    def block(k, w):
        """(paras, height cap-to-last-baseline, widest line, head split, widows, first line width)"""
        w = round(w, 1)
        if (k, w) in cache:
            return cache[k, w]
        g = groups[k]
        when = g[0]['when']
        if len(g) == 1:
            owner, txt = g[0]['owner'], g[0]['txt']
            head_w = wd(f'{when} – {owner}', True)
            one = head_w <= w
            dec = wrap(txt, w)
            dec_w = max(wd(l) for l in dec)
            widest = max(head_w if one else max(wd(when, True), wd(owner, True)), dec_w)
            heads = [f'{when} – {owner}'] if one else [when, owner]
            paras = [{'s': M.TIME, 't': '\n'.join(heads)}, {'s': M.ENTRY, 't': '\n'.join(dec)}]
            n = len(heads) + len(dec)
            widow = int(len(dec) > 1 and len(dec[-1].split()) == 1)
            r = (paras, cap + (n - 1) * L, widest, not one, widow, head_w if one else wd(when, True))
        else:
            paras, n, widest, widows = [{'s': M.TIME, 't': when}], 1, wd(when, True), 0
            for j, e in enumerate(g):
                lines, m, w_, wid = mixed(e['owner'], e['txt'], w)
                p = {'s': M.ENTRY, 't': '\n'.join(lines)}
                if j:
                    p['sb'] = EGAP
                paras.append(p)
                n, widest, widows = n + m, max(widest, w_), widows + wid
            r = (paras, cap + (n - 1) * L + EGAP * B * (len(g) - 1), widest, False, widows, wd(when, True))
        cache[k, w] = r
        return r

    y = lambda line: line * B
    l0 = 0
    head_r = X0 + width(heading, M.bold, M.HEAD_SIZE) + GUT
    lim_head = y(l0 + 1 + HEAD)
    lim_free = y(l0 + 1) - CAP * M.HEAD_SIZE * 25.4 / 72
    fl = [g[0]['when'] in flip for g in groups]

    def rng(k, X, bk):
        if fl[k]:
            return X[k] + LX - (TX - LX) - bk[2], X[k] + LX - (TX - LX)
        return X[k] + TX, X[k] + TX + bk[2]

    def line_at(X, up, off, hs, bl):
        need = max([lim_head] + [(lim_head if rng(k, X, bl[k])[0] < head_r else lim_free) + off[k] + hs[k] + GAP
                                 for k in range(G) if up[k]])
        return math.ceil((need + AXIS + GAP + cap - 1e-6) / B)

    def place(X, up, bl):
        R = [rng(k, X, bl[k]) for k in range(G)]
        far = [set() for _ in range(G)]
        for k in range(G):
            for j in range(G):
                if j != k and up[j] == up[k] and R[k][0] - GUT < X[j] + LX < R[k][1] + GUT:
                    far[k].add(j)
        for k in range(G):
            if any(k in far[j] for j in far[k]):
                return None
        off, done, todo = [0.0] * G, [], set(range(G))
        while todo:
            ready = [k for k in todo if far[k] <= set(done)]
            if not ready:
                return None
            k = max(ready)
            for j in done:
                if up[j] == up[k] and (j in far[k] or (R[k][0] < R[j][1] + GUT and R[j][0] < R[k][1] + GUT)):
                    off[k] = max(off[k], off[j] + bl[j][1] + sep)
            done.append(k)
            todo.discard(k)
        return off

    best = None
    for wl in W:
        if block(G - 1, wl)[3]:
            continue
        D = RIGHT - X0 - TX - (0 if fl[-1] else block(G - 1, wl)[2])
        X = [X0 + (g[0]['t'] - tA) / max(1, tZ - tA) * D for g in groups]
        room = [RIGHT - X[k] - TX for k in range(G)]
        room_l = [X[k] + LX - (TX - LX) - X0 for k in range(G)]
        for wf in (WF if any(fl) else (0,)):
            for w in W:
                for mask in range(1 << G):
                    up = [(mask >> k) & 1 for k in range(G)]
                    if above is not None and up != [int(g[0]['when'] in above) for g in groups]:
                        continue
                    ws = [0] * G
                    for k in range(G):
                        if not fl[k]:
                            continue
                        prv = [j for j in range(k) if up[j] == up[k]]
                        avail = X[k] + LX - (TX - LX) - (X[prv[-1]] + LX + GUT) if prv else 1e9
                        ws[k] = min(wf, room_l[k], avail if avail >= W[0] else 1e9)
                    lo = [rng(k, X, block(k, ws[k]))[0] if fl[k] else None for k in range(G)]
                    for k in range(G):
                        if fl[k]:
                            continue
                        nxt = [j for j in range(k + 1, G) if up[j] == up[k]]
                        edge = (lo[nxt[0]] if fl[nxt[0]] else X[nxt[0]]) if nxt else 1e9
                        avail = edge - X[k] - TX - GUT
                        ws[k] = wl if k == G - 1 else min(w, room[k], avail if avail >= W[0] else 1e9)
                    bl = [block(k, ws[k]) for k in range(G)]
                    off = place(X, up, bl)
                    if off is None:
                        continue
                    ext = [0.0, 0.0]
                    for k in range(G):
                        ext[up[k]] = max(ext[up[k]], off[k] + bl[k][1])
                    lt = line_at(X, up, off, [b[1] for b in bl], bl)
                    nl = math.ceil(max(y(lt), y(lt) - cap + ext[0]) / B + 1.5 - 1e-6)
                    cost = (nl * B + UP_PEN * sum(up[k] for k in range(G) if len(groups[k]) > 1)
                            + 3 * sum(b[3] for b in bl) + 2 * sum(b[4] for b in bl)
                            + 0.05 * sum(b[1] for b in bl) + 0.2 * sum(bl[k][1] for k in range(G) if fl[k]))
                    if best is None or cost < best[0] - 1e-9:
                        best = (cost, ws, up, off, X, bl)
    cost, ws, up, off, X, bl = best
    lt = line_at(X, up, off, [b[1] for b in bl], bl)
    ax_bot = y(lt) - cap - GAP
    ax_top = ax_bot - AXIS
    out = {'heading': heading, 'axis': [ax_top, ax_bot], 'marks': [], 'leaders': [], 'blocks': []}
    low = y(lt)
    for k, (paras, hk, widest, _split, _wid, first_w) in enumerate(bl):
        top = ax_top - GAP - off[k] - hk if up[k] else ax_bot + GAP + off[k]       # cap height of the first line
        base = top + cap                                                             # its baseline
        if fl[k]:
            r = X[k] + LX - (TX - LX)
            w = widest * 1.01
            ym = top + cap / 2
            x1 = r - w + first_w * 1.01 + (TX - LX)
            out['leaders'].append([X[k] + LX, ym, X[k] + LX, ax_top] if up[k] else [X[k] + LX, ax_bot, X[k] + LX, ym])
            out['leaders'].append([x1, ym, X[k] + LX, ym])
            if not up[k]:
                low = max(low, top + hk)
            out['blocks'].append({'x': r - w, 'w': w + 2, 'baseline': base, 'paras': paras, 'up': up[k], 'flip': True})
        else:
            if up[k]:
                out['leaders'].append([X[k] + LX, top + cap / 2, X[k] + LX, ax_top])
            else:
                low = max(low, top + hk)
                out['leaders'].append([X[k] + LX, ax_bot, X[k] + LX, top + hk - cap / 2])
            out['blocks'].append({'x': X[k] + TX, 'w': ws[k] + 2, 'baseline': base, 'paras': paras, 'up': up[k]})
        out['marks'].append(X[k])
    out['note_line'] = math.ceil(low / B + 1.5 - 1e-6)
    return out
