"""Aggregates dated reminders from multiple domains into a single
'upcoming tasks' feed for the home screen — recurring supplier order days,
purchase orders approaching delivery, and RSA certs approaching expiry.

No dedicated tasks table: each item is derived live from its own domain's
data, so it naturally disappears once the underlying state changes (PO
received, cert renewed, order placed).
"""
import os
from datetime import date, datetime

import models.supplier as supplier_model
import models.purchase_order as po_model
import models.user as user_model
import models.product_batches as product_batches_model
import models.settings as settings_model
import controllers.special_controller as special_ctrl
import controllers.note_controller as note_ctrl


def _parse_date(value):
    if isinstance(value, date):
        return value
    return datetime.strptime(value, "%Y-%m-%d").date()


def _severity(due_date, today):
    if due_date < today:
        return "overdue"
    if due_date == today:
        return "today"
    return "soon"


def get_upcoming_tasks() -> list[dict]:
    today = date.today()
    tasks = []

    for supplier in supplier_model.get_order_due_today():
        tasks.append({
            "kind": "order_due",
            "icon": "🛒",
            "title": supplier["name"],
            "subtitle": "Order due today",
            "due_date": today,
            "ref_id": supplier["id"],
            "severity": "today",
        })

    for po in po_model.get_upcoming_deliveries():
        due_date = _parse_date(po["delivery_date"])
        tasks.append({
            "kind": "po_delivery",
            "icon": "📦",
            "title": f"PO {po['po_number']} — {po['supplier_name']}",
            "subtitle": f"Delivery due {due_date.strftime('%d %b %Y')}",
            "due_date": due_date,
            "ref_id": po["id"],
            "severity": _severity(due_date, today),
        })

    for user in user_model.get_expiring_rsa_certs():
        due_date = _parse_date(user["rsa_expiry_date"])
        tasks.append({
            "kind": "rsa_expiry",
            "icon": "🪪",
            "title": user["full_name"] or user["username"],
            "subtitle": f"RSA certificate expires {due_date.strftime('%d %b %Y')}",
            "due_date": due_date,
            "ref_id": user["id"],
            "severity": _severity(due_date, today),
        })

    for batch in product_batches_model.get_expiring_batches():
        due_date = _parse_date(batch["use_by_date"])
        tasks.append({
            "kind": "batch_expiry",
            "icon": "⏳",
            "title": batch["description"],
            "subtitle": f"Use by {due_date.strftime('%d %b %Y')} — "
                        f"{batch['qty_received']:g} received {batch['received_date']}",
            "due_date": due_date,
            "ref_id": batch["id"],
            "severity": _severity(due_date, today),
            "plu": batch["plu"],
            "barcode": batch["barcode"],
            "qty_received": batch["qty_received"],
            "received_date": batch["received_date"],
        })

    for phase, special in special_ctrl.get_reminders(today):
        due_date = _parse_date(special["start_date" if phase == "start" else "end_date"])
        if phase == "start":
            subtitle = f"Special starts {due_date:%a %d %b} \u2014 set prices and tickets"
        elif not special["active"]:
            subtitle, due_date = "Special cancelled \u2014 change prices back", today
        else:
            subtitle = f"Special ends {due_date:%a %d %b} \u2014 change prices back after close"
        tasks.append({
            "kind": f"special_{phase}",
            "icon": "\U0001f3f7",
            "title": special["name"],
            "subtitle": subtitle,
            "due_date": due_date,
            "ref_id": special["id"],
            "severity": _severity(due_date, today),
        })

    for note in note_ctrl.get_reminders(today):
        due_date = _parse_date(note["due_date"])
        tasks.append({
            "kind": "note",
            "icon": "\U0001f4dd",
            "title": note["note"],
            "subtitle": f"Due {due_date.strftime('%d %b %Y')}",
            "due_date": due_date,
            "ref_id": note["id"],
            "severity": _severity(due_date, today),
        })

    # RSA renewals always lead the list — a lapsed RSA cert is a compliance
    # risk, so it must outrank PO/order reminders regardless of due date.
    tasks.sort(key=lambda t: (t["kind"] != "rsa_expiry", t["due_date"]))
    return tasks


def write_use_by_pdf(tasks, now=None, out_dir=None) -> str:
    """PDF of the use-by items in tasks (as returned by get_upcoming_tasks),
    most urgent first. Saved to Downloads; returns the path. Raises ValueError if
    there are none, OSError if it can't be written."""
    batches = sorted((t for t in tasks if t["kind"] == "batch_expiry"),
                     key=lambda t: (t["due_date"], t["title"]))
    if not batches:
        raise ValueError("There are no use-by items to print.")
    from utils.use_by_pdf import build_use_by_pdf
    now = now or datetime.now()
    out_dir = out_dir or os.path.join(os.path.expanduser("~"), "Downloads")
    os.makedirs(out_dir, exist_ok=True)
    stem = f"UseBy_{now:%Y-%m-%d_%H%M}"
    path, n = os.path.join(out_dir, stem + ".pdf"), 2
    while os.path.exists(path):
        path, n = os.path.join(out_dir, f"{stem}_{n}.pdf"), n + 1
    build_use_by_pdf(path, batches, now, store_name=settings_model.get_setting("store_name", ""))
    return path
