"""One-page landscape PDF of a day's sales, styled like the purchase order PDF."""
from datetime import datetime
from xml.sax.saxutils import escape

from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable, KeepInFrame, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from utils.po_pdf import C_BLACK, C_BORDER, C_GREY, C_LGREY


def _style(size=9, bold=False, align=None, colour=C_BLACK, leading=None):
    kwargs = {} if align is None else {"alignment": align}
    return ParagraphStyle(f"s{size}{bold}{align}{colour}", fontSize=size,
                          fontName="Helvetica-Bold" if bold else "Helvetica",
                          textColor=colour, leading=leading or size * 1.25, **kwargs)


def _money(value, cents=True):
    text = f"${abs(value):,.2f}" if cents else f"${abs(value):,.0f}"
    return f"-{text}" if value < -0.004 else text


def _pct(value):
    return "—" if value is None else f"{value:.1f}%"


def _change(now, before):
    if not before or now is None:
        return ""
    return f"{(now - before) / before * 100:+.1f}% vs same day last week"


def _tile(label, value, note, width):
    t = Table([[Paragraph(label, _style(8, colour=C_GREY, align=TA_CENTER))],
               [Paragraph(value, _style(17, bold=True, align=TA_CENTER))],
               [Paragraph(note or "&nbsp;", _style(7, colour=C_GREY, align=TA_CENTER))]],
              colWidths=[width])
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.75, C_BLACK),
        ("BACKGROUND", (0, 0), (-1, -1), C_LGREY),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return t


def _grid(header, rows, widths, total=None):
    def cells(values, bold=False):
        return [Paragraph(str(v), _style(8.5, bold=bold, align=TA_RIGHT if i else None))
                for i, v in enumerate(values)]
    data = [cells(header, bold=True)] + [cells(r) for r in rows]
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), C_LGREY),
        ("GRID", (0, 0), (-1, -1), 0.25, C_BORDER),
        ("BOX", (0, 0), (-1, -1), 0.75, C_BLACK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if total:
        data.append(cells(total, bold=True))
        style += [("LINEABOVE", (0, -1), (-1, -1), 1, C_BLACK),
                  ("BACKGROUND", (0, -1), (-1, -1), C_LGREY)]
    t = Table(data, colWidths=widths)
    t.setStyle(TableStyle(style))
    return t


def _departments(data, width):
    shown = data["departments"]
    if len(shown) > 12:            # keep it to one page: fold the tail together
        head, tail = shown[:11], shown[11:]
        other = {"name": f"Other ({len(tail)})", "margin": None}
        for key in ("inc", "gst", "ex", "costed_ex", "cost"):
            other[key] = sum(r[key] for r in tail)
        if other["costed_ex"] > 0:
            other["margin"] = (other["costed_ex"] - other["cost"]) / other["costed_ex"] * 100
        shown = head + [other]
    rows = [[escape(r["name"]), _money(r["inc"]), _money(r["gst"]), _money(r["ex"]), _pct(r["margin"])]
            for r in shown]
    return _grid(["Department", "Inc. GST", "GST", "Ex. GST", "Margin"], rows,
                 [width * f for f in (0.32, 0.19, 0.16, 0.19, 0.14)],
                 total=["Total", _money(data["inc"]), _money(data["gst"]), _money(data["ex"]),
                        _pct(data["margin"])])


def _clip(text, limit=44):
    text = str(text)
    return escape(text if len(text) <= limit else text[:limit - 1] + "…")


def _sold(row):
    if row["kg"] > 0:
        return f"{row['kg']:,.1f} kg"
    qty = row["qty"]
    return f"{qty:,.0f}" if float(qty).is_integer() else f"{qty:,.1f}"


def render(data: dict, settings: dict, output_path: str) -> str:
    """Write the report for `data` (see daily_report_controller.build) to output_path."""
    page = landscape(A4)
    margin = 14 * mm
    width = page[0] - 2 * margin
    doc = SimpleDocTemplate(output_path, pagesize=page, leftMargin=margin, rightMargin=margin,
                            topMargin=11 * mm, bottomMargin=10 * mm,
                            title=f"Daily sales {data['date']:%d/%m/%Y}")
    story = []

    header = Table([[
        Paragraph(escape(settings.get("store_name") or "My Store"), _style(20, bold=True)),
        [Paragraph("DAILY SALES REPORT", _style(9, bold=True, align=TA_RIGHT)),
         Paragraph(f"{data['date']:%A %d %B %Y}", _style(15, bold=True, align=TA_RIGHT))],
    ]], colWidths=[width * 0.55, width * 0.45])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story.append(header)
    story.append(HRFlowable(width="100%", thickness=1.5, color=C_BLACK, spaceBefore=4, spaceAfter=8))

    gap = 5
    tile_w = (width - 5 * gap) / 6
    customers = data["customers"]
    tiles = [
        ("Sales (inc. GST)", _money(data["inc"]), _change(data["inc"], data["last_week_inc"])),
        ("GST collected", _money(data["gst"]), ""),
        ("Sales (ex. GST)", _money(data["ex"]), f"Month to date {_money(data['month_to_date'], cents=False)} inc."),
        ("Average margin", _pct(data["margin"]),
         f"on {data['costed_pct']:.0f}% of sales that have a cost" if data["margin"] is not None else "no cost prices"),
        ("Customers", "—" if customers is None else f"{customers:,}",
         "hourly data not imported" if customers is None else _change(customers, data["last_week_customers"])),
        ("Average spend", "—" if data["avg_spend"] is None else _money(data["avg_spend"]), "per customer, inc. GST"),
    ]
    row = []
    for i, (label, value, note) in enumerate(tiles):
        if i:
            row.append("")
        row.append(_tile(label, value, note, tile_w))
    tiles_t = Table([row], colWidths=sum(([tile_w, gap] for _ in range(5)), []) + [tile_w])
    tiles_t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [tiles_t, Spacer(1, 10)]

    col_gap = 12
    left_w = (width - col_gap) * 0.49
    right_w = width - col_gap - left_w
    heading = _style(10, bold=True)
    left = [Paragraph("By department", heading), Spacer(1, 3), _departments(data, left_w)]
    right = [Paragraph("Top 10 products", heading), Spacer(1, 3),
             _grid(["Product", "Sold", "Inc. GST", "Margin"],
                   [[_clip(r["name"], 40), _sold(r), _money(r["inc"]), _pct(r["margin"])]
                    for r in data["top_products"]],
                   [right_w * f for f in (0.51, 0.16, 0.19, 0.14)])]
    # Below the top 10, which has a fixed length, so departments can grow on the left.
    if data["no_cost"]:
        right += [Spacer(1, 9), Paragraph("Best sellers with no cost price", heading), Spacer(1, 3),
                  _grid(["Product", "Sold", "Inc. GST"],
                        [[_clip(r["name"]), _sold(r), _money(r["inc"])] for r in data["no_cost"]],
                        [right_w * f for f in (0.62, 0.17, 0.21)])]
    columns = Table([[left, "", right]], colWidths=[left_w, col_gap, right_w])
    columns.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story.append(columns)

    story += [Spacer(1, 8), HRFlowable(width="100%", thickness=0.5, color=C_BORDER, spaceAfter=3),
              Paragraph("Margin uses current cost prices and covers only sales of products that have one.  |  "
                        f"Generated by BackOfficePro  |  {datetime.now():%d/%m/%Y %H:%M}",
                        _style(7, colour=C_GREY, align=TA_CENTER))]

    # Shrink to fit if a long day would spill over: the report is always one page.
    frame_h = page[1] - 21 * mm - 12
    doc.build([KeepInFrame(width, frame_h, story, mode="shrink")])
    return output_path
