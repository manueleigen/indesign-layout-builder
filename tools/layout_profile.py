"""Layout profiles: what the tools need to know about an InDesign template.

A profile (YAML) names the template's styles, masters, object styles, swatches and layers and gives the
few geometry values the builder cannot read from the document (text columns, first baseline per master,
spacing rules in lines of the baseline grid). `publication.yaml` points to it with `profile:`; keys it
leaves out come from DEFAULTS below. See profiles/example.yaml for every key with a comment.
"""
import copy
import os

import yaml

DEFAULTS = {
    'template': None,                    # .indt, relative to the profile file (publication.yaml may override)
    'style_group': '',                   # group of paragraph and character styles ('' = top level)
    'fonts': {'dir': 'fonts', 'regular': None, 'bold': None, 'default': None},
    'grid': {'baseline': None, 'columns': None, 'wide': None, 'foot': None},
    'masters': {'start': {}, 'default_start': 8, 'default_head': None, 'default_next': None},
    'spacing': {
        'default_gap': 2,                # lines from the last baseline of one item to the first of the next
        'gap': {'callout-l': 4, 'callout-s': 3, 'eyebrow': 3, 'heading-m': 3, 'heading-s': 3,
                'heading-xs': 3, 'table': 2, 'timeline': 2},
        'ascent': {'heading-m': 2, 'callout-l': 2, 'heading-l': 3},   # lines a style rises above its baseline
        'area_pad': 2,                   # lines between an area's edge and the text inside
        'after_head': 3,                 # first baseline below a head area
        'after_area': 3,                 # first baseline below an area's end
        'keep_lines': 8,                 # an item with keep: true needs this many lines below it
    },
    'styles': {                          # block type or role -> paragraph style
        'p': 'body', 'p-bold': 'heading-xs', 'h1': 'heading-m', 'h2': 'heading-s', 'h3': 'heading-xs',
        'quote': 'callout-l', 'abstract': 'body', 'li': 'list-bullet', 'li-number': 'list-number',
        'li-number-text': 'list-number-text', 'callout': 'callout-s', 'head': 'heading-l', 'label': 'label',
        'note': 'note', 'caption': 'heading-xs', 'names': 'body', 'names-heading': 'heading-s',
        'abbreviation': 'abbreviation', 'abbreviation-letter': 'heading-xs', 'table': 'table',
        'table-head': 'table-head', 'table-body': 'table-body',
        'timeline-heading': 'heading-s-off-grid', 'timeline-time': 'timeline-time',
        'timeline-entry': 'timeline-entry',
        'lesson-number': 'lesson-number', 'lesson-head': 'heading-s-off-grid', 'lesson-body': 'body-off-grid',
    },
    'hyphenating': ['body', 'list-', 'abbreviation', 'note', 'table-body', 'table-head', 'timeline-entry'],
    'languages': {},                     # e.g. de: {suffix: -de, styles: [body, heading-m, …]}
    'char_styles': {'strong': 'strong', 'emphasis': 'emphasis', 'strong-emphasis': 'strong-emphasis',
                    'number': 'strong', 'link': 'link'},
    'callouts': {'prefix': 'callout-', 'large': 'callout-l'},
    'object_styles': {'head': 'head-area', 'label': 'label', 'timeline_mark': 'timeline-mark',
                      'timeline_leader': 'timeline-leader', 'divider': 'divider'},
    'areas': {},                         # area name in the plan -> swatch, e.g. tint: Tint
    'swatches': {'axis': 'Paper', 'none': 'None'},
    'layers': {'text': 'Layer 1', 'background': 'background'},
    'article': 'reading-order',
    'running_title_variable': 'running-title',
    'labels': {'right': None, 'raise': 1.27},
    'head': {'top_line': 4},
    'hyphenation': {'min_word': 8, 'before': 3, 'after': 4},
    'components': {
        'timeline': {'size': 8, 'leading': 0.8, 'heading_size': 15, 'cap_height': None, 'mark_width': 1.2,
                     'axis_height': 2.2, 'gap': 2.8, 'text_offset': 2.0, 'gutter': 3.5, 'head_lines': 1.5,
                     'separation': 1.0, 'entry_gap': 0.4, 'widths': [30, 64, 2], 'flip_widths': [30, 96, 6],
                     'up_penalty': 8},
        'lessons': {'first': 4, 'head': 2, 'body': 1.75, 'number': 3.2, 'next': 1.25,
                    'number_x': None, 'head_x': None, 'body_x': None},
    },
    'export': {'print_preset': '[PDF/X-4:2008]'},
    'auto': {'area': None,               # area for boxes and the abstract in `auto` flows (first of `areas`)
             'wide_styles': ['heading-m']},   # headings in these styles leave the columns (full width)
    'off_grid': None,                    # regex of style names set off the baseline grid (None: read from the style)
}

REQUIRED = [('grid', 'baseline'), ('grid', 'columns'), ('grid', 'wide'), ('grid', 'foot'), ('masters', 'default_next')]


def merge(a, b):
    """b over a, recursively for dicts."""
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load(folder, pub, strict=True):
    """The profile of a publication: DEFAULTS, the profile file, then `profile_overrides` in publication.yaml.
    Paths (template, fonts.dir) come back absolute. strict: stop when a required value is missing."""
    prof = copy.deepcopy(DEFAULTS)
    base = folder
    if pub.get('profile'):
        path = os.path.normpath(os.path.join(folder, pub['profile']))
        base = os.path.dirname(path)
        prof = merge(prof, yaml.safe_load(open(path, encoding='utf-8')))
    prof = merge(prof, pub.get('profile_overrides'))
    if pub.get('template'):
        prof['template'] = os.path.normpath(os.path.join(folder, pub['template']))
    elif prof.get('template'):
        prof['template'] = os.path.normpath(os.path.join(base, prof['template']))
    prof['fonts']['dir'] = os.path.normpath(os.path.join(base, prof['fonts']['dir']))
    g = prof['grid']
    if prof['labels']['right'] is None and g.get('wide'):
        prof['labels']['right'] = g['wide'][1]
    les = prof['components']['lessons']
    if g.get('columns') and g.get('wide'):
        c = g['columns']
        les['number_x'] = les['number_x'] or [g['wide'][0], g['wide'][0] + 21]
        les['head_x'] = les['head_x'] or [les['number_x'][1], c[1][0]]
        les['body_x'] = les['body_x'] or [c[1][0] + 7, c[1][1]]
    if not prof['masters']['default_head']:
        prof['masters']['default_head'] = prof['masters']['default_next']
    if not prof['auto']['area'] and prof['areas']:
        prof['auto']['area'] = next(iter(prof['areas']))
    missing = [f'{a}.{b}' for a, b in REQUIRED if not prof.get(a, {}).get(b)]
    if missing and strict:
        raise SystemExit('profile: missing ' + ', '.join(missing))
    return prof


def font_file(prof, weight='regular'):
    """Absolute path of a font file of the profile, or None."""
    name = prof['fonts'].get(weight)
    if not name:
        return None
    p = os.path.join(prof['fonts']['dir'], name)
    return p if os.path.exists(p) else None
