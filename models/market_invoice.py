"""Wholesale market invoices entered on the phone."""
from database.connection import db_conn
from config.constants import CASH_SUPPLIER_CODE, PO_STATUS_SENT, PO_STATUS_RECEIVED
import models.audit_log as audit_log
import models.purchase_order as po_model


class DuplicateInvoice(ValueError):
    """The same seller's invoice number has already been entered."""


def get_reference_data() -> dict:
    """Everything the phone needs to enter invoices with no signal."""
    with db_conn() as conn:
        sellers = conn.execute("""
            SELECT id, code, name FROM suppliers
            WHERE active = 1 AND (trades_at_market = 1 OR code = ?)
            ORDER BY (code = ?), name COLLATE NOCASE
        """, (CASH_SUPPLIER_CODE, CASH_SUPPLIER_CODE)).fetchall()
        products = conn.execute("""
            SELECT p.barcode, p.plu, p.description, p.unit, p.sell_price, p.cost_price,
                   p.tax_rate, p.order_prep_include, p.carton_sku, p.pack_qty,
                   last.carton_size AS last_size, last.carton_price AS last_price,
                   last.buy_unit AS last_buy_unit, def.buy_unit AS default_buy_unit
            FROM products p
            LEFT JOIN product_suppliers def ON def.barcode = p.barcode AND def.is_default = 1
            LEFT JOIN (
                SELECT barcode, carton_size, carton_price, buy_unit FROM market_invoice_lines
                WHERE id IN (SELECT MAX(id) FROM market_invoice_lines GROUP BY barcode)
            ) last ON last.barcode = p.barcode
            WHERE p.active = 1
            ORDER BY p.description COLLATE NOCASE
        """).fetchall()
        return {'sellers': [dict(r) for r in sellers], 'products': [dict(r) for r in products]}


def get_products(barcodes) -> dict:
    """{barcode: row} for active products."""
    if not barcodes:
        return {}
    marks = ",".join("?" * len(barcodes))
    with db_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM products WHERE active=1 AND barcode IN ({marks})", list(barcodes)
        ).fetchall()
        return {r['barcode']: dict(r) for r in rows}


def get_by_client_ref(client_ref) -> dict | None:
    with db_conn() as conn:
        return _by_client_ref(conn, client_ref)


def _by_client_ref(conn, client_ref):
    row = conn.execute("""
        SELECT m.*, po.po_number FROM market_invoices m
        JOIN purchase_orders po ON po.id = m.po_id
        WHERE m.client_ref = ?
    """, (client_ref,)).fetchone()
    return dict(row) if row else None


def record(invoice: dict, lines: list, charges: list) -> dict:
    """Book one invoice: a received order under the seller, stock in, cost and
    sell prices updated, all in one transaction.

    Returns {'po_number', 'already_recorded'}. Raises DuplicateInvoice.
    """
    from database.audit_context import get_user, get_source
    who, src = get_user(), get_source()
    if charges:
        po_model._validate_charges(charges)

    with db_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = _by_client_ref(conn, invoice['client_ref'])
        if existing:
            conn.rollback()
            return {'po_number': existing['po_number'], 'already_recorded': True}

        if invoice['invoice_number']:
            clash = conn.execute("""
                SELECT po_number FROM purchase_orders
                WHERE supplier_id = ? AND vendor_name = ? COLLATE NOCASE
                  AND supplier_invoice_number = ? COLLATE NOCASE
                  AND status NOT IN ('CANCELLED', 'REVERSED')
            """, (invoice['supplier_id'], invoice['vendor_name'],
                  invoice['invoice_number'])).fetchone()
            if clash:
                conn.rollback()
                raise DuplicateInvoice(
                    f"Invoice {invoice['invoice_number']} from this seller is already "
                    f"on {clash['po_number']}")

        po_number = po_model._next_po_number(conn)
        notes = "Entered on phone at the market"
        if invoice['mismatch_reason']:
            notes += (f"\nTotals differ: invoice ${invoice['invoice_total']:.2f}, entered "
                      f"${invoice['entered_total']:.2f} — {invoice['mismatch_reason']}")
        po_id = conn.execute("""
            INSERT INTO purchase_orders
                (po_number, supplier_id, status, po_type, notes, created_by, vendor_name,
                 supplier_invoice_number, sent_at)
            VALUES (?, ?, ?, 'PO', ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """, (po_number, invoice['supplier_id'], PO_STATUS_SENT, notes, who,
              invoice['vendor_name'], invoice['invoice_number'])).lastrowid

        invoice_id = conn.execute("""
            INSERT INTO market_invoices
                (client_ref, po_id, supplier_id, vendor_name, invoice_number,
                 invoice_total, entered_total, mismatch_reason)
            VALUES (:client_ref, :po_id, :supplier_id, :vendor_name, :invoice_number,
                    :invoice_total, :entered_total, :mismatch_reason)
        """, {**invoice, 'po_id': po_id}).lastrowid

        is_cash = bool(conn.execute(
            "SELECT 1 FROM suppliers WHERE id=? AND code=?",
            (invoice['supplier_id'], CASH_SUPPLIER_CODE)).fetchone())

        for line in lines:
            _record_line(conn, po_id, po_number, invoice_id, line,
                         None if is_cash else invoice['supplier_id'], who, src)

        for c in charges:
            conn.execute(
                "INSERT INTO po_charges (po_id, charge_type, description, tax_rate, amount_inc_tax)"
                " VALUES (?,?,?,?,?)",
                (po_id, c['charge_type'], c['description'], c['tax_rate'], c['amount_inc_tax']))

        conn.execute(
            "UPDATE purchase_orders SET status=?, held_open=1, received_at=CURRENT_TIMESTAMP,"
            " updated_at=CURRENT_TIMESTAMP WHERE id=?", (PO_STATUS_RECEIVED, po_id))
        conn.commit()
        return {'po_number': po_number, 'already_recorded': False}


def _record_line(conn, po_id, po_number, invoice_id, line, link_supplier_id, who, src):
    barcode = line['barcode']
    old = None
    if barcode:
        old = conn.execute(
            "SELECT cost_price, sell_price, variable_weight FROM products WHERE barcode=?",
            (barcode,)).fetchone()

    new_sell = line['new_sell']
    if old is None or new_sell is None or round(float(old['sell_price'] or 0), 2) == new_sell:
        new_sell = None

    conn.execute("""
        INSERT INTO market_invoice_lines
            (invoice_id, barcode, description, cartons, carton_size, basis, carton_price,
             unit_cost, old_cost, old_sell, new_sell, buy_unit)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (invoice_id, barcode, line['description'], line['cartons'], line['carton_size'],
          line['basis'], line['carton_price'], line['unit_cost'],
          old['cost_price'] if old else None, old['sell_price'] if old else None, new_sell,
          line['buy_unit'] or 'Carton'))

    if old is None:
        # Not a product yet: keep it visible on the order; no stock until linked.
        text = (f"NOT YET A PRODUCT: {line['description']} — {line['cartons']:g} × "
                f"{line['carton_size']:g} {line['basis']} @ ${line['carton_price']:.2f}")
        conn.execute("""
            INSERT INTO po_lines (po_id, barcode, description, ordered_qty, unit_cost, pack_qty, is_note)
            VALUES (?, NULL, ?, 0, 0, 1, 1)
        """, (po_id, text))
        return

    units = round(line['cartons'] * line['carton_size'], 3)
    line_id = conn.execute("""
        INSERT INTO po_lines
            (po_id, barcode, description, ordered_qty, unit_cost, pack_qty, buy_unit)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (po_id, barcode, line['description'], line['cartons'], line['unit_cost'],
          line['carton_size'], line['buy_unit'] or 'Carton')).lastrowid
    po_model._receive_lines(conn, po_number, [{
        'line_id': line_id, 'barcode': barcode, 'new_received_qty': line['cartons'],
        # Weighed products are valued from the weight column.
        'new_received_weight': units if old['variable_weight'] else 0,
        'actual_cost': line['unit_cost'], 'unit_cost': line['unit_cost'],
        'is_promo': False, 'qty_units': units,
    }], who, src)

    if new_sell is not None:
        conn.execute(
            "UPDATE products SET sell_price=?, updated_at=CURRENT_TIMESTAMP WHERE barcode=?",
            (new_sell, barcode))
        audit_log.record_changes(conn, 'product', barcode,
                                 {'sell_price': old['sell_price']}, {'sell_price': new_sell}, who)

    if link_supplier_id:
        # Remember who it came from; the product's default supplier is untouched.
        # An older phone app sends no buy_unit: leave the supplier's as it is.
        keep = "" if line['buy_unit'] is None else ", buy_unit=excluded.buy_unit"
        conn.execute(f"""
            INSERT INTO product_suppliers
                (barcode, supplier_id, is_default, pack_qty, pack_unit, buy_unit)
            VALUES (?, ?, 0, ?, ?, ?)
            ON CONFLICT(barcode, supplier_id)
            DO UPDATE SET pack_qty=excluded.pack_qty{keep}
        """, (barcode, link_supplier_id, line['carton_size'], line['basis'],
              line['buy_unit'] or 'Carton'))


def get_price_changes(client_refs: list) -> list:
    """Net sell price change per product across the given invoices: the price
    before the first change and the price after the last. Unchanged are left out."""
    marks = ",".join("?" * len(client_refs))
    with db_conn() as conn:
        rows = conn.execute(f"""
            SELECT l.barcode, l.basis, l.old_sell, l.new_sell, p.plu, p.description
            FROM market_invoice_lines l
            JOIN market_invoices m ON m.id = l.invoice_id
            JOIN products p ON p.barcode = l.barcode
            WHERE m.client_ref IN ({marks}) AND l.new_sell IS NOT NULL
            ORDER BY l.id
        """, list(client_refs)).fetchall()
    changes = {}
    for r in rows:
        entry = changes.setdefault(r['barcode'], {
            'barcode': r['barcode'], 'plu': r['plu'] or '', 'description': r['description'],
            'basis': r['basis'], 'was': r['old_sell']})
        entry['now'] = r['new_sell']
    return sorted((c for c in changes.values() if round(c['was'] or 0, 2) != c['now']),
                  key=lambda c: c['description'].lower())
