"""Printable use-by list, carried round the shelves and written on."""
from datetime import date
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

# Words as well as colour, so it still reads from a black-and-white printer.
STATUS = {"overdue": ("PAST DATE", "#f4c7c3"),
          "today": ("TODAY", "#cfe0f5"),
          "soon": ("Soon", "#fdeeba")}


def build_use_by_pdf(path, batches, created_at, store_name=''):
    title = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=18, leading=22)
    small = ParagraphStyle("small", fontName="Helvetica", fontSize=9, leading=12)
    item = ParagraphStyle("item", fontName="Helvetica", fontSize=11, leading=13)

    rows = [["Status", "Use by", "Product", "PLU / barcode", "Received", "Qty", "Left",
             "Marked\ndown", "Written\noff", "Sold"]]
    for b in batches:
        received = date.fromisoformat(str(b["received_date"])[:10])
        rows.append([STATUS[b["severity"]][0], f"{b['due_date']:%a %d %b}",
                     Paragraph(escape(b["title"]), item), str(b["plu"] or b["barcode"]),
                     f"{received:%d %b}", f"{b['qty_received']:g}", "", "[  ]", "[  ]", "[  ]"])
    table = Table(rows, repeatRows=1,
                  colWidths=[w * mm for w in (25, 24, 79, 32, 18, 14, 22, 20, 20, 16)])
    style = [
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f2f2f2")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#aaaaaa")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (5, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 1), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 8),
    ]
    for row, b in enumerate(batches, start=1):
        style.append(("BACKGROUND", (0, row), (1, row), colors.HexColor(STATUS[b["severity"]][1])))
    table.setStyle(TableStyle(style))
    heading = f"{store_name}  |  " if store_name else ""
    doc = SimpleDocTemplate(path, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title="Use-by List")
    doc.build([
        Paragraph("USE-BY LIST", title),
        Paragraph(escape(f"{heading}{created_at:%a %d %b %Y %H:%M}  |  {len(batches)} item(s)"), small),
        Spacer(1, 5 * mm),
        table,
    ])
