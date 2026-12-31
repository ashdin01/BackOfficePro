"""Seasonal Min/Max levels. What applies today comes from the season_now view."""
from database.connection import db_conn


def get_all() -> list[dict]:
    with db_conn() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT s.*, COUNT(l.barcode) AS item_count
            FROM seasons s LEFT JOIN season_levels l ON l.season_id = s.id
            GROUP BY s.id ORDER BY s.start_md, s.name
        """)]


def get_by_id(season_id) -> dict | None:
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM seasons WHERE id=?", (season_id,)).fetchone()
        return dict(row) if row else None


_ITEM_COLUMNS = """p.barcode, p.description, COALESCE(p.reorder_point, 0) AS normal_min,
                   COALESCE(p.reorder_max, 0) AS normal_max"""


def get_items(season_id) -> list[dict]:
    with db_conn() as conn:
        return [dict(r) for r in conn.execute(f"""
            SELECT {_ITEM_COLUMNS}, l.min_qty, l.max_qty
            FROM season_levels l JOIN products p ON p.barcode = l.barcode
            WHERE l.season_id = ? ORDER BY p.description
        """, (season_id,))]


def get_products(*, supplier_id=None, group_id=None, barcode=None) -> list[dict]:
    """Active products to add to a season, by supplier, group or barcode."""
    where, value = (("p.supplier_id = ?", supplier_id) if supplier_id is not None else
                    ("p.group_id = ?", group_id) if group_id is not None else
                    ("p.barcode = ?", barcode))
    with db_conn() as conn:
        return [dict(r) for r in conn.execute(
            f"SELECT {_ITEM_COLUMNS} FROM products p WHERE p.active = 1 AND {where} "
            "ORDER BY p.description", (value,))]


def save(season_id, name, start_md, end_md, active, levels) -> int:
    """Create (season_id None) or replace a season and its levels in one transaction.
    levels: iterable of (barcode, min_qty, max_qty)."""
    with db_conn() as conn:
        try:
            if season_id is None:
                season_id = conn.execute(
                    "INSERT INTO seasons (name, start_md, end_md, active) VALUES (?,?,?,?)",
                    (name, start_md, end_md, active)).lastrowid
            else:
                conn.execute("UPDATE seasons SET name=?, start_md=?, end_md=?, active=? WHERE id=?",
                             (name, start_md, end_md, active, season_id))
                conn.execute("DELETE FROM season_levels WHERE season_id=?", (season_id,))
            conn.executemany(
                "INSERT INTO season_levels (season_id, barcode, min_qty, max_qty) VALUES (?,?,?,?)",
                [(season_id, *level) for level in levels])
            conn.commit()
            return season_id
        except Exception:
            conn.rollback()
            raise


def delete(season_id) -> None:
    with db_conn() as conn:
        try:
            conn.execute("DELETE FROM season_levels WHERE season_id=?", (season_id,))
            conn.execute("DELETE FROM seasons WHERE id=?", (season_id,))
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def get_current(barcodes) -> dict:
    """{barcode: {min_qty, max_qty, season_name}} for those in a season today."""
    barcodes = list(barcodes)
    if not barcodes:
        return {}
    with db_conn() as conn:
        marks = ",".join("?" * len(barcodes))
        return {r["barcode"]: dict(r) for r in conn.execute(
            f"SELECT * FROM season_now WHERE barcode IN ({marks})", barcodes)}
