"""Specialised read queries for products — supplier ordering, POS display, and SOH joins."""
from database.connection import db_conn
from models.search_rank import rank_order


def get_reorder_candidates(supplier_id) -> list:
    """
    Products linked to supplier_id whose SOH has fallen below their reorder
    point (the minimum) — stock exactly at the minimum is not yet a trigger.
    Returns list of dicts with barcode, description, reorder_point, reorder_max,
    cost_price, on_hand, pack_qty, pack_unit, supplier_sku.
    """
    with db_conn() as conn:
        rows = conn.execute("""
            SELECT p.barcode, p.description, COALESCE(sn.min_qty, p.reorder_point) AS reorder_point,
                   COALESCE(sn.max_qty, p.reorder_max, 0) AS reorder_max,
                   p.cost_price, COALESCE(s.quantity, 0) AS on_hand,
                   COALESCE(p.pack_qty, 1) AS pack_qty,
                   COALESCE(p.pack_unit, 'EA') AS pack_unit,
                   p.supplier_sku
            FROM products p
            LEFT JOIN stock_on_hand s ON p.barcode = s.barcode
            LEFT JOIN season_now sn ON sn.barcode = p.barcode
            WHERE p.supplier_id = ?
              AND p.active = 1
              AND COALESCE(s.quantity, 0) < COALESCE(sn.min_qty, p.reorder_point)
              AND COALESCE(sn.min_qty, p.reorder_point) > 0
            ORDER BY p.description
        """, (supplier_id,)).fetchall()
        return [dict(r) for r in rows]


def get_auto_reorder_items(supplier_id) -> list:
    """Products flagged auto_reorder = 1 for this supplier."""
    with db_conn() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT p.barcode, p.description, COALESCE(sn.min_qty, p.reorder_point) AS reorder_point,
                   COALESCE(sn.max_qty, p.reorder_max, 0) AS reorder_max,
                   p.cost_price, COALESCE(s.quantity, 0) AS on_hand,
                   COALESCE(p.pack_qty, 1) AS pack_qty,
                   COALESCE(p.pack_unit, 'EA') AS pack_unit,
                   p.supplier_sku
            FROM products p
            LEFT JOIN stock_on_hand s ON p.barcode = s.barcode
            LEFT JOIN season_now sn ON sn.barcode = p.barcode
            WHERE p.supplier_id = ? AND p.auto_reorder = 1 AND p.active = 1
            ORDER BY p.description
        """, (supplier_id,)).fetchall()]


def get_items_for_supplier(supplier_id=None, search_term='') -> list:
    """
    Return active products for the item lookup dialog.
    If supplier_id is given, return all products linked to that supplier via
    product_suppliers (not just those whose default supplier matches).
    Rows include: supplier_name, barcode, description, pack_qty, pack_unit,
    cost_price, supplier_sku.

    search_term uses the same multi-word search as the main Products window
    (models.product.search): split into words, every word must appear
    somewhere in description, barcode, brand, department, supplier, PLU, or
    supplier SKU — e.g. "oasis dip" finds "OASIS BEETROOT DIP".
    """
    words = [w.strip() for w in search_term.strip().split() if w.strip()]
    word_clauses = []
    params = []
    for word in words:
        like = f"%{word}%"
        word_clauses.append(
            "(p.description LIKE ? OR p.barcode LIKE ? OR p.brand LIKE ? OR "
            "d.name LIKE ? OR s.name LIKE ? OR p.plu LIKE ? OR {sku} LIKE ?)"
        )
        params.extend([like, like, like, like, like, like, like])
    search_where = (" AND " + " AND ".join(word_clauses)) if word_clauses else ""
    rank_sql, rank_params = rank_order(words)
    params.extend(rank_params)

    with db_conn() as conn:
        if supplier_id:
            sku_expr = "COALESCE(ps.supplier_sku, p.supplier_sku, '')"
            where = search_where.format(sku=sku_expr)
            return conn.execute(f"""
                SELECT COALESCE(s.name, '') AS supplier_name,
                       p.barcode, p.description,
                       COALESCE(ps.pack_qty, p.pack_qty, 1) AS pack_qty,
                       COALESCE(ps.pack_unit, p.pack_unit, 'EA') AS pack_unit,
                       COALESCE(p.cost_price, 0.0) AS cost_price,
                       {sku_expr} AS supplier_sku
                FROM products p
                JOIN product_suppliers ps ON p.barcode = ps.barcode AND ps.supplier_id = ?
                JOIN suppliers s ON s.id = ?
                LEFT JOIN departments d ON d.id = p.department_id
                WHERE p.active = 1{where}
                ORDER BY {rank_sql}, p.description ASC
            """, [supplier_id, supplier_id, *params]).fetchall()
        else:
            sku_expr = "COALESCE(p.supplier_sku, '')"
            where = search_where.format(sku=sku_expr)
            return conn.execute(f"""
                SELECT COALESCE(s.name, '') AS supplier_name,
                       p.barcode, p.description,
                       COALESCE(p.pack_qty, 1) AS pack_qty,
                       COALESCE(p.pack_unit, 'EA') AS pack_unit,
                       COALESCE(p.cost_price, 0.0) AS cost_price,
                       {sku_expr} AS supplier_sku
                FROM products p
                LEFT JOIN suppliers s ON p.supplier_id = s.id
                LEFT JOIN departments d ON d.id = p.department_id
                WHERE p.active = 1{where}
                ORDER BY {rank_sql}, supplier_name ASC, p.description ASC
            """, params).fetchall()


def get_order_prep_items(supplier_id) -> list:
    """
    Active products linked to supplier_id and flagged order_prep_include, for
    market order preparation (the mobile Order Prep screen). Staff opt products
    in via the product list in BackOfficePro — typically the Fresh department's
    fruit & veg. Unlike get_reorder_candidates, this returns every opted-in
    product regardless of current stock — the phone app lets the user re-count
    on-hand qty on the spot and recomputes what's needed from that, rather than
    trusting the desktop's last-synced SOH figure.
    Returns list of dicts with barcode, description, unit, reorder_point,
    reorder_max, cost_price, on_hand, pack_qty, pack_unit.
    """
    with db_conn() as conn:
        rows = conn.execute("""
            SELECT p.barcode, p.description, p.unit,
                   COALESCE(sn.min_qty, p.reorder_point) AS reorder_point, COALESCE(sn.max_qty, p.reorder_max, 0) AS reorder_max,
                   COALESCE(p.cost_price, 0.0) AS cost_price,
                   COALESCE(soh.quantity, 0) AS on_hand,
                   COALESCE(ps.pack_qty, p.pack_qty, 1) AS pack_qty,
                   COALESCE(ps.pack_unit, p.pack_unit, 'EA') AS pack_unit
            FROM products p
            JOIN product_suppliers ps ON p.barcode = ps.barcode AND ps.supplier_id = ?
            LEFT JOIN stock_on_hand soh ON p.barcode = soh.barcode
            LEFT JOIN season_now sn ON sn.barcode = p.barcode
            WHERE p.active = 1 AND p.order_prep_include = 1
            ORDER BY p.description
        """, (supplier_id,)).fetchall()
        return [dict(r) for r in rows]


def get_milk_products(supplier_id) -> list:
    """
    Products in the DAIRY department / MILK group for a given supplier.
    Returns list of dicts with barcode, description, cost_price, pack_qty,
    pack_unit, on_hand, supplier_sku, reorder_point.
    """
    with db_conn() as conn:
        rows = conn.execute("""
            SELECT p.barcode, p.description,
                   COALESCE(p.cost_price, 0)   AS cost_price,
                   COALESCE(p.pack_qty, 1)     AS pack_qty,
                   COALESCE(p.pack_unit, 'EA') AS pack_unit,
                   COALESCE(soh.quantity, 0)   AS on_hand,
                   p.supplier_sku,
                   COALESCE(sn.min_qty, p.reorder_point, 0) AS reorder_point
            FROM products p
            JOIN product_groups  pg  ON p.group_id       = pg.id
            JOIN departments     d   ON pg.department_id = d.id
            LEFT JOIN stock_on_hand soh ON p.barcode     = soh.barcode
            LEFT JOIN season_now sn ON sn.barcode = p.barcode
            WHERE p.supplier_id = ?
              AND p.active = 1
              AND UPPER(d.name)  = 'DAIRY'
              AND UPPER(pg.name) = 'MILK'
            ORDER BY p.description
        """, (supplier_id,)).fetchall()
        return [dict(r) for r in rows]


def get_sku(barcode) -> str | None:
    """Return the sku field for a product, or None if not found."""
    with db_conn() as conn:
        row = conn.execute(
            "SELECT sku FROM products WHERE barcode=?", (barcode,)
        ).fetchone()
        return row['sku'] if row and row['sku'] else None


def get_with_soh(barcode) -> dict | None:
    """Product with SOH quantity for POS. Returns dict or None. Product must be active."""
    with db_conn() as conn:
        row = conn.execute("""
            SELECT p.barcode, p.plu, p.description, p.sell_price, p.cost_price,
                   p.tax_rate, p.unit, p.brand, d.name AS dept_name,
                   p.group_id, g.name AS group_name,
                   COALESCE(soh.quantity, 0) AS soh_qty
            FROM products p
            LEFT JOIN departments d     ON p.department_id = d.id
            LEFT JOIN product_groups g  ON p.group_id = g.id
            LEFT JOIN stock_on_hand soh ON soh.barcode = p.barcode
            WHERE p.barcode = ? AND p.active = 1
        """, (barcode,)).fetchone()
        return dict(row) if row else None


def get_all_for_pos(limit=200, offset=0) -> list:
    """Minimal product fields for POS cache sync (barcode, plu, description, price, etc.)."""
    with db_conn() as conn:
        rows = conn.execute("""
            SELECT p.barcode, p.plu, p.description, p.brand, p.unit,
                   p.sell_price, p.tax_rate, d.name AS dept_name,
                   g.name AS group_name
            FROM products p
            LEFT JOIN departments d    ON p.department_id = d.id
            LEFT JOIN product_groups g ON p.group_id = g.id
            WHERE p.active = 1
            ORDER BY p.description
            LIMIT ? OFFSET ?
        """, (int(limit), int(offset))).fetchall()
        return [dict(r) for r in rows]
