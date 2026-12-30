from utils.quantity import pack_size
from database.connection import db_conn

# Units ordered / still outstanding on a line, for queries that join
# purchase_orders as `po` and po_lines as `pl`. IO/RO store ordered_qty in
# units; PO/CN store cartons. received_units is always exact units.
_ORDERED_UNITS = ("(CASE WHEN po.po_type IN ('IO','RO') THEN pl.ordered_qty "
                  "ELSE pl.ordered_qty * COALESCE(pl.pack_qty, 1) END)")
_OUTSTANDING_UNITS = f"ROUND({_ORDERED_UNITS} - pl.received_units, 3)"


def get_by_po(po_id):
    with db_conn() as conn:
        return conn.execute(
            "SELECT * FROM po_lines WHERE po_id=?"
            " ORDER BY COALESCE(sort_order, id), id",
            (po_id,)
        ).fetchall()


def add_note(po_id: int, text: str) -> int:
    """Insert a note line (no barcode, no qty).

    barcode is NULL — SQLite FK checks are skipped for NULL by design,
    so no PRAGMA workaround is required.
    """
    with db_conn() as conn:
        conn.execute("""
            INSERT INTO po_lines
                (po_id, barcode, description, ordered_qty, unit_cost, pack_qty, is_note)
            VALUES (?, NULL, ?, 0, 0, 1, 1)
        """, (po_id, text))
        note_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.commit()
        return note_id


def renumber_sort_order(po_id: int, ordered_ids: list):
    """Set sort_order = 10, 20, 30... for lines in the given id order."""
    with db_conn() as conn:
        for i, line_id in enumerate(ordered_ids):
            conn.execute(
                "UPDATE po_lines SET sort_order=? WHERE id=? AND po_id=?",
                ((i + 1) * 10, line_id, po_id)
            )
        conn.commit()


def add(po_id, barcode, description, ordered_qty, unit_cost=0, notes='', pack_qty=1,
        buy_unit=None):
    """buy_unit None takes what this order's supplier sells the product as."""
    with db_conn() as conn:
        if buy_unit is None:
            row = conn.execute("""
                SELECT ps.buy_unit FROM purchase_orders po
                JOIN product_suppliers ps ON ps.supplier_id = po.supplier_id AND ps.barcode = ?
                WHERE po.id = ?
            """, (barcode, po_id)).fetchone()
            buy_unit = row['buy_unit'] if row else 'Carton'
        conn.execute("""
            INSERT INTO po_lines
                (po_id, barcode, description, ordered_qty, unit_cost, notes, pack_qty, buy_unit)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (po_id, barcode, description, ordered_qty, unit_cost, notes, pack_size(pack_qty),
              buy_unit))
        conn.commit()


def update(line_id, ordered_qty, unit_cost, notes):
    with db_conn() as conn:
        conn.execute("""
            UPDATE po_lines SET ordered_qty=?, unit_cost=?, notes=? WHERE id=?
        """, (ordered_qty, unit_cost, notes, line_id))
        conn.commit()


# received_qty -> exact units for a line, by PO type (IO/RO already hold units).
_UNITS_FROM_QTY_SQL = (
    "ROUND(CASE WHEN (SELECT po_type FROM purchase_orders WHERE id = po_lines.po_id)"
    " IN ('IO','RO') THEN ? ELSE ? * COALESCE(pack_qty, 1) END, 3)"
)


def receive(line_id, received_qty, actual_cost=None, unit_cost=None, is_promo=None):
    with db_conn() as conn:
        fields = ["received_qty=?", f"received_units={_UNITS_FROM_QTY_SQL}"]
        params = [received_qty, received_qty, received_qty]
        if actual_cost is not None:
            fields.append("actual_cost=?")
            params.append(actual_cost)
        if unit_cost is not None:
            fields.append("unit_cost=?")
            params.append(unit_cost)
        if is_promo is not None:
            fields.append("is_promo=?")
            params.append(1 if is_promo else 0)
        params.append(line_id)
        conn.execute(f"UPDATE po_lines SET {', '.join(fields)} WHERE id=?", params)
        conn.commit()


def correct_received(line_id, new_received_qty):
    """Correct the received quantity on a line — used for partial PO corrections.

    new_received_qty is in the PO's ordering unit (cartons, or units for IO/RO);
    received_units is recomputed from it.
    """
    with db_conn() as conn:
        conn.execute(
            f"UPDATE po_lines SET received_qty=?, received_units={_UNITS_FROM_QTY_SQL} WHERE id=?",
            (new_received_qty, new_received_qty, new_received_qty, line_id)
        )
        conn.commit()


def delete(line_id):
    with db_conn() as conn:
        conn.execute("DELETE FROM po_lines WHERE id = ?", (line_id,))
        conn.commit()


def get_received_count(po_id) -> int:
    """Number of po_lines with at least one unit received."""
    with db_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM po_lines WHERE po_id=? AND received_units > 0",
            (po_id,)
        ).fetchone()
        return int(row[0]) if row else 0


def get_unreceived(po_id) -> list:
    """Lines with fewer units received than ordered. Returns list of dicts.

    ordered_qty / received_qty are in the PO's ordering unit; received_units is
    the exact unit count and ordered_units the unit equivalent of ordered_qty.
    """
    with db_conn() as conn:
        return [dict(r) for r in conn.execute(
            f"SELECT pl.id, pl.description, pl.ordered_qty, pl.received_qty, "
            f"pl.received_units, {_ORDERED_UNITS} AS ordered_units "
            f"FROM po_lines pl JOIN purchase_orders po ON po.id = pl.po_id "
            f"WHERE pl.po_id=? AND pl.is_note=0 AND pl.received_units < {_ORDERED_UNITS}",
            (po_id,)
        ).fetchall()]


def get_last_ordered(barcodes, supplier_id) -> dict:
    """
    Most recent order line for each barcode from this supplier, ignoring
    cancelled/reversed POs. Used by the mobile Order Prep screen to show
    "last ordered: N on DATE" alongside the current min/max and on-hand count.
    Returns {barcode: {ordered_qty, pack_qty, po_number, order_date}}.
    """
    if not barcodes:
        return {}
    with db_conn() as conn:
        placeholders = ','.join('?' * len(barcodes))
        rows = conn.execute(f"""
            SELECT l.barcode, l.ordered_qty, l.pack_qty, po.po_number,
                   COALESCE(po.delivery_date, po.created_at) AS order_date
            FROM po_lines l
            JOIN purchase_orders po ON po.id = l.po_id
            WHERE po.supplier_id = ? AND l.barcode IN ({placeholders})
              AND l.is_note = 0
              AND po.status NOT IN ('CANCELLED', 'REVERSED')
            ORDER BY po.created_at DESC
        """, (supplier_id, *barcodes)).fetchall()
        result = {}
        for r in rows:
            if r['barcode'] not in result:   # first row per barcode = most recent
                result[r['barcode']] = dict(r)
        return result


def get_last_cost_by_supplier(barcode) -> dict:
    """
    Most recent cost (ex GST) on file for this product from each supplier
    that has ever had a PO line for it, ignoring cancelled/reversed POs.
    Prefers actual_cost (what was actually invoiced/received) over unit_cost
    (what was ordered at), same convention as the PO receipt screen.
    Returns {supplier_id: cost}. A supplier with no PO history for this
    barcode is simply absent — callers should treat that as "no price on
    file" rather than defaulting to 0.
    """
    with db_conn() as conn:
        rows = conn.execute("""
            SELECT po.supplier_id,
                   COALESCE(NULLIF(l.actual_cost, 0), l.unit_cost) AS cost
            FROM po_lines l
            JOIN purchase_orders po ON po.id = l.po_id
            WHERE l.barcode = ? AND l.is_note = 0
              AND po.status NOT IN ('CANCELLED', 'REVERSED')
            ORDER BY po.created_at DESC
        """, (barcode,)).fetchall()
        result = {}
        for r in rows:
            if r['supplier_id'] not in result:   # first row per supplier = most recent
                result[r['supplier_id']] = float(r['cost'])
        return result


def get_on_order_units(barcodes) -> dict:
    """
    Units already committed on open (DRAFT/SENT) POs, keyed by barcode.
    For standard POs ordered_qty is cartons → multiply by pack_qty.
    For IO/RO POs ordered_qty is already units.
    Returns {barcode: float}.
    """
    if not barcodes:
        return {}
    with db_conn() as conn:
        ph = ','.join('?' * len(barcodes))
        rows = conn.execute(f"""
            SELECT pl.barcode,
                   COALESCE(SUM(MAX(0.0, {_OUTSTANDING_UNITS})), 0.0) AS on_order_units
            FROM po_lines pl
            JOIN purchase_orders po ON pl.po_id = po.id
            WHERE po.status IN ('DRAFT', 'SENT')
              AND pl.barcode IN ({ph})
            GROUP BY pl.barcode
        """, barcodes).fetchall()
        result = {b: 0.0 for b in barcodes}
        for r in rows:
            result[r['barcode']] = float(r['on_order_units'])
        return result


def get_on_order_totals() -> dict:
    """{barcode: outstanding units} across open POs, for every product that has
    any. Same statuses as get_on_order_total/get_on_order_detail."""
    with db_conn() as conn:
        rows = conn.execute(
            f"SELECT pl.barcode, SUM({_OUTSTANDING_UNITS}) AS units "
            "FROM po_lines pl "
            "JOIN purchase_orders po ON po.id = pl.po_id "
            "WHERE po.status IN ('DRAFT','SENT','PARTIAL') "
            f"AND {_OUTSTANDING_UNITS} > 0 "
            "GROUP BY pl.barcode"
        ).fetchall()
        return {r['barcode']: float(r['units']) for r in rows}


def get_on_order_total(barcode) -> int:
    """Returns total outstanding units across open POs for a single barcode."""
    with db_conn() as conn:
        row = conn.execute(
            f"SELECT COALESCE(SUM({_OUTSTANDING_UNITS}), 0) "
            "FROM po_lines pl "
            "JOIN purchase_orders po ON po.id = pl.po_id "
            "WHERE pl.barcode=? AND po.status IN ('DRAFT','SENT','PARTIAL') "
            f"AND {_OUTSTANDING_UNITS} > 0",
            (barcode,)
        ).fetchone()
        return int(row[0]) if row else 0


def get_on_order_detail(barcode) -> list:
    """Returns per-PO breakdown of outstanding units for a barcode.

    Each dict has: po_number, supplier_name, qty_units, status, po_type.
    RO and IO orders store ordered_qty in units already; all others are in cartons.
    """
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT po.po_number, po.po_type, po.status, "
            "CASE WHEN s.code = 'CASH' AND po.vendor_name <> '' "
            "THEN 'CASH – ' || po.vendor_name ELSE COALESCE(s.name, '—') END AS supplier_name, "
            f"ROUND({_OUTSTANDING_UNITS}, 3) AS qty_units "
            "FROM po_lines pl "
            "JOIN purchase_orders po ON po.id = pl.po_id "
            "LEFT JOIN suppliers s ON s.id = po.supplier_id "
            "WHERE pl.barcode=? AND po.status IN ('DRAFT','SENT','PARTIAL') "
            f"AND {_OUTSTANDING_UNITS} > 0 "
            "ORDER BY po.po_number",
            (barcode,)
        ).fetchall()
        return [dict(r) for r in rows]


def set_counted_units(po_id: int, counts: dict, use_by: dict = None) -> None:
    """Replace the mobile-counted units for a PO's product lines.

    counts is {line_id: units}. Lines not in `counts` are reset to NULL so the
    submitted list is the complete picture. Staging only — no stock or status change.
    use is an optional {line_id: 'YYYY-MM-DD'} of use-by dates captured on the phone.
    """
    use_by = use_by or {}
    with db_conn() as conn:
        conn.execute("UPDATE po_lines SET counted_units=NULL, counted_use_by=NULL WHERE po_id=?", (po_id,))
        for line_id, units in counts.items():
            conn.execute(
                "UPDATE po_lines SET counted_units=?, counted_use_by=? WHERE id=? AND po_id=?",
                (int(units), use_by.get(line_id), line_id, po_id)
            )
        conn.commit()
