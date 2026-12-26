"""Printable list of changed sell prices, ticked off while rewriting shelf
tickets and updating the till."""
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def build_price_change_pdf(path, changes, created_at, store_name='', title='PRICE CHANGES'):
    heading_style = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=18, leading=22)
    small = ParagraphStyle("small", fontName="Helvetica", fontSize=9, leading=12)
    item = ParagraphStyle("item", fontName="Helvetica", fontSize=12, leading=14)

    rows = [["PLU", "Item", "Was", "NOW", "Ticket", "ATRIA"]]
    for c in changes:
        per = "/kg" if c['basis'] == 'kg' else "ea"
        rows.append([c['plu'], Paragraph(escape(c['description']), item),
                     f"{c['was'] or 0:.2f}", f"{c['now']:.2f} {per}", "", ""])
    table = Table(rows, repeatRows=1,
                  colWidths=[16 * mm, 76 * mm, 20 * mm, 38 * mm, 16 * mm, 16 * mm])
    style = [
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f2f2f2")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#aaaaaa")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (2, 0), (3, -1), "RIGHT"),
        ("FONTSIZE", (0, 1), (2, -1), 12),
        ("FONTNAME", (3, 1), (3, -1), "Helvetica-Bold"),
        ("FONTSIZE", (3, 1), (3, -1), 17),
        ("TOPPADDING", (0, 1), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 9),
    ]
    table.setStyle(TableStyle(style))
    heading = f"{store_name}  |  " if store_name else ""
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=title)
    doc.build([
        Paragraph(escape(title), heading_style),
        Paragraph(escape(f"{heading}{created_at:%a %d %b %Y %H:%M}  |  {len(changes)} item(s)"), small),
        Spacer(1, 5 * mm),
        table,
    ])
