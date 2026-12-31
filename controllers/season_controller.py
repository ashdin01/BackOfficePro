from datetime import date

import models.season as season_model
import models.product_merge as merge_model


def get_all(today=None) -> list[dict]:
    today = (today or date.today()).strftime("%m-%d")
    rows = season_model.get_all()
    for row in rows:
        row["status"] = status_of(row, today)
    return rows


def status_of(season, today_md) -> str:
    if not season["active"]:
        return "Off"
    start, end = season["start_md"], season["end_md"]
    running = (start <= today_md <= end) if start <= end else (today_md >= start or today_md <= end)
    return "Running now" if running else "Waiting"


def get_by_id(season_id):
    return season_model.get_by_id(season_id)


def get_items(season_id):
    return season_model.get_items(season_id)


def get_supplier_products(supplier_id):
    return season_model.get_products(supplier_id=supplier_id)


def get_group_products(group_id):
    return season_model.get_products(group_id=group_id)


def find_product(text) -> dict | None:
    """An active product from a barcode, alias barcode or PLU."""
    row = merge_model.resolve_target(text)
    found = season_model.get_products(barcode=row["barcode"]) if row else []
    return found[0] if found else None


def get_current(barcodes) -> dict:
    return season_model.get_current(barcodes)


def save(season_id, name, *, start_md, end_md, active, levels) -> int:
    """Raises ValueError if the name is blank or a Max is below its Min."""
    name = (name or "").strip()
    if not name:
        raise ValueError("Give the season a name.")
    levels = list(levels)
    for barcode, low, high in levels:
        if low < 0 or high < 0:
            raise ValueError("Min and Max cannot be negative.")
        if high < low:
            raise ValueError(f"Max is below Min for {barcode}.")
    return season_model.save(season_id, name, start_md, end_md, 1 if active else 0, levels)


def delete(season_id) -> None:
    season_model.delete(season_id)
