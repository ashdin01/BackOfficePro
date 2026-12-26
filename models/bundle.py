from datetime import date

from database.connection import db_conn


def get_all(active_only=False, include_upcoming=False):
    """All bundles, or with active_only just those on offer today (plus, with
    include_upcoming, those that start later)."""
    with db_conn() as conn:
        q, params = "SELECT * FROM bundles", ()
        if active_only:
            today = date.today().isoformat()
            q += " WHERE active=1 AND (end_date IS NULL OR end_date >= ?)"
            params = (today,)
            if not include_upcoming:
                q += " AND (start_date IS NULL OR start_date <= ?)"
                params += (today,)
        q += " ORDER BY name"
        return conn.execute(q, params).fetchall()


def get_by_id(bundle_id):
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM bundles WHERE id=?", (bundle_id,)).fetchone()
        return dict(row) if row else None


def create(name, description, required_qty, price, start_date=None, end_date=None):
    with db_conn() as conn:
        cur = conn.execute(
            "INSERT INTO bundles (name, description, required_qty, price, start_date, end_date)"
            " VALUES (?,?,?,?,?,?)",
            (name, description or '', required_qty, price, start_date, end_date)
        )
        conn.commit()
        return cur.lastrowid


def update(bundle_id, name, description, required_qty, price, active,
           start_date=None, end_date=None):
    with db_conn() as conn:
        conn.execute(
            "UPDATE bundles SET name=?, description=?, required_qty=?, price=?, active=?,"
            " start_date=?, end_date=? WHERE id=?",
            (name, description or '', required_qty, price, 1 if active else 0,
             start_date, end_date, bundle_id)
        )
        conn.commit()


def get_eligible(bundle_id):
    with db_conn() as conn:
        return conn.execute(
            "SELECT * FROM bundle_eligible WHERE bundle_id=? ORDER BY description",
            (bundle_id,)
        ).fetchall()


def add_eligible(bundle_id, barcode, description, unit_qty=1):
    """Insert a bundle eligible row and return its id."""
    with db_conn() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO bundle_eligible (bundle_id, barcode, description, unit_qty) VALUES (?,?,?,?)",
            (bundle_id, barcode, description or '', int(unit_qty) if unit_qty else 1)
        )
        conn.commit()
        return cur.lastrowid


def update_eligible_unit_qty(eligible_id, unit_qty):
    with db_conn() as conn:
        conn.execute(
            "UPDATE bundle_eligible SET unit_qty=? WHERE id=?",
            (int(unit_qty) if unit_qty else 1, eligible_id)
        )
        conn.commit()


def delete_eligible(eligible_id):
    with db_conn() as conn:
        conn.execute("DELETE FROM bundle_eligible WHERE id=?", (eligible_id,))
        conn.commit()


def resolve_barcode_description(barcode):
    """Look up a human-readable description for a barcode from products or selling units."""
    with db_conn() as conn:
        row = conn.execute(
            "SELECT description FROM products WHERE barcode=?", (barcode,)
        ).fetchone()
        if row:
            return row[0]
        row = conn.execute(
            "SELECT label FROM product_selling_units WHERE barcode=?", (barcode,)
        ).fetchone()
        if row:
            return row[0]
        return ''


def resolve_barcode_unit_qty(barcode):
    """Return unit_qty from product_selling_units if the barcode is a selling unit, else 1."""
    with db_conn() as conn:
        row = conn.execute(
            "SELECT unit_qty FROM product_selling_units WHERE barcode=? AND active=1 LIMIT 1",
            (barcode,)
        ).fetchone()
        return max(1, int(row['unit_qty'])) if row and row['unit_qty'] else 1
