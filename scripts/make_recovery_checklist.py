"""Write the one-page "if the shop computer dies" checklist as a PDF.

    python scripts/make_recovery_checklist.py [output.pdf]

Update the steps here when the recovery process changes, then print a new copy.
"""
import os
import sys

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

DEFAULT_OUT = os.path.join(os.path.expanduser("~"), "Documents", "BackOfficePro_Recovery_Checklist.pdf")

body = ParagraphStyle("b", fontName="Helvetica", fontSize=9.6, leading=12.4)
small = ParagraphStyle("s", parent=body, fontSize=8.6, leading=11, textColor=colors.HexColor("#444444"))
h1 = ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=17, leading=20, spaceAfter=1)
h2 = ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=11, leading=14, spaceBefore=7,
                    spaceAfter=2, textColor=colors.HexColor("#8a1c1c"))


def steps(rows):
    t = Table([[Paragraph("[&nbsp;&nbsp;&nbsp;]", body), Paragraph(a, body)] for a in rows],
              colWidths=[11 * mm, 168 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
                           ("TOPPADDING", (0, 0), (-1, -1), 0.5), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return t


CONTENT = [
    ("title", "If the shop computer dies: getting BackOfficePro back"),
    ("note", "You lose only what was entered since the last backup (check the dates on the files). "
             "Allow about an hour. Practise this once on a spare PC so it is not new on a bad day."),
    ("h2", "KEEP SAFE, BEFORE ANYTHING GOES WRONG (these are NOT in your backups)"),
    ("steps", [
        "<b>ATRIA username and password</b> (entered at Settings, then ATRIA Login).",
        "<b>Microsoft email client secret</b> (the <i>Value</i>, shown only once in Azure). Needed for "
        "purchase-order and daily-report emails.",
        "<b>Your Microsoft 365 login</b> (to reach OneDrive), your <b>BackOfficePro admin PIN</b>, and the "
        "<b>GitHub releases link</b>: github.com/ashdin01/BackOfficePro/releases/latest",
        "A copy of the <b>USB backup stick</b> kept off the premises, and the till IP address written down.",
    ]),
    ("h2", "ON THE NEW WINDOWS PC"),
    ("steps", [
        "<b>1. Get the backups.</b> Sign in to Microsoft 365 and OneDrive, and let <i>BackOfficePro Backups</i> "
        "sync down (or plug in the USB stick). Pick the newest <font face='Courier'>supermarket_....db</font>. "
        "Cider's backups are in the <font face='Courier'>harcourt_cider</font> folder inside it.",
        "<b>2. Install.</b> Download <font face='Courier'>BackOfficePro-Setup-x.y.z.exe</font> from the link "
        "above and run it. If Windows says <i>Protected your PC</i>: More info, then Run anyway.",
        "<b>3. Open BackOfficePro.</b> On a new PC it asks you to set a PIN: choose any (the restore replaces it).",
        "<b>4. Restore.</b> Click <b>Restore Backup</b> in the sidebar, pick the file from step 1, answer Yes, "
        "then close and reopen. Log in as the store the backup belongs to; the app refuses a backup from the "
        "other store. Product images are put back automatically if the <font face='Courier'>images</font> "
        "folder is beside the backup.",
        "<b>5. Check the data.</b> Log in with your normal PIN. Look up a product whose price you know. "
        "Run a report. Open a purchase order. Check the images are there.",
    ]),
    ("h2", "RE-ENTER WHAT BACKUPS DON'T HOLD"),
    ("steps", [
        "<b>6. Email.</b> Settings, then Purchase Orders: enter the Microsoft client secret, then send a test email.",
        "<b>7. Daily report.</b> Settings, then Daily Report: tick <i>Schedule on this PC</i> (this PC's 6:30 task).",
        "<b>8. ATRIA login.</b> Settings, then ATRIA Login: enter the username and password, click "
        "<i>Test Login</i>, then Save. Without it sales stop importing (the Home screen will show it).",
        "<b>9. Backup folders.</b> Settings, then Backup: check the USB and OneDrive folders point at the right "
        "place, press <i>Backup Now</i> on both. Do the same for the other store.",
    ]),
    ("h2", "TILLS AND PHONES"),
    ("steps", [
        "<b>10. Tills and mobile app.</b> They talk to this PC by its address. If the new PC has a different IP "
        "address, change it on each till and the phone, or give the new PC the old address in the router. "
        "The API key comes back with the backup; if a till says <i>unauthorised</i>, check Settings, then "
        "Stocktake / API.",
    ]),
    ("h2", "FINISH"),
    ("steps", [
        "<b>11. Home screen, System health:</b> every line should be green, or have a reason you understand. "
        "Import today's sales if the ATRIA line is amber.",
        "<b>12. Only if the old PC was lost or stolen:</b> it still holds your saved logins. Change the ATRIA "
        "password and make a new Azure client secret.",
    ]),
    ("space", 5),
    ("note", "Last practised: ______ / ______ / ________ &nbsp;&nbsp; By: ______________ &nbsp;&nbsp; "
             "Time taken: ________ &nbsp;&nbsp; Anything that went wrong: ______________________________"),
]


def build(out_path=DEFAULT_OUT) -> str:
    story = []
    for kind, value in CONTENT:
        if kind == "title":
            story.append(Paragraph(value, h1))
        elif kind == "note":
            story.append(Paragraph(value, small))
        elif kind == "h2":
            story.append(Paragraph(value, h2))
        elif kind == "steps":
            story.append(steps(value))
        elif kind == "space":
            story.append(Spacer(1, value))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    SimpleDocTemplate(out_path, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=11 * mm,
                      bottomMargin=9 * mm, title="BackOfficePro recovery checklist",
                      author="BackOfficePro").build(story)
    return out_path


if __name__ == "__main__":
    print("saved", build(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT))
