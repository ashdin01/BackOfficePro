"""Hourly date comparison PDF: hours down, dates across, plus an Average column
repeated on every page. Same look as the PO / Warehouse Order PDFs: landscape
A4, black-and-white, store header and "Page x of y" footer.
"""
from datetime import datetime

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (
    HRFlowable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)
from xml.sax.saxutils import escape

from utils.warehouse_order_pdf import C_BLACK, C_BORDER, C_LGREY, _numbered_canvas_cls, _styles


def build_hourly_compare_pdf(path: str, headers: list, rows: list, ref: str,
                             subtitle: str, format_line: str = "", store_name: str = "",
                             store_details: str = "", dates_per_page: int = 4) -> None:
    """headers/rows as from comparison_grid(): first column is the hour, last is
    the average, and the last two rows are the day total and change."""
    st = _styles()
    doc = SimpleDocTemplate(path, pagesize=landscape(A4),
                            leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=10 * mm, bottomMargin=14 * mm,
                            title=f"Hourly Sales Comparison {ref}")
    width = landscape(A4)[0] - 36 * mm - 12   # less the frame's 6pt side padding
    first = 26 * mm
    other = (width - first) / (dates_per_page + 1)
    widest = max(stringWidth(v, "Helvetica-Bold", 1) for r in [headers] + rows for v in r[1:])
    size = min(8.0, (other - 6) / widest) if widest else 8.0

    story = []
    date_cols = list(range(1, len(headers) - 1))
    for start in range(0, len(date_cols), dates_per_page):
        if start:
            story.append(PageBreak())
        cols = [0] + date_cols[start:start + dates_per_page] + [len(headers) - 1]
        header = Table([[Paragraph(escape(store_name), st["title"]),
                         [Paragraph("HOURLY SALES COMPARISON", st["doc_label"]),
                          Paragraph(ref, st["doc_ref"]),
                          Paragraph(f"{datetime.now():%d/%m/%Y %H:%M}", st["doc_date"])]]],
                       colWidths=[(width + 12) * 0.5] * 2)
        header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        story.append(header)
        if store_details:
            story.append(Paragraph(escape(store_details), st["small"]))
        story.append(HRFlowable(width="100%", thickness=1.5, color=C_BLACK, spaceAfter=5))
        story.append(Paragraph(escape(subtitle), st["body"]))
        if format_line:
            story.append(Paragraph(f"<b>{escape(format_line)}</b>", st["body"]))
        story.append(Spacer(1, 3 * mm))

        data = [[r[c] for c in cols] for r in [headers] + rows]
        # Row padding shrinks if a long trading day would spill off the page
        pad = 5 if len(rows) <= 14 else 2
        table = Table(data, colWidths=[first] + [other] * (len(cols) - 1),
                      repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 0), (-1, -1), size),
            ("TEXTCOLOR", (0, 0), (-1, -1), C_BLACK),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTNAME", (0, 1), (0, -1), "Helvetica-Bold"),
            ("FONTNAME", (0, -2), (-1, -2), "Helvetica-Bold"),
            ("ALIGN", (1, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BACKGROUND", (0, 0), (-1, 0), C_LGREY),
            ("BACKGROUND", (0, -2), (-1, -1), C_LGREY),
            ("LINEABOVE", (0, -2), (-1, -2), 1, C_BLACK),
            ("GRID", (0, 0), (-1, -1), 0.25, C_BORDER),
            ("BOX", (0, 0), (-1, -1), 0.75, C_BLACK),
            ("LINEBEFORE", (-1, 0), (-1, -1), 0.75, C_BLACK),
            ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), pad), ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
        ]))
        story.append(table)

    doc.build(story, canvasmaker=_numbered_canvas_cls(ref))
