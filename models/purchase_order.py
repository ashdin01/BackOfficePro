from utils.quantity import as_qty
import logging
from database.connection import db_conn
from config.constants import CASH_SUPPLIER_CODE
from config.constants import (
    PO_STATUS_CANCELLED, PO_STATUS_SENT, PO_STATUS_PARTIAL,
    PO_CHARGE_TYPES, PO_CHARGE_TYPE_OTHER, PO_CHARGE_TYPE_ROUNDING,
)
from datetime import datetime, timedelta


# Supplier name as shown for an order: a cash purchase shows the typed seller.
_SUPPLIER_NAME = (
    f"CASE WHEN s.code = '{CASH_SUPPLIER_CODE}' AND po.vendor_name <> '' "
    "THEN 'CASH – ' || po.vendor_name ELSE s.name END"
)


def _validate_charges(charges: list) -> None:
    """Raise ValueError if any charge dict is malformed.

    Checked before opening a DB connection so callers get a clear error
    rather than a mid-transaction rollback.
    """
    for i, c in enumerate(charges):
        tag = f"charge[{i}]"
        desc = c.get('description', '')
        if not isinstance(desc, str) or not desc.strip():
            raise ValueError(f"{tag}: description must be a non-empty string")
        charge_type = c.get('charge_type') or PO_CHARGE_TYPE_OTHER
        if charge_type not in PO_CHARGE_TYPES:
            raise ValueError(f"{tag}: charge_type {charge_type!r} is not recognised")
        try:
            tax_rate = float(c['tax_rate'])
        except (TypeError, ValueError, KeyError):
            raise ValueError(f"{tag}: tax_rate must be a number, got {c.get('tax_rate')!r}")
        if not (0.0 <= tax_rate <= 100.0):
            raise ValueError(f"{tag}: tax_rate {tax_rate} is outside 0–100")
        try:
            amount = float(c['amount_inc_tax'])
        except (TypeError, ValueError, KeyError):
            raise ValueError(f"{tag}: amount_inc_tax must be a number, got {c.get('amount_inc_tax')!r}")
        if amount < 0.0 and charge_type != PO_CHARGE_TYPE_ROUNDING:
            raise ValueError(
                f"{tag}: amount_inc_tax {amount} must be >= 0 (only {PO_CHARGE_TYPE_ROUNDING} may be negative)"
            )


def _next_po_number(conn):
    # Atomic UPDATE+RETURNING increments the counter and returns the old value
    # in one statement — safe when the GUI and Flask API processes run concurrently.
    # The UPDATE and the PO INSERT share the same connection and commit together,
    # so a failed INSERT rolls back the counter increment and no gap occurs.
    prefix = conn.execute("SELECT value FROM settings WHERE key = 'po_prefix'").fetchone()
    row    = conn.execute(
        "UPDATE settings SET value = CAST(value AS INTEGER) + 1"
        " WHERE key = 'po_next_number' RETURNING CAST(value AS INTEGER) - 1",
    ).fetchone()
    number = int(row[0]) if row else 1
    return f"{prefix['value']}-{number:05d}"


def get_all(status=None, archived=False, supplier_search=None):
    """
    archived=False   → active POs (DRAFT, SENT, PARTIAL, and RECEIVED held open)
    archived=True    → archived POs (RECEIVED, CANCELLED, REVERSED, CLOSED)
    status=x         → filter by specific status; with archived=True, only
                       orders that are in the archive
    supplier_search  → case-insensitive substring match against supplier name
    """
    held = "(po.status = 'RECEIVED' AND po.held_open = 1)"
    with db_conn() as conn:
        if status:
            where  = ["po.status = ?"]
            params = [status]
            if archived:
                where.append(f"NOT {held}")
        elif archived:
            where  = ["po.status IN ('RECEIVED', 'CANCELLED', 'REVERSED', 'CLOSED')",
                      f"NOT {held}"]
            params = []
        else:
            where  = [f"(po.status IN ('DRAFT', 'SENT', 'PARTIAL') OR {held})"]
            params = []

        if supplier_search:
            where.append(f"{_SUPPLIER_NAME} LIKE ?")
            params.append(f"%{supplier_search}%")

        query = f"""
            SELECT po.*, {_SUPPLIER_NAME} AS supplier_name
            FROM purchase_orders po
            JOIN suppliers s ON po.supplier_id = s.id
            WHERE {' AND '.join(where)}
            ORDER BY po.created_at DESC
        """
        return conn.execute(query, params).fetchall()


def get_upcoming_deliveries(days=None):
    """Return open POs (DRAFT/SENT/PARTIAL) with a delivery_date within
    `days` (defaults to UPCOMING_TASKS_WINDOW_DAYS), including overdue ones.
    Ordered soonest-due first."""
    if days is None:
        from config.constants import UPCOMING_TASKS_WINDOW_DAYS
        days = UPCOMING_TASKS_WINDOW_DAYS
    with db_conn() as conn:
        query = f"""
            SELECT po.*, {_SUPPLIER_NAME} AS supplier_name
            FROM purchase_orders po
            JOIN suppliers s ON po.supplier_id = s.id
            WHERE po.status IN ('DRAFT', 'SENT', 'PARTIAL')
              AND po.delivery_date IS NOT NULL
              AND po.delivery_date <= date('now', '+' || ? || ' days')
            ORDER BY po.delivery_date ASC
        """
        return conn.execute(query, (days,)).fetchall()


def get_by_id(po_id):
    with db_conn() as conn:
        return conn.execute(f"""
            SELECT po.*, {_SUPPLIER_NAME} AS supplier_name
            FROM purchase_orders po
            JOIN suppliers s ON po.supplier_id = s.id
            WHERE po.id = ?
        """, (po_id,)).fetchone()


def create(supplier_id, delivery_date=None, notes='', created_by='', po_type='PO',
           vendor_name=''):
    with db_conn() as conn:
        po_number = _next_po_number(conn)
        conn.execute("""
            INSERT INTO purchase_orders
                (po_number, supplier_id, delivery_date, notes, created_by, po_type, vendor_name)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (po_number, supplier_id, delivery_date, notes, created_by, po_type,
              (vendor_name or '').strip()))
        conn.commit()
        return conn.execute("SELECT last_insert_rowid()").fetchone()[0]


def update_status(po_id, status):
    from models.audit_log import record_changes
    from database.audit_context import get_user
    with db_conn() as conn:
        old = conn.execute(
            "SELECT po_number, status FROM purchase_orders WHERE id=?", (po_id,)
        ).fetchone()
        conn.execute(
            "UPDATE purchase_orders SET status=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (status, po_id)
        )
        if old:
            record_changes(conn, 'purchase_order', old['po_number'],
                           {'status': old['status']}, {'status': status}, get_user())
        conn.commit()


def cancel(po_id):
    update_status(po_id, PO_STATUS_CANCELLED)


def reverse(po_id, reversed_by=''):
    """
    Reverse a RECEIVED or PARTIAL PO atomically and reopen it as an active order.
    - Reduces SOH for each received line
    - Records REVERSAL stock movements (the original RECEIPT rows stay in the ledger)
    - Clears everything the receipt put on the PO: line received quantities and
      weights, mobile counts, NOT SUPPLIED notes, supplier invoice number,
      charges, received date and use-by batches
    - Sets PO status back to SENT so it can be received again or cancelled

    All writes share one connection and commit together.  If any step fails
    the entire reversal rolls back, leaving stock and PO status unchanged.
    """
    from config.constants import MOVE_REVERSAL
    from database.audit_context import get_source, get_user
    from models.audit_log import record_changes
    import models.stock_on_hand as stock_on_hand

    with db_conn() as conn:
        po = conn.execute(
            f"SELECT po.*, {_SUPPLIER_NAME} AS supplier_name FROM purchase_orders po "
            "JOIN suppliers s ON po.supplier_id = s.id WHERE po.id = ?",
            (po_id,)
        ).fetchone()
        if not po:
            raise ValueError(f'PO {po_id} not found')
        if po['status'] not in ('RECEIVED', 'PARTIAL'):
            raise ValueError('Only RECEIVED or PARTIAL POs can be reversed')

        lines = conn.execute(
            "SELECT * FROM po_lines WHERE po_id = ?", (po_id,)
        ).fetchall()

        src = get_source()
        for line in lines:
            received_units = as_qty(line['received_units'])
            if received_units <= 0:
                continue
            qty = -received_units
            conn.execute("""
                INSERT INTO stock_on_hand (barcode, quantity)
                VALUES (?, ?)
                ON CONFLICT(barcode) DO UPDATE SET
                    quantity = quantity + excluded.quantity,
                    last_updated = CURRENT_TIMESTAMP
            """, (line['barcode'], qty))
            conn.execute("""
                INSERT INTO stock_movements
                    (barcode, movement_type, quantity, reference, notes, created_by, source)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                line['barcode'], MOVE_REVERSAL, qty,
                po['po_number'],
                f"Reversal of {po['po_number']} — {line['description']}",
                reversed_by, src,
            ))
            stock_on_hand.clamp_negative_soh(
                conn, line['barcode'], reference=po['po_number'], created_by=reversed_by)

        # Keep the batch history: mark still-open batches REVERSED (drops them from
        # the expiry alerts) rather than deleting, and leave already-handled ones alone.
        conn.execute(
            "UPDATE product_batches SET resolved = 1, resolved_at = CURRENT_TIMESTAMP,"
            " outcome = 'REVERSED' WHERE resolved = 0 AND po_line_id IN "
            "(SELECT id FROM po_lines WHERE po_id = ?)", (po_id,)
        )
        conn.execute(
            "UPDATE po_lines SET received_qty=0, received_units=0, received_weight=0, "
            "counted_units=NULL, counted_use_by=NULL, "
            "notes=CASE WHEN notes LIKE 'NOT SUPPLIED:%' THEN NULL ELSE notes END "
            "WHERE po_id = ?", (po_id,)
        )
        conn.execute("DELETE FROM po_charges WHERE po_id = ?", (po_id,))
        conn.execute(
            "UPDATE purchase_orders SET status='SENT', received_at=NULL, "
            "supplier_invoice_number='', updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (po_id,)
        )
        record_changes(conn, 'purchase_order', po['po_number'],
                       {'status': po['status']}, {'status': 'SENT'},
                       reversed_by or get_user())
        conn.commit()


def get_with_supplier(po_id):
    """Return the PO row joined with supplier name as a dict, or None."""
    with db_conn() as conn:
        row = conn.execute(
            f"SELECT po.*, {_SUPPLIER_NAME} AS supplier_name "
            "FROM purchase_orders po "
            "JOIN suppliers s ON s.id = po.supplier_id "
            "WHERE po.id=?",
            (po_id,)
        ).fetchone()
        return dict(row) if row else None


def get_by_po_number(po_number):
    """Return the PO joined with supplier name, looked up by po_number (case-insensitive)."""
    with db_conn() as conn:
        row = conn.execute(
            f"SELECT po.*, {_SUPPLIER_NAME} AS supplier_name "
            "FROM purchase_orders po "
            "JOIN suppliers s ON s.id = po.supplier_id "
            "WHERE UPPER(po.po_number) = UPPER(?)",
            (po_number.strip(),)
        ).fetchone()
        return dict(row) if row else None


def get_receivable():
    """Return SENT and PARTIAL POs with product line counts — for the mobile receive app."""
    with db_conn() as conn:
        rows = conn.execute(f"""
            SELECT po.id, po.po_number, po.status, po.delivery_date,
                   po.created_at, po.notes, {_SUPPLIER_NAME} AS supplier_name,
                   COUNT(pl.id) FILTER (WHERE pl.is_note = 0 OR pl.is_note IS NULL)
                       AS line_count
            FROM purchase_orders po
            JOIN suppliers s ON s.id = po.supplier_id
            LEFT JOIN po_lines pl ON pl.po_id = po.id
            WHERE po.status IN ('SENT', 'PARTIAL')
            GROUP BY po.id
            ORDER BY po.created_at DESC
        """).fetchall()
        return [dict(r) for r in rows]


def close_held(po_id):
    """Move a received order that was held open to the archive."""
    from models.audit_log import record_changes
    from database.audit_context import get_user
    with db_conn() as conn:
        row = conn.execute(
            "SELECT po_number FROM purchase_orders"
            " WHERE id=? AND status='RECEIVED' AND held_open=1", (po_id,)
        ).fetchone()
        if not row:
            raise ValueError("Only a received order still on the Active tab can be closed")
        conn.execute(
            "UPDATE purchase_orders SET held_open=0, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (po_id,))
        record_changes(conn, 'purchase_order', row['po_number'],
                       {'held_open': 1}, {'held_open': 0}, get_user())
        conn.commit()


def close_force(po_id, unreceived_line_ids, reason):
    """Mark listed lines NOT SUPPLIED and set PO status to RECEIVED atomically."""
    with db_conn() as conn:
        note = f"NOT SUPPLIED: {reason}"
        for line_id in unreceived_line_ids:
            conn.execute("UPDATE po_lines SET notes=? WHERE id=?", (note, line_id))
        conn.execute(
            "UPDATE purchase_orders SET status='RECEIVED', "
            "received_at=CURRENT_TIMESTAMP WHERE id=?",
            (po_id,)
        )
        conn.commit()


def close_credit_atomic(po_id, po_number, line_receipts):
    """
    Close a Credit/Return PO atomically.
    line_receipts: list of dicts with line_id, barcode, return_cartons, qty_units.
    SOH is reduced by qty_units for each line; movements are RETURN type.
    """
    from database.audit_context import get_user, get_source
    import models.stock_on_hand as stock_on_hand
    who = get_user()
    src = get_source()
    with db_conn() as conn:
        for r in line_receipts:
            conn.execute(
                "UPDATE po_lines SET received_qty=?, received_units=? WHERE id=?",
                (r['return_cartons'], as_qty(r['qty_units']), r['line_id'])
            )
            conn.execute("""
                INSERT INTO stock_on_hand (barcode, quantity)
                VALUES (?, ?)
                ON CONFLICT(barcode) DO UPDATE SET
                    quantity = quantity + excluded.quantity,
                    last_updated = CURRENT_TIMESTAMP
            """, (r['barcode'], -r['qty_units']))
            conn.execute("""
                INSERT INTO stock_movements
                    (barcode, movement_type, quantity, reference, notes, created_by, source)
                VALUES (?, 'RETURN', ?, ?, '', ?, ?)
            """, (r['barcode'], -r['qty_units'], po_number, who, src))
            stock_on_hand.clamp_negative_soh(
                conn, r['barcode'], reference=po_number, created_by=who)
        conn.execute(
            "UPDATE purchase_orders SET status='CLOSED', updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (po_id,)
        )
        conn.commit()


def _receive_lines(conn, po_number, line_receipts, who, src):
    """Book received lines into stock and cost prices on the caller's open
    transaction. Does not touch the order header and does not commit."""
    from config.constants import MOVE_RECEIPT, MOVE_REVALUE
    for r in line_receipts:
        fields = ["received_qty=?", "received_weight=?"]
        params = [r['new_received_qty'], r.get('new_received_weight', 0)]
        fields.append("received_units=ROUND(received_units+?, 3)")
        params.append(as_qty(r['qty_units']))
        if r['actual_cost'] is not None:
            fields.append("actual_cost=?")
            params.append(r['actual_cost'])
        if r['unit_cost'] is not None:
            fields.append("unit_cost=?")
            params.append(r['unit_cost'])
        fields.append("is_promo=?")
        params.append(1 if r['is_promo'] else 0)
        params.append(r['line_id'])
        conn.execute(
            f"UPDATE po_lines SET {', '.join(fields)} WHERE id=?", params
        )

        # Snapshot cost and pre-receipt on-hand qty before either changes,
        # so a REVALUE row can price the stock already on the shelf at the
        # old cost — not the units this receipt is bringing in.
        old_cost_row = conn.execute(
            "SELECT cost_price FROM products WHERE barcode=?", (r['barcode'],)
        ).fetchone()
        old_cost = old_cost_row['cost_price'] if old_cost_row else None
        pre_soh_row = conn.execute(
            "SELECT quantity FROM stock_on_hand WHERE barcode=?", (r['barcode'],)
        ).fetchone()
        pre_qty = pre_soh_row['quantity'] if pre_soh_row else 0.0

        conn.execute("""
            INSERT INTO stock_on_hand (barcode, quantity)
            VALUES (?, ?)
            ON CONFLICT(barcode) DO UPDATE SET
                quantity = quantity + excluded.quantity,
                last_updated = CURRENT_TIMESTAMP
        """, (r['barcode'], r['qty_units']))
        conn.execute("""
            INSERT INTO stock_movements
                (barcode, movement_type, quantity, reference, notes, created_by, source)
            VALUES (?, ?, ?, ?, '', ?, ?)
        """, (r['barcode'], MOVE_RECEIPT, r['qty_units'], po_number, who, src))

        if r.get('use_by_date'):
            conn.execute("""
                INSERT INTO product_batches
                    (barcode, po_line_id, received_date, use_by_date, qty_received)
                VALUES (?, ?, date('now'), ?, ?)
            """, (r['barcode'], r['line_id'], r['use_by_date'], r['qty_units']))

        if r['unit_cost'] and r['unit_cost'] > 0 and not r['is_promo']:
            if old_cost is not None and float(old_cost) != float(r['unit_cost']):
                value_delta = (float(r['unit_cost']) - float(old_cost)) * float(pre_qty)
                note = (
                    f"Cost changed ${old_cost:.2f} → ${r['unit_cost']:.2f}"
                    f"  |  {pre_qty:.0f} units on hand revalued"
                    f"  |  value {'+' if value_delta >= 0 else ''}{value_delta:.2f}"
                )
                conn.execute("""
                    INSERT INTO stock_movements
                        (barcode, movement_type, quantity, reference, notes,
                         created_by, source, old_cost, new_cost, value_delta)
                    VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, ?)
                """, (r['barcode'], MOVE_REVALUE, po_number, note, who, src,
                      old_cost, r['unit_cost'], value_delta))
            conn.execute(
                "UPDATE products SET cost_price=?, updated_at=CURRENT_TIMESTAMP"
                " WHERE barcode=?",
                (r['unit_cost'], r['barcode'])
            )


def receive_atomic(po_id, po_number, line_receipts, final_status,
                   supplier_invoice_number='', charges=None):
    """
    Apply a full PO receipt in one atomic transaction.

    line_receipts is a list of dicts:
        line_id, barcode, new_received_qty, new_received_weight,
        actual_cost, unit_cost, is_promo,
        qty_units   (number of individual units being received, for SOH)
    new_received_qty is the carton-rounded running count; received_units is
    increased by qty_units inside the transaction, so it stays exact.

    charges is an optional list of dicts:
        description (non-empty str), tax_rate (0–100), amount_inc_tax,
        charge_type (one of config.constants.PO_CHARGE_TYPES; defaults to
        OTHER). amount_inc_tax must be >= 0 unless charge_type is ROUNDING,
        which may be negative to record a downward rounding adjustment.

    Raises ValueError for invalid charge data before any DB writes.
    Raises ValueError if the PO is not currently SENT/PARTIAL — checked
    inside this transaction (via BEGIN IMMEDIATE) rather than by the caller,
    so two concurrent receive attempts on the same PO (e.g. the desktop app
    and the mobile receive API both hitting the same SQLite file) can't both
    pass a stale pre-check and double-credit stock. The loser blocks on
    SQLite's write lock (existing "database is locked" retry handles that)
    and then correctly sees the winner's already-applied status.
    Raises on any other error; the caller must not catch silently.
    """
    if charges:
        _validate_charges(charges)

    from database.audit_context import get_user, get_source
    who = get_user()
    src = get_source()
    with db_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        po_row = conn.execute(
            "SELECT status FROM purchase_orders WHERE id=?", (po_id,)
        ).fetchone()
        if not po_row:
            raise ValueError(f"Purchase order {po_id} not found")
        if po_row['status'] not in (PO_STATUS_SENT, PO_STATUS_PARTIAL):
            raise ValueError(
                f"{po_number} cannot be received — status is "
                f"'{po_row['status']}' (expected {PO_STATUS_SENT} or {PO_STATUS_PARTIAL})"
            )

        _receive_lines(conn, po_number, line_receipts, who, src)

        conn.execute("UPDATE po_lines SET counted_units=NULL, counted_use_by=NULL WHERE po_id=?", (po_id,))
        conn.execute(
            "UPDATE purchase_orders SET status=?, supplier_invoice_number=?,"
            " updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (final_status, supplier_invoice_number, po_id)
        )
        if charges:
            conn.execute("DELETE FROM po_charges WHERE po_id=?", (po_id,))
            for c in charges:
                conn.execute(
                    "INSERT INTO po_charges (po_id, charge_type, description, tax_rate, amount_inc_tax)"
                    " VALUES (?,?,?,?,?)",
                    (po_id, c.get('charge_type') or PO_CHARGE_TYPE_OTHER,
                     c['description'].strip(),
                     float(c['tax_rate']),
                     float(c['amount_inc_tax']))
                )
        conn.commit()


def cleanup_old_pos():
    """
    Delete CANCELLED POs older than 24 hours (and their lines).
    Returns count of deleted POs.
    """
    cutoff = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn() as conn:
        conn.execute("""
            DELETE FROM po_lines
            WHERE po_id IN (
                SELECT id FROM purchase_orders
                WHERE status = 'CANCELLED'
                AND COALESCE(updated_at, created_at) < ?
            )
        """, (cutoff,))
        cursor = conn.execute("""
            DELETE FROM purchase_orders
            WHERE status = 'CANCELLED'
            AND COALESCE(updated_at, created_at) < ?
        """, (cutoff,))
        count = cursor.rowcount
        conn.commit()
        return count


def set_invoice_number(po_id: int, invoice_number: str) -> None:
    """Record the supplier invoice number without touching status or stock."""
    with db_conn() as conn:
        conn.execute(
            "UPDATE purchase_orders SET supplier_invoice_number=?,"
            " updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (invoice_number, po_id)
        )
        conn.commit()


def get_vendor_names():
    """Seller names previously typed on cash purchases, most recent first."""
    with db_conn() as conn:
        rows = conn.execute("""
            SELECT vendor_name FROM purchase_orders
            WHERE vendor_name <> ''
            GROUP BY vendor_name COLLATE NOCASE
            ORDER BY MAX(id) DESC
        """).fetchall()
        return [r['vendor_name'] for r in rows]
