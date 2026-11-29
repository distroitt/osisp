"""PDF layout matching the supplied LR3 report by D. S. Adarov.

The title template retains the reference cover and updates only the lab number
and topic. Body sizes, margins, indentation, tables and page numbers follow
the measured reference PDF. Requires reportlab and pypdf.
"""
import hashlib
from html import escape
from pathlib import Path
import re
import tempfile
import textwrap

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepTogether,
                               PageBreak, PageTemplate, Paragraph, Preformatted,
                               Spacer, Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'report'
PAGE = (595.32, 841.92)
LEFT, RIGHT, TOP, BOTTOM = 85.104, 42.32, 56.69, 56.69
WIDTH = PAGE[0] - LEFT - RIGHT
INDENT, SIZE, LEADING = 35.4, 14.04, 16.1

TOC_LABELS = {
    '1': '1 ВВЕДЕНИЕ', '2': '2 ЦЕЛЬ РАБОТЫ',
    '3': '3 ПОСТАНОВКА ЗАДАЧИ', '4': '4 ТЕОРЕТИЧЕСКИЕ СВЕДЕНИЯ',
    '5': '5 АРХИТЕКТУРА ПРОГРАММЫ', '6': '6 ПОТОКИ И ОБЩИЕ РЕСУРСЫ',
    '7': '7 МЕХАНИЗМЫ СИНХРОНИЗАЦИИ', '8': '8 АЛГОРИТМ РАБОТЫ',
    '9': '9 ФУНКЦИИ WINDOWS API', '10': '10 ИНВАРИАНТЫ И ОШИБКИ',
    '11': '11 МЕТОДИКА ЭКСПЕРИМЕНТОВ', '12': '12 РЕЗУЛЬТАТЫ ЭКСПЕРИМЕНТОВ',
    '13': '13 ГРАФИКИ И АНАЛИЗ', '14': '14 ПРОВЕРКА И ВОСПРОИЗВЕДЕНИЕ',
    '15': '15 ЗАКЛЮЧЕНИЕ', '16': '16 ИСТОЧНИКИ',
    'А': 'ПРИЛОЖЕНИЕ А ИСПОЛЬЗОВАНИЕ ИИ',
    'Б': 'ПРИЛОЖЕНИЕ Б РЕПОЗИТОРИЙ GIT',
    'В': 'ПРИЛОЖЕНИЕ В ГРАФИКИ И ДИАГРАММЫ',
    'Г': 'ПРИЛОЖЕНИЕ Г ИСХОДНЫЙ КОД',
    'Д': 'ПРИЛОЖЕНИЕ Д СКРИПТ ЭКСПЕРИМЕНТОВ',
}


class ReferenceReport(BaseDocTemplate):
    def afterFlowable(self, item):
        if isinstance(item, Paragraph) and item.style.name == 'ReferenceSection':
            title = item.getPlainText()
            key = 'section-' + hashlib.sha1(title.encode('utf-8')).hexdigest()[:12]
            self.canv.bookmarkPage(key)
            token = title.split()[1] if title.startswith('ПРИЛОЖЕНИЕ') else title.split()[0]
            self.notify('TOCEntry', (0, TOC_LABELS.get(token, title), self.page, key))


def make_pdf(text):
    fontdir = Path('C:/Windows/Fonts')
    for name, file in [('RefBody', 'times.ttf'), ('RefBold', 'timesbd.ttf'),
                       ('RefCode', 'cour.ttf')]:
        pdfmetrics.registerFont(TTFont(name, str(fontdir / file)))
    pdfmetrics.registerFontFamily('RefBody', normal='RefBody', bold='RefBold',
                                italic='RefBody', boldItalic='RefBold')
    body = ParagraphStyle('ReferenceBody', fontName='RefBody', fontSize=SIZE,
        leading=LEADING, alignment=TA_JUSTIFY, firstLineIndent=INDENT,
        spaceAfter=0, spaceBefore=0, allowWidows=0, allowOrphans=0)
    styles = {
        'body': body,
        'h1': ParagraphStyle('ReferenceSection', parent=body, fontName='RefBold',
                            alignment=TA_LEFT, spaceBefore=LEADING,
                            spaceAfter=LEADING, keepWithNext=True),
        'h2': ParagraphStyle('ReferenceSubsection', parent=body, fontName='RefBold',
                            spaceBefore=LEADING, spaceAfter=LEADING, keepWithNext=True),
        'toc_heading': ParagraphStyle('ContentsHeading', parent=body, fontName='RefBold',
                                     spaceBefore=0, spaceAfter=LEADING),
        'caption': ParagraphStyle('FigureCaption', parent=body, alignment=TA_LEFT),
        'tablecaption': ParagraphStyle('TableCaption', parent=body, firstLineIndent=0,
                                      alignment=TA_LEFT, spaceBefore=LEADING, keepWithNext=True),
        'reference': ParagraphStyle('ReferenceList', parent=body, alignment=TA_LEFT),
        'cell': ParagraphStyle('ReferenceCell', parent=body, firstLineIndent=0,
                              alignment=TA_LEFT),
        'headcell': ParagraphStyle('ReferenceHeadCell', parent=body, firstLineIndent=0,
                                  alignment=TA_CENTER),
        'code': ParagraphStyle('ReferenceCode', fontName='RefCode', fontSize=9.96,
                              leading=11.5, spaceBefore=0, spaceAfter=0),
    }
    def p(value, style='body'):
        return Paragraph(escape(value).replace('\n', ' '), styles[style])

    # Page 1 is replaced below by the cover derived from the supplied reference.
    toc = TableOfContents()
    toc.dotsMinLevel = 0
    toc.levelStyles = [ParagraphStyle('ReferenceContents', fontName='RefBody',
        fontSize=SIZE, leading=LEADING, leftIndent=INDENT, rightIndent=0,
        firstLineIndent=0, spaceBefore=0, spaceAfter=0)]
    toc.tableStyle = TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('LEFTPADDING', (0,0), (-1,-1), 0),
        ('RIGHTPADDING', (0,0), (-1,-1), 0),
        ('TOPPADDING', (0,0), (-1,-1), 0),
        ('BOTTOMPADDING', (0,0), (-1,-1), 9.9)])
    story = [PageBreak(), p('СОДЕРЖАНИЕ', 'toc_heading'), toc, PageBreak()]

    def table(rows, widths):
        cells = [[p(c, 'headcell' if r == 0 else 'cell') for c in row]
                 for r, row in enumerate(rows)]
        result = Table(cells, colWidths=widths, repeatRows=1, hAlign='LEFT')
        result.setStyle(TableStyle([
            ('GRID', (0,0), (-1,-1), .5, colors.black),
            ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
            ('LEFTPADDING', (0,0), (-1,-1), 4),
            ('RIGHTPADDING', (0,0), (-1,-1), 4),
            ('TOPPADDING', (0,0), (-1,-1), 4),
            ('BOTTOMPADDING', (0,0), (-1,-1), 4)]))
        return result

    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.startswith('```'):
            block = []
            i += 1
            max_chars = int(WIDTH / pdfmetrics.stringWidth('M', 'RefCode', 9.96))
            while i < len(lines) and not lines[i].startswith('```'):
                block.extend(textwrap.wrap(lines[i].expandtabs(4), width=max_chars,
                    replace_whitespace=False, drop_whitespace=False,
                    subsequent_indent='    ') or [''])
                i += 1
            story.append(Preformatted('\n'.join(block), styles['code']))
            i += 1
            continue
        if line.startswith('# '):
            if line.startswith(('# Приложение', '# 16 ')):
                story.append(PageBreak())
            story.append(p(line[2:].upper(), 'h1'))
            i += 1
            continue
        if line.startswith('## '):
            story.append(p(line[3:].upper(), 'h2'))
            i += 1
            continue
        if line.startswith('!['):
            match = re.match(r'!\[(.*?)\]\((.*?)\)', line)
            img = Image(str((OUT / match.group(2)).resolve()))
            ratio = WIDTH / img.imageWidth
            img.drawWidth, img.drawHeight = WIDTH, img.imageHeight * ratio
            img.hAlign = 'CENTER'
            caption = match.group(1)
            caption = caption.replace(' — ', ' - ')
            story.append(KeepTogether([Spacer(1, LEADING), img, p(caption, 'caption')]))
            i += 1
            continue
        if line.startswith('|'):
            rows = []
            while i < len(lines) and lines[i].startswith('|'):
                cells = [c.strip() for c in lines[i].strip().strip('|').split('|')]
                if not all(set(c) <= set('-: ') for c in cells):
                    rows.append(cells)
                i += 1
            if len(rows[0]) == 7:
                # Preserve 14-point table type by dividing the wide profile table
                # into two groups of the same configurations, without dropping data.
                group1 = [[r[j] for j in [0, 1, 2, 6]] for r in rows]
                group2 = [[r[j] for j in [0, 3, 4, 5]] for r in rows]
                story += [table(group1, [WIDTH/4]*4),
                          p('Таблица 2 (продолжение) - Время ожидания и пропускная способность', 'tablecaption'),
                          table(group2, [WIDTH/4]*4), Spacer(1, LEADING)]
            elif len(rows[0]) == 5:
                rows[0][0] = 'Циклы; N; E, мс'
                for row in rows[1:]:
                    row[0] = row[0].replace(' циклов', '').replace('N=', '').replace('E=', '')
                story += [table(rows, [WIDTH*.28] + [WIDTH*.18]*4), Spacer(1, LEADING)]
            else:
                story += [table(rows, [WIDTH*.46, WIDTH*.54]), Spacer(1, LEADING)]
            continue
        paragraph = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not lines[i].startswith(('#', '|', '```', '![')):
            if re.match(r'^(?:\d+\.|I\d\.)\s', lines[i]):
                break
            paragraph.append(lines[i])
            i += 1
        value = '\n'.join(paragraph)
        style = 'tablecaption' if value.startswith('Таблица ') else (
            'reference' if 'https://' in value else 'body')
        story.append(p(value, style))

    def footer(canvas, doc):
        canvas.setFont('RefBody', SIZE)
        canvas.drawRightString(553.0, 31.2, str(doc.page))

    target = OUT / 'ЛР4_Вариант1_004.pdf'
    with tempfile.TemporaryDirectory(prefix='lr4-layout-') as directory:
        intermediate = Path(directory) / 'body.pdf'
        doc = ReferenceReport(str(intermediate), pagesize=PAGE,
            leftMargin=LEFT, rightMargin=RIGHT, topMargin=TOP, bottomMargin=BOTTOM,
            title='Взаимодействие процессов и потоков Лабораторная работа 4',
            author='Д.С. Адаров')
        frame = Frame(LEFT, BOTTOM, WIDTH, doc.height, leftPadding=0,
                      rightPadding=0, topPadding=0, bottomPadding=0)
        doc.addPageTemplates(PageTemplate(id='reference', frames=[frame], onPage=footer))
        doc.multiBuild(story)
        writer = PdfWriter()
        writer.clone_document_from_reader(PdfReader(intermediate))
        writer.remove_page(0)
        writer.insert_page(PdfReader(ROOT / 'docs/cover_template.pdf').pages[0], 0)
        writer.add_metadata({'/Title': 'Лабораторная работа 4 Вариант 1 STUDENT_ID 004',
                             '/Author': 'Д.С. Адаров'})
        writer.write(target)


if __name__ == '__main__':
    make_pdf((OUT / 'Отчёт.md').read_text(encoding='utf-8'))
