"""Make exported PDFs of A4 and larger open in "Fit Page" view, one page at a time.

    python3 tools/fit_page.py <file.pdf> [...]

Sets the opening view in the document catalog and saves the file again with pikepdf; pages, fonts, tags
and colours stay as exported.
Smaller formats are left alone. Needs pikepdf.
"""
import sys

import pikepdf


def fit_page(path):
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        w, h = (float(v) for v in pdf.pages[0].mediabox[2:])
        if min(w, h) < 595 - 1 or max(w, h) < 842 - 1:
            return False
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[0].obj, pikepdf.Name.Fit])
        pdf.Root.PageLayout = pikepdf.Name.SinglePage
        pdf.save(path)
    return True


if __name__ == '__main__':
    for p in sys.argv[1:]:
        print(p, 'Fit Page' if fit_page(p) else 'left alone (smaller than A4)')
