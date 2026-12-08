from database.connection import db_conn


def get_by_barcode(barcode):
    """All supplier links for a product, default first."""
    with db_conn() as conn:
        return conn.execute("""
            SELECT ps.supplier_id, s.name AS supplier_name, ps.is_default,
                   COALESCE(ps.supplier_sku, '') AS supplier_sku,
                   COALESCE(ps.pack_qty, 1)      AS pack_qty,
                   COALESCE(ps.pack_unit, 'EA')  AS pack_unit,
                   ps.buy_unit
            FROM product_suppliers ps
            JOIN suppliers s ON ps.supplier_id = s.id
            WHERE ps.barcode = ?
            ORDER BY ps.is_default DESC, s.name
        """, (barcode,)).fetchall()


def get_map_for_barcodes(barcodes, supplier_id):
    """{barcode: {supplier_sku, pack_qty, pack_unit}} for one specific
    supplier — used so a PO shows the SKU/pack size that supplier actually
    uses, not whichever supplier happens to be the product's default.
    Barcodes with no explicit link to this supplier are simply absent from
    the returned map; callers should fall back to the product's own
    defaults in that case."""
    if not barcodes:
        return {}
    with db_conn() as conn:
        placeholders = ','.join('?' * len(barcodes))
        rows = conn.execute(f"""
            SELECT barcode, COALESCE(supplier_sku, '') AS supplier_sku,
                   COALESCE(pack_qty, 1)      AS pack_qty,
                   COALESCE(pack_unit, 'EA')  AS pack_unit,
                   buy_unit
            FROM product_suppliers
            WHERE supplier_id = ? AND barcode IN ({placeholders})
        """, (supplier_id, *barcodes)).fetchall()
        return {r['barcode']: dict(r) for r in rows}


def get_for_barcode_and_supplier(barcode, supplier_id):
    """Single-row version of get_map_for_barcodes — None if this product has
    no explicit link to that supplier."""
    result = get_map_for_barcodes([barcode], supplier_id)
    return result.get(barcode)


def get_by_supplier(supplier_id, default_only=True):
    """All active products linked to a supplier."""
    with db_conn() as conn:
        sql = """
            SELECT p.*
            FROM products p
            JOIN product_suppliers ps ON ps.barcode = p.barcode
            WHERE ps.supplier_id = ? AND p.active = 1
        """
        if default_only:
            sql += " AND ps.is_default = 1"
        sql += " ORDER BY p.description"
        return conn.execute(sql, (supplier_id,)).fetchall()


def save_for_barcode(barcode, supplier_rows):
    """
    Replace all supplier links for a product in one transaction.
    supplier_rows: list of {supplier_id, is_default, supplier_sku, pack_qty, pack_unit}
    Also keeps products.supplier_id in sync with the default.
    """
    with db_conn() as conn:
        conn.execute("DELETE FROM product_suppliers WHERE barcode = ?", (barcode,))
        default_id = None
        for row in supplier_rows:
            is_def = 1 if row['is_default'] else 0
            conn.execute(
                """INSERT INTO product_suppliers
                       (barcode, supplier_id, is_default, supplier_sku, pack_qty, pack_unit,
                        buy_unit)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (barcode, row['supplier_id'], is_def,
                 row.get('supplier_sku', '') or '',
                 row.get('pack_qty', 1) or 1,
                 row.get('pack_unit', 'EA') or 'EA',
                 row.get('buy_unit') or 'Carton')
            )
            if row['is_default']:
                default_id = row['supplier_id']
        conn.execute(
            "UPDATE products SET supplier_id = ? WHERE barcode = ?",
            (default_id, barcode)
        )
        conn.commit()
