"""Specials: sale prices that apply from a start date to an end date, inclusive.

The product's normal sell_price is never changed; a special sits on top of it.
"""
from datetime import date

from database.connection import db_conn


def get_all():
    with db_conn() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT s.*, COUNT(i.id) AS item_count
            FROM specials s LEFT JOIN special_items i ON i.special_id = s.id
            GROUP BY s.id ORDER BY s.start_date DESC, s.name
        """).fetchall()]


def get_by_id(special_id):
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM specials WHERE id=?", (special_id,)).fetchone()
        return dict(row) if row else None


def get_pricing(barcodes):
    """{barcode: description, plu, unit, variable_weight, sell_price, cost_price,
    tax_rate}. A product that is a selling unit takes the selling unit's price and
    costs its share of the master plus packaging, as the GP report does."""
    barcodes = list(barcodes)
    if not barcodes:
        return {}
    marks = ",".join("?" * len(barcodes))
    with db_conn() as conn:
        rows = conn.execute(f"""
            SELECT p.barcode, p.description, p.plu, p.unit, p.variable_weight,
                   CASE WHEN su.sell_price > 0 THEN su.sell_price
                        ELSE p.sell_price END AS sell_price,
                   CASE WHEN m.barcode IS NULL THEN p.cost_price
                        ELSE m.cost_price * su.unit_qty + su.packaging_cost END AS cost_price,
                   COALESCE(m.tax_rate, p.tax_rate) AS tax_rate
            FROM products p
            LEFT JOIN product_selling_units su ON su.barcode = p.barcode AND su.active = 1
            LEFT JOIN products m ON m.barcode = su.master_barcode
            WHERE p.barcode IN ({marks})
        """, barcodes).fetchall()
        return {r["barcode"]: dict(r) for r in rows}


def get_items(special_id):
    with db_conn() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT i.* FROM special_items i JOIN products p ON p.barcode = i.barcode
            WHERE i.special_id = ? ORDER BY p.description
        """, (special_id,)).fetchall()]


def find_clashes(barcodes, start_date, end_date, exclude_id=None):
    """Active specials holding any of these barcodes on overlapping dates."""
    barcodes = list(barcodes)
    if not barcodes:
        return []
    marks = ",".join("?" * len(barcodes))
    with db_conn() as conn:
        return [dict(r) for r in conn.execute(f"""
            SELECT s.name, p.description
            FROM special_items i
            JOIN specials s ON s.id = i.special_id
            JOIN products p ON p.barcode = i.barcode
            WHERE i.barcode IN ({marks}) AND s.active = 1
              AND s.start_date <= ? AND s.end_date >= ? AND s.id != ?
            ORDER BY p.description
        """, [*barcodes, end_date, start_date, exclude_id or 0]).fetchall()]


def save(special_id, name, start_date, end_date, active, items):
    """Create (special_id None) or replace a special and its items in one
    transaction; return the id. items: [(barcode, special_price, normal, cost)].

    A change to the dates or prices clears the matching tick-off, so the home
    screen asks for the till to be updated again.
    """
    with db_conn() as conn:
        if special_id is None:
            special_id = conn.execute(
                "INSERT INTO specials (name, start_date, end_date, active) VALUES (?,?,?,?)",
                (name, start_date, end_date, int(active))).lastrowid
        else:
            old = conn.execute("SELECT * FROM specials WHERE id=?", (special_id,)).fetchone()
            before = {r["barcode"]: r["special_price"] for r in conn.execute(
                "SELECT barcode, special_price FROM special_items WHERE special_id=?",
                (special_id,))}
            prices_changed = before != {i[0]: i[1] for i in items}
            conn.execute(
                "UPDATE specials SET name=?, start_date=?, end_date=?, active=? WHERE id=?",
                (name, start_date, end_date, int(active), special_id))
            if active and (prices_changed or old["start_date"] != start_date or not old["active"]):
                conn.execute("UPDATE specials SET start_done_at=NULL WHERE id=?", (special_id,))
            if active and (old["end_date"] != end_date or not old["active"]):
                conn.execute("UPDATE specials SET end_done_at=NULL WHERE id=?", (special_id,))
        # Once a special has started, keep the normal price and cost it started with.
        kept = {}
        if start_date <= date.today().isoformat():
            kept = {r["barcode"]: (r["normal_price"], r["cost_price"]) for r in conn.execute(
                "SELECT * FROM special_items WHERE special_id=?", (special_id,))}
        conn.execute("DELETE FROM special_items WHERE special_id=?", (special_id,))
        conn.executemany(
            "INSERT INTO special_items (special_id, barcode, special_price, normal_price,"
            " cost_price) VALUES (?,?,?,?,?)",
            [(special_id, bc, price, *kept.get(bc, (normal, cost)))
             for bc, price, normal, cost in items])
        conn.commit()
        return special_id


def delete(special_id):
    with db_conn() as conn:
        conn.execute("DELETE FROM specials WHERE id=?", (special_id,))
        conn.commit()


def mark_done(special_id, phase):
    column = {"start": "start_done_at", "end": "end_done_at"}[phase]
    with db_conn() as conn:
        conn.execute(
            f"UPDATE specials SET {column}=datetime('now','localtime') WHERE id=?", (special_id,))
        conn.commit()


def get_due_reminders(today, tomorrow, oldest_end):
    """[(phase, special row)] still needing the till and tickets changed."""
    with db_conn() as conn:
        starts = conn.execute("""
            SELECT * FROM specials WHERE active=1 AND start_done_at IS NULL
              AND start_date <= ? AND end_date > ?
        """, (tomorrow, today)).fetchall()
        # Finished ones, and cancelled ones whose prices were already put in.
        ends = conn.execute("""
            SELECT * FROM specials WHERE end_done_at IS NULL AND (
                   (active=1 AND end_date <= ? AND end_date >= ?)
                OR (active=0 AND start_done_at IS NOT NULL AND end_date >= ?))
        """, (today, oldest_end, oldest_end)).fetchall()
    return [("start", dict(r)) for r in starts] + [("end", dict(r)) for r in ends]
