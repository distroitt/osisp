"""Derive the LR4 cover from the user-provided reference PDF.

Run only when replacing the cover template:
    python -m pip install pymupdf
    python scripts/prepare_cover_template.py path/to/reference.pdf

All original elements outside the lab number/topic are retained as PDF vectors.
"""
from io import BytesIO
from pathlib import Path
import sys
import pymupdf
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = pymupdf.open(sys.argv[1])
    document = pymupdf.open()
    document.insert_pdf(source, from_page=0, to_page=0)
    page = document[0]
    # Actual reference coordinates, measured in PDF points from top left.
    page.add_redact_annot(pymupdf.Rect(83, 302, 554, 322), fill=(1, 1, 1))
    page.add_redact_annot(pymupdf.Rect(83, 324, 554, 364), fill=(1, 1, 1))
    page.apply_redactions()
    pdfmetrics.registerFont(TTFont('CoverTimes', 'C:/Windows/Fonts/times.ttf'))
    overlay_bytes = BytesIO()
    c = canvas.Canvas(overlay_bytes, pagesize=(595.32, 841.92))
    c.setFont('CoverTimes', 14.04)
    c.drawCentredString(319.052, 525.79, 'О ЛАБОРАТОРНОЙ РАБОТЕ № 4')
    c.setFont('CoverTimes', 15.96)
    c.drawCentredString(319.052, 503.11, 'ВЗАИМОДЕЙСТВИЕ ПРОЦЕССОВ (ПОТОКОВ):')
    c.drawCentredString(319.052, 484.63, 'ВЗАИМНОЕ ИСКЛЮЧЕНИЕ И СИНХРОНИЗАЦИЯ')
    c.save()
    overlay = pymupdf.open(stream=overlay_bytes.getvalue(), filetype='pdf')
    page.show_pdf_page(page.rect, overlay, 0)
    document.set_metadata({'title': 'Лабораторная работа 4', 'author': 'Д.С. Адаров'})
    document.save(ROOT / 'docs/cover_template.pdf', garbage=4, deflate=True)


if __name__ == '__main__':
    main()
