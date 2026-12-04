"""Check the word breaks of a build against the break rules and keep fixes.json up to date.

    python3 tools/check.py <publication folder>            report (build/check-report.md)
    python3 tools/check.py <publication folder> --write    also add a fix for each break

Reads build/check.json, the answer of builder.js step 'check' (every line that ends inside a word,
overset, empty frames). Rules:
- a word breaks only where the dictionary allows it, with at least `hyphenation.before` letters before and
  `hyphenation.after` after the break (profile); words shorter than `hyphenation.min_word` do not break;
- names do not break (publication.yaml `breaks: names`); a compound breaks at its hyphen only;
- the rest of a broken word never stands alone on a paragraph's last line (the word gets No Break).
A fix is a word with ~ at each allowed break (discretionary hyphens) or without ~ (No Break); prepare.py
applies fixes.json to every occurrence on the next build. Needs pyphen.

publication.yaml:
    language: en_US                       pyphen dictionary of the text
    breaks:
      names: [Berlin, Nürnberg]         words that never break
      patterns: {international: inter~national}     break points set by hand
      sources: {de: de_DE}                words of these sources use another dictionary
      italic: de_DE                       words set in italics (__…__) use this dictionary
"""
import json
import os
import re
import sys

import pyphen
import yaml

import layout_profile

LETTERS = r'[A-Za-zÀ-ÿĀ-ž]+'


def main(folder, write=False):
    pub = yaml.safe_load(open(os.path.join(folder, 'publication.yaml'), encoding='utf-8'))
    prof = layout_profile.load(folder, pub, strict=False)
    hy = prof['hyphenation']
    before, after, min_len = hy['before'], hy['after'], hy['min_word']
    br = pub.get('breaks') or {}
    names = {n.lower() for n in br.get('names', []) + pub.get('names', [])}
    hand = {k.lower(): v for k, v in (br.get('patterns') or {}).items()}
    main_dic = pyphen.Pyphen(lang=pub.get('language', 'en_US'), left=before, right=after)
    dics = {}

    def dic(lang):
        if lang not in dics:
            dics[lang] = pyphen.Pyphen(lang=lang, left=before, right=after)
        return dics[lang]

    res = json.load(open(os.path.join(folder, 'build', 'check.json'), encoding='utf-8'))
    data = json.load(open(os.path.join(folder, 'build', 'content.json'), encoding='utf-8'))
    content = json.dumps(data, ensure_ascii=False)
    blocks = data['blocks']
    other = {}                                                   # word -> dictionary of another language
    for key, lang in (br.get('sources') or {}).items():
        for b in blocks.get(key, []):
            for w in re.findall(LETTERS, b.get('t', '')):
                other[w.lower()] = lang
    if br.get('italic'):
        for src in blocks.values():
            for b in src:
                for it in re.findall(r'__(.+?)__', b.get('t', '')):
                    for w in re.findall(LETTERS, it):
                        other.setdefault(w.lower(), br['italic'])
    fx_path = os.path.join(folder, 'fixes.json')
    fixes = json.load(open(fx_path, encoding='utf-8')) if os.path.exists(fx_path) else {}

    def pattern(w):
        w = w.lower()
        if w in hand:
            return hand[w]
        if w in names or len(w) < min_len:
            return w
        return (dic(other[w]) if w in other else main_dic).inserted(w, hyphen='~')

    def allowed(w):
        out, n = set(), 0
        for ch in pattern(w):
            if ch == '~':
                out.add(n)
            else:
                n += 1
        return out

    bad, stubs = {}, {w.lower() for _, w in res.get('lastWord', [])}
    for page, brk in res.get('breaks', []):
        a, b = brk.split('|')
        if a.endswith('-'):
            if re.search(r'(?<![\w-])' + re.escape(a + b) + r'(?![\w-])', content):
                continue                                         # at the compound's own hyphen
            a = a[:-1]
        word = a + b
        if '-' in word:
            bad.setdefault((brk, None), []).append(page)        # a part of a compound broke
            continue
        if word.lower() in stubs or len(a) not in allowed(word):
            bad.setdefault((brk, word.lower()), []).append(page)
    lines = ['# Check report', '']
    for k in ('overset', 'empty'):
        if res.get(k):
            lines += [f'{k}: ' + ', '.join(map(str, res[k])), '']
    lines += [f"{len(res.get('breaks', []))} words broken at a line end, {len(bad)} against the rules:", '']
    for (brk, word), pages in sorted(bad.items()):
        fix = word if word in stubs else (pattern(word) if word else None)
        lines.append(f"- p. {', '.join(pages)}: {brk} -> {fix or 'a compound: its parts do not break'}")
        if word and write:
            fixes[word] = fix
    open(os.path.join(folder, 'build', 'check-report.md'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    if write:
        json.dump(dict(sorted(fixes.items())), open(fx_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('\n'.join(lines[:40]))
    return len(bad)


if __name__ == '__main__':
    main(sys.argv[1], '--write' in sys.argv)
