# -*- coding: utf-8 -*-
"""
Build the Vistra News Run docx for Dec 7, 2026, replicating the exact
formatting discovered in the historical editions' OOXML.
"""
import docx
from docx import Document
from docx.shared import Pt, Twips
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.enum.text import WD_ALIGN_PARAGRAPH
import copy

ARIAL = "Arial"
HEADER_COLOR = "5D7E95"
LINK_COLOR = "0563C1"

def set_pbdr_shd(paragraph):
    """Add the pBdr(bar)+shd(FFFFFF) that every paragraph in the historical
    editions carries, plus Arial on the paragraph mark run properties."""
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = OxmlElement('w:pBdr')
    bar = OxmlElement('w:bar')
    bar.set(qn('w:val'), 'single')
    bar.set(qn('w:sz'), '4')
    bar.set(qn('w:color'), 'auto')
    pBdr.append(bar)
    pPr.append(pBdr)
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), 'FFFFFF')
    pPr.append(shd)
    # mark run properties (rPr directly in pPr) -> Arial
    rpr = OxmlElement('w:rPr')
    rFonts = OxmlElement('w:rFonts')
    rFonts.set(qn('w:ascii'), ARIAL)
    rFonts.set(qn('w:hAnsi'), ARIAL)
    rFonts.set(qn('w:cs'), ARIAL)
    rpr.append(rFonts)
    pPr.append(rpr)
    return pPr

def set_spacing(paragraph, before=120, after=120):
    pPr = paragraph._p.get_or_add_pPr()
    spacing = OxmlElement('w:spacing')
    spacing.set(qn('w:before'), str(before))
    spacing.set(qn('w:after'), str(after))
    pPr.append(spacing)

def style_run(run, size_pt=None, bold=False, color=None, underline=False):
    run.font.name = ARIAL
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None:
        rFonts = OxmlElement('w:rFonts')
        rPr.append(rFonts)
    rFonts.set(qn('w:ascii'), ARIAL)
    rFonts.set(qn('w:hAnsi'), ARIAL)
    rFonts.set(qn('w:cs'), ARIAL)
    if bold:
        run.font.bold = True
    if size_pt:
        run.font.size = Pt(size_pt)
    if color:
        run.font.color.rgb = docx.shared.RGBColor.from_string(color)
    if underline:
        run.font.underline = True

def add_hyperlink(paragraph, url, text, size_pt=12, color=LINK_COLOR, underline=True):
    part = paragraph.part
    r_id = part.relate_to(url, docx.opc.constants.RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    hyperlink = OxmlElement('w:hyperlink')
    hyperlink.set(qn('r:id'), r_id)
    new_run = OxmlElement('w:r')
    rPr = OxmlElement('w:rPr')
    rFonts = OxmlElement('w:rFonts')
    rFonts.set(qn('w:ascii'), ARIAL)
    rFonts.set(qn('w:hAnsi'), ARIAL)
    rFonts.set(qn('w:cs'), ARIAL)
    rPr.append(rFonts)
    color_el = OxmlElement('w:color')
    color_el.set(qn('w:val'), color)
    rPr.append(color_el)
    sz = OxmlElement('w:sz')
    sz.set(qn('w:val'), str(int(size_pt * 2)))
    rPr.append(sz)
    szCs = OxmlElement('w:szCs')
    szCs.set(qn('w:val'), str(int(size_pt * 2)))
    rPr.append(szCs)
    if underline:
        u = OxmlElement('w:u')
        u.set(qn('w:val'), 'single')
        rPr.append(u)
    new_run.append(rPr)
    t = OxmlElement('w:t')
    t.set(qn('xml:space'), 'preserve')
    t.text = text
    new_run.append(t)
    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)
    return hyperlink

def blank_paragraph(doc):
    p = doc.add_paragraph()
    set_pbdr_shd(p)
    return p

def category_header(doc, text):
    p = doc.add_paragraph()
    set_pbdr_shd(p)
    set_spacing(p, 120, 120)
    r = p.add_run(text)
    style_run(r, size_pt=14, bold=True, color=HEADER_COLOR)
    return p

def headline_item(doc, headline, url):
    p = doc.add_paragraph()
    set_pbdr_shd(p)
    set_spacing(p, 120, 120)
    add_hyperlink(p, url, headline, size_pt=12, color=LINK_COLOR, underline=True)
    return p

def body_item(doc, text):
    p = doc.add_paragraph()
    set_pbdr_shd(p)
    set_spacing(p, 120, 120)
    r = p.add_run(text)
    style_run(r, size_pt=11)
    return p

def note_item(doc, text):
    """Plain explanatory paragraph (no hyperlink) used when a source is
    unavailable, matching historical style."""
    p = doc.add_paragraph()
    set_pbdr_shd(p)
    set_spacing(p, 120, 120)
    r = p.add_run(text)
    style_run(r, size_pt=11)
    return p

def add_news_item(doc, headline, url, body):
    headline_item(doc, headline, url)
    body_item(doc, body)
    blank_paragraph(doc)

def add_commodities_table(doc, rows):
    """rows: list of (name, unit, price, change) tuples, header excluded."""
    table = doc.add_table(rows=1 + len(rows), cols=4)
    table.alignment = 1  # center
    tbl = table._tbl
    tblPr = tbl.tblPr
    # width auto + center
    tblW = OxmlElement('w:tblW')
    tblW.set(qn('w:type'), 'auto')
    tblW.set(qn('w:w'), '0')
    tblPr.append(tblW)
    jc = OxmlElement('w:jc')
    jc.set(qn('w:val'), 'center')
    tblPr.append(jc)
    borders = OxmlElement('w:tblBorders')
    for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        el = OxmlElement(f'w:{edge}')
        el.set(qn('w:val'), 'single')
        el.set(qn('w:sz'), '6')
        el.set(qn('w:space'), '0')
        el.set(qn('w:color'), 'E6E6E6')
        borders.append(el)
    tblPr.append(borders)
    # grid
    tblGrid = tbl.find(qn('w:tblGrid'))
    for gc in tblGrid.findall(qn('w:gridCol')):
        gc.set(qn('w:w'), '2209')

    headers = ["Metales", "Unidad", "Precio", "Cambio Semanal"]
    for j, htext in enumerate(headers):
        cell = table.cell(0, j)
        cell.text = ""
        p = cell.paragraphs[0]
        set_pbdr_shd(p)
        set_spacing(p, None, 0) if False else None
        # after=0 only
        pPr = p._p.get_or_add_pPr()
        spacing = OxmlElement('w:spacing')
        spacing.set(qn('w:after'), '0')
        pPr.append(spacing)
        r = p.add_run(htext)
        style_run(r, size_pt=14, bold=True, color=HEADER_COLOR)
        _set_cell_width(table.cell(0, j), 2209)

    for i, (name, unit, price, change) in enumerate(rows, start=1):
        for j, val in enumerate([name, unit, price, change]):
            cell = table.cell(i, j)
            cell.text = ""
            p = cell.paragraphs[0]
            set_pbdr_shd(p)
            pPr = p._p.get_or_add_pPr()
            spacing = OxmlElement('w:spacing')
            spacing.set(qn('w:after'), '0')
            pPr.append(spacing)
            r = p.add_run(val)
            style_run(r, size_pt=11)
            _set_cell_width(cell, 2209)
    return table

def _set_cell_width(cell, w):
    tcPr = cell._tc.get_or_add_tcPr()
    tcW = OxmlElement('w:tcW')
    tcW.set(qn('w:w'), str(w))
    tcW.set(qn('w:type'), 'dxa')
    tcPr.append(tcW)


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
"""Usage: python3 make_docx.py edition.json "out.docx" [config.json]
Builds the Word News Run from one edition JSON (same format as the historical editions)."""
import sys, json
from docx.shared import Twips
MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December']
ed = json.load(open(sys.argv[1], encoding='utf-8'))
cfg = json.load(open(sys.argv[3], encoding='utf-8')) if len(sys.argv) > 3 else None
y, m, d = map(int, ed['date'].split('-'))
doc = Document()
s = doc.sections[0]
s.page_width = Twips(12240); s.page_height = Twips(15840)
s.top_margin = s.bottom_margin = Twips(1417); s.left_margin = s.right_margin = Twips(1701)
s.header_distance = s.footer_distance = Twips(720)
if doc.paragraphs:
    p0 = doc.paragraphs[0]._p; p0.getparent().remove(p0)
t = doc.add_paragraph(); set_pbdr_shd(t); t.alignment = WD_ALIGN_PARAGRAPH.CENTER
title = f"News Run  {MONTHS[m-1]} {d}, {y}" + ("  ·  Edición especial semanal" if ed.get('kind') == 'weekly' else "")
style_run(t.add_run(title), size_pt=12, bold=True)
if ed.get('commodities'):
    tbl = add_commodities_table(doc, [(c['name'], c['unit'], c['price'], c['weekly']) for c in ed['commodities']])
    tbl.cell(0, 0).paragraphs[0].runs[-1].text = 'Commodity'
blank_paragraph(doc)
sp = doc.add_paragraph(); set_pbdr_shd(sp); style_run(sp.add_run("Source: https://tradingeconomics.com/commodities"), size_pt=8)
blank_paragraph(doc)
SEGCAT = [('foods','Foods, Vegetable Oils & Congelados'),('agro','Agro'),('tech','Tech & Robotics'),('metales','Metales'),
          ('auto','Automobile & Motors'),('corporate','Corporate'),('macro','Macro'),('commodities','Commodities')]
COUNTRIES = [('170','Colombia'),('840','Estados Unidos'),('484','Mexico'),('076','Brasil'),('724','España'),('604','Perú'),
             ('152','Chile'),('218','Ecuador'),('591','Panamá'),('032','Argentina'),('862','Venezuela')]
if cfg:  # extra segments / countries added in the page configuration
    known = {k for k,_ in SEGCAT} | {'politica'}
    SEGCAT += [(x['key'], x['name']) for x in sorted(cfg['segments'], key=lambda x: x.get('order', 99)) if x.get('active', True) and x['key'] not in known]
    kc = {k for k,_ in COUNTRIES}
    COUNTRIES += [(x['code'], x['name']) for x in sorted(cfg['countries'], key=lambda x: x.get('order', 99)) if x.get('active', True) and x['code'] not in kc]
items = sorted(ed['items'], key=lambda i: (0 if i.get('scope') == 'semana' else 1, i['date']), reverse=False)
items = sorted(items, key=lambda i: i['date'], reverse=True)
items = sorted(items, key=lambda i: 0 if i.get('scope') == 'semana' else 1)
notes = ed.get('notes', {})   # {"Venezuela": "Fuente sin contenido..."}
done = set()
def section(name, its):
    if not its and name not in notes: return
    category_header(doc, name + ':')
    if name in notes: note_item(doc, notes[name]); blank_paragraph(doc)
    for i in its:
        add_news_item(doc, i['headline'], i['url'], (i['summary'] + ' ' + i['context']).strip()); done.add(id(i))
for seg, name in SEGCAT:
    section(name, [i for i in items if i['seg'] == seg])
for code, name in COUNTRIES:
    section(name, [i for i in items if i['seg'] == 'politica' and i['country'] == code])
rest = [i for i in items if id(i) not in done]
if rest:
    for cname in sorted({i['cname'] for i in rest}):
        section(cname, [i for i in rest if i['cname'] == cname])
doc.save(sys.argv[2]); print('docx items', len(done))
