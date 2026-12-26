import os
from datetime import date, datetime, timedelta

import models.settings as settings_model
import models.special as special_model

END_REMINDER_DAYS = 14


def get_all() -> list[dict]:
    rows = special_model.get_all()
    for row in rows:
        row["status"] = status_of(row)
    return rows


def status_of(special, today=None) -> str:
    today = (today or date.today()).isoformat()
    if not special["active"]:
        return "Cancelled"
    if today < special["start_date"]:
        return "Scheduled"
    return "Ended" if today > special["end_date"] else "Running"


def get_for_pos(today=None) -> list[dict]:
    """Running and upcoming specials for the tills, which apply the dates
    themselves so a special still starts and stops while offline."""
    today = (today or date.today()).isoformat()
    return [{
        "id": s["id"], "name": s["name"],
        "start_date": s["start_date"], "end_date": s["end_date"],
        "items": [{"barcode": i["barcode"], "price": i["special_price"]}
                  for i in special_model.get_items(s["id"])],
    } for s in special_model.get_all() if s["active"] and s["end_date"] >= today]


def get_by_id(special_id) -> dict | None:
    return special_model.get_by_id(special_id)


def get_items(special_id) -> list[dict]:
    """Saved items with each product's current description, price and cost."""
    items = special_model.get_items(special_id)
    pricing = special_model.get_pricing(i["barcode"] for i in items)
    return [{**pricing[i["barcode"]], "special_price": i["special_price"]} for i in items]


def get_pricing(barcodes) -> dict:
    return special_model.get_pricing(barcodes)


def margin_pct(price, cost_price, tax_rate) -> float | None:
    """Margin at a price inc GST, from a cost ex GST. None if price or cost unknown."""
    if not price or not cost_price:
        return None
    return (1 - cost_price * (1 + (tax_rate or 0) / 100) / price) * 100


def percent_off(price, percent) -> float:
    return round(price * (1 - percent / 100) + 1e-9, 2)


def save(special_id, name, start_date: date, end_date: date, active, prices: dict) -> int:
    """prices: {barcode: special price inc GST}. Raises ValueError with the
    reason if the special can't be saved."""
    name = (name or "").strip()
    if not name:
        raise ValueError("The special needs a name.")
    if end_date < start_date:
        raise ValueError("The end date is before the start date.")
    if not prices:
        raise ValueError("Add at least one product.")
    pricing = special_model.get_pricing(prices)
    for barcode, price in prices.items():
        if barcode not in pricing:
            raise ValueError(f"Product {barcode} not found.")
        if not price or price <= 0:
            raise ValueError(f"{pricing[barcode]['description']} has no special price.")
    start, end = start_date.isoformat(), end_date.isoformat()
    if active:
        clashes = special_model.find_clashes(prices, start, end, special_id)
        if clashes:
            lines = [f"{c['description']} is already in \u201c{c['name']}\u201d" for c in clashes[:8]]
            if len(clashes) > 8:
                lines.append(f"\u2026and {len(clashes) - 8} more")
            raise ValueError("These dates overlap another special:\n" + "\n".join(lines))
    items = [(bc, round(price, 2), pricing[bc]["sell_price"], pricing[bc]["cost_price"])
             for bc, price in prices.items()]
    return special_model.save(special_id, name, start, end, active, items)


def delete(special_id) -> None:
    special_model.delete(special_id)


def mark_done(special_id, phase) -> None:
    special_model.mark_done(special_id, phase)


def get_reminders(today=None) -> list[tuple[str, dict]]:
    today = today or date.today()
    return special_model.get_due_reminders(
        today.isoformat(), (today + timedelta(days=1)).isoformat(),
        (today - timedelta(days=END_REMINDER_DAYS)).isoformat())


def _out_path(stem, out_dir):
    out_dir = out_dir or os.path.join(os.path.expanduser("~"), "Downloads")
    os.makedirs(out_dir, exist_ok=True)
    path, n = os.path.join(out_dir, stem + ".pdf"), 2
    while os.path.exists(path):
        path, n = os.path.join(out_dir, f"{stem}_{n}.pdf"), n + 1
    return path


def write_sheet_pdf(special_id, phase, out_dir=None, now=None) -> str:
    """List of prices to change when a special starts ('start') or ends ('end')."""
    from utils.price_change_pdf import build_price_change_pdf
    special = special_model.get_by_id(special_id)
    items = get_items(special_id)
    if not special or not items:
        raise ValueError("This special has no products.")
    now = now or datetime.now()
    changes = []
    for item in items:
        was, new = item["sell_price"], item["special_price"]
        if phase == "end":
            was, new = new, was
        weighed = item["variable_weight"] or (item["unit"] or "").lower() == "kg"
        changes.append({"plu": item["plu"] or "", "description": item["description"],
                        "was": was, "now": new or 0, "basis": "kg" if weighed else "ea"})
    when = date.fromisoformat(special["start_date" if phase == "start" else "end_date"])
    verb = "STARTS" if phase == "start" else "ENDS"
    path = _out_path(f"Special_{phase}_{special_id}_{now:%Y-%m-%d_%H%M}", out_dir)
    build_price_change_pdf(
        path, changes, now, store_name=settings_model.get_setting("store_name", ""),
        title=f"SPECIAL {verb} {when:%a %d %b} \u2014 {special['name']}")
    return path


def write_tickets_pdf(special_id, out_dir=None, now=None) -> str:
    """One sale ticket per product, showing the special and normal price."""
    from utils.label_pdf import generate_special_tickets_pdf
    special = special_model.get_by_id(special_id)
    items = get_items(special_id)
    if not special or not items:
        raise ValueError("This special has no products.")
    now = now or datetime.now()
    path = _out_path(f"Special_tickets_{special_id}_{now:%Y-%m-%d_%H%M}", out_dir)
    return generate_special_tickets_pdf(items, date.fromisoformat(special["end_date"]), path)
