from models.product_plu import check_plu_free, move_plu_mapping
from database.connection import db_conn
from models.search_rank import rank_order


def get_all(active_only=True, include_nonzero_inactive=False):
    with db_conn() as conn:
        if active_only and include_nonzero_inactive:
            query = """
                SELECT p.*, d.name as dept_name, s.name as supplier_name,
                       g.name as group_name, g.id as group_id_val
                FROM products p
                LEFT JOIN departments d    ON p.department_id = d.id
                LEFT JOIN suppliers s      ON p.supplier_id   = s.id
                LEFT JOIN product_groups g ON p.group_id      = g.id
                LEFT JOIN stock_on_hand soh ON soh.barcode    = p.barcode
                WHERE p.active = 1
                   OR (p.active = 0 AND COALESCE(soh.quantity, 0) != 0)
                ORDER BY p.active DESC, p.description
            """
        elif active_only:
            query = """
                SELECT p.*, d.name as dept_name, s.name as supplier_name,
                       g.name as group_name, g.id as group_id_val
                FROM products p
                LEFT JOIN departments d    ON p.department_id = d.id
                LEFT JOIN suppliers s      ON p.supplier_id   = s.id
                LEFT JOIN product_groups g ON p.group_id      = g.id
                WHERE p.active = 1
                ORDER BY p.description
            """
        else:
            query = """
                SELECT p.*, d.name as dept_name, s.name as supplier_name,
                       g.name as group_name, g.id as group_id_val
                FROM products p
                LEFT JOIN departments d    ON p.department_id = d.id
                LEFT JOIN suppliers s      ON p.supplier_id   = s.id
                LEFT JOIN product_groups g ON p.group_id      = g.id
                ORDER BY p.active DESC, p.description
            """
        return conn.execute(query).fetchall()


def get_by_barcode(barcode):
    with db_conn() as conn:
        return conn.execute("""
            SELECT p.*, p.plu, d.name as dept_name, s.name as supplier_name,
                   g.name as group_name, g.id as group_id_val
            FROM products p
            LEFT JOIN departments d    ON p.department_id = d.id
            LEFT JOIN suppliers s      ON p.supplier_id   = s.id
            LEFT JOIN product_groups g ON p.group_id      = g.id
            WHERE p.barcode = COALESCE(
                (SELECT master_barcode FROM barcode_aliases WHERE alias_barcode = ?),
                ?
            )
        """, (barcode, barcode)).fetchone()


def get_by_barcodes(barcodes):
    """Return {barcode: row} for a list of barcodes in a single query."""
    if not barcodes:
        return {}
    with db_conn() as conn:
        placeholders = ','.join('?' * len(barcodes))
        rows = conn.execute(f"""
            SELECT p.*, d.name as dept_name, s.name as supplier_name,
                   g.name as group_name, g.id as group_id_val
            FROM products p
            LEFT JOIN departments d    ON p.department_id = d.id
            LEFT JOIN suppliers s      ON p.supplier_id   = s.id
            LEFT JOIN product_groups g ON p.group_id      = g.id
            WHERE p.barcode IN ({placeholders})
        """, barcodes).fetchall()
        return {r['barcode']: r for r in rows}


def search(term, active_only=True, limit=None, offset=0):
    """
    Multi-word search: splits term into words and requires ALL words
    to appear somewhere in description, barcode, brand, department, supplier,
    supplier SKU, or PLU.
    e.g. "oasis dip" finds "OASIS BEETROOT DIP" and "OASIS GARLIC DIP"

    Optional limit/offset for paginated callers (e.g. the REST API).
    """
    words = [w.strip() for w in term.strip().split() if w.strip()]
    if not words:
        return []

    active_clause = "AND p.active = 1" if active_only else ""

    word_clauses = []
    params = []
    for word in words:
        like = f"%{word}%"
        word_clauses.append(
            "(p.description LIKE ? OR p.barcode LIKE ? OR p.brand LIKE ? OR "
            "d.name LIKE ? OR s.name LIKE ? OR p.plu LIKE ? OR p.supplier_sku LIKE ?)"
        )
        params.extend([like, like, like, like, like, like, like])

    where = " AND ".join(word_clauses)
    rank_sql, rank_params = rank_order(words)
    params.extend(rank_params)
    limit_clause = "LIMIT ? OFFSET ?" if limit is not None else ""
    if limit is not None:
        params.extend([int(limit), int(offset)])

    with db_conn() as conn:
        return conn.execute(f"""
            SELECT p.*, p.plu, d.name as dept_name, s.name as supplier_name,
                   g.name as group_name, g.id as group_id_val
            FROM products p
            LEFT JOIN departments d    ON p.department_id = d.id
            LEFT JOIN suppliers s      ON p.supplier_id   = s.id
            LEFT JOIN product_groups g ON p.group_id      = g.id
            WHERE {where}
            {active_clause}
            ORDER BY p.active DESC, {rank_sql}, p.description
            {limit_clause}
        """, params).fetchall()


def create(barcode, description, department_id, supplier_id=None, unit='ea',
        sell_price=0, cost_price=0, tax_rate=0, reorder_point=0,
        reorder_max=0, variable_weight=0, expected=1, brand='',
        plu='', supplier_sku='', base_sku='', pack_qty=1, pack_unit='ea', group_id=None,
        carton_sku=''):
    with db_conn() as conn:
        plu = check_plu_free(conn, plu, barcode)
        conn.execute("""
            INSERT INTO products
                (barcode, description, brand, plu, base_sku, supplier_sku, pack_qty, pack_unit,
                 group_id, department_id, supplier_id, unit,
                 sell_price, cost_price, tax_rate, reorder_point, reorder_max,
                 variable_weight, expected, carton_sku)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (barcode, description, brand, plu, base_sku, supplier_sku, pack_qty, pack_unit,
              group_id, department_id, supplier_id, unit,
              sell_price, cost_price, tax_rate, reorder_point, reorder_max,
              variable_weight, expected, carton_sku))
        move_plu_mapping(conn, barcode, None, plu)
        conn.commit()


def update(barcode, description, brand, plu, supplier_sku, pack_qty, pack_unit,
           group_id, department_id, supplier_id, unit,
           sell_price, cost_price, tax_rate, reorder_point, reorder_max=0,
           variable_weight=0, expected=1, active=1, auto_reorder=0, online_available=0,
           online_notes='', order_prep_include=0, carton_sku='',
           warehouse_order_include=0, tare_g=0, shelf_life_days=0,
           date_type='best_before', label_format_id=None, ingredients='',
           allergens='', country_of_origin=''):
    from models.audit_log import record_changes
    from database.audit_context import get_user
    with db_conn() as conn:
        old = conn.execute("SELECT * FROM products WHERE barcode=?", (barcode,)).fetchone()
        plu = check_plu_free(conn, plu, barcode)
        conn.execute("""
            UPDATE products
            SET description=?, brand=?, plu=?, supplier_sku=?, pack_qty=?, pack_unit=?,
                group_id=?, department_id=?, supplier_id=?, unit=?,
                sell_price=?, cost_price=?, tax_rate=?, reorder_point=?,
                reorder_max=?, variable_weight=?, expected=?, active=?, auto_reorder=?,
                online_available=?, online_notes=?, order_prep_include=?, carton_sku=?,
                warehouse_order_include=?, tare_g=?,
                shelf_life_days=?, date_type=?, label_format_id=?,
                ingredients=?, allergens=?, country_of_origin=?,
                updated_at=CURRENT_TIMESTAMP
            WHERE barcode=?
        """, (description, brand, plu, supplier_sku, pack_qty, pack_unit,
              group_id, department_id, supplier_id, unit, sell_price,
              cost_price, tax_rate, reorder_point, reorder_max,
              variable_weight, expected, active, auto_reorder, online_available,
              online_notes or None, order_prep_include, carton_sku,
              warehouse_order_include, tare_g, shelf_life_days, date_type,
              label_format_id, ingredients, allergens, country_of_origin, barcode))
        new = dict(description=description, brand=brand, plu=plu, supplier_sku=supplier_sku,
                   pack_qty=pack_qty, pack_unit=pack_unit, group_id=group_id,
                   department_id=department_id, supplier_id=supplier_id, unit=unit,
                   sell_price=sell_price, cost_price=cost_price, tax_rate=tax_rate,
                   reorder_point=reorder_point, reorder_max=reorder_max,
                   variable_weight=variable_weight, expected=expected,
                   active=active, auto_reorder=auto_reorder, online_available=online_available,
                   online_notes=online_notes, order_prep_include=order_prep_include,
                   carton_sku=carton_sku, warehouse_order_include=warehouse_order_include,
                   tare_g=tare_g, shelf_life_days=shelf_life_days,
                   date_type=date_type, label_format_id=label_format_id,
                   ingredients=ingredients, allergens=allergens,
                   country_of_origin=country_of_origin)
        record_changes(conn, 'product', barcode, dict(old) if old else {}, new, get_user())
        if old:
            move_plu_mapping(conn, barcode, old['plu'], plu)
        conn.commit()


def set_online_available(barcode: str, value: int) -> None:
    from models.audit_log import record_changes
    from database.audit_context import get_user
    with db_conn() as conn:
        old = conn.execute(
            "SELECT online_available FROM products WHERE barcode=?", (barcode,)
        ).fetchone()
        conn.execute(
            "UPDATE products SET online_available=?, updated_at=CURRENT_TIMESTAMP WHERE barcode=?",
            (value, barcode)
        )
        record_changes(conn, 'product', barcode,
                       {'online_available': old['online_available'] if old else None},
                       {'online_available': value}, get_user())
        conn.commit()


def set_order_prep_include(barcode: str, value: int) -> None:
    """Toggle whether a product appears on the mobile Order Prep app's list."""
    from models.audit_log import record_changes
    from database.audit_context import get_user
    with db_conn() as conn:
        old = conn.execute(
            "SELECT order_prep_include FROM products WHERE barcode=?", (barcode,)
        ).fetchone()
        conn.execute(
            "UPDATE products SET order_prep_include=?, updated_at=CURRENT_TIMESTAMP WHERE barcode=?",
            (value, barcode)
        )
        record_changes(conn, 'product', barcode,
                       {'order_prep_include': old['order_prep_include'] if old else None},
                       {'order_prep_include': value}, get_user())
        conn.commit()


def deactivate(barcode):
    from models.audit_log import record_changes
    from database.audit_context import get_user
    with db_conn() as conn:
        old = conn.execute("SELECT active FROM products WHERE barcode=?", (barcode,)).fetchone()
        conn.execute("UPDATE products SET active = 0 WHERE barcode = ?", (barcode,))
        record_changes(conn, 'product', barcode,
                       {'active': old['active']} if old else {},
                       {'active': 0}, get_user())
        conn.commit()


def update_sell_price(barcode, price):
    """Update the sell_price on a product, recording the change in the audit log."""
    from models.audit_log import record_changes
    from database.audit_context import get_user
    with db_conn() as conn:
        old = conn.execute("SELECT sell_price FROM products WHERE barcode=?", (barcode,)).fetchone()
        if not old or round(old['sell_price'] or 0, 4) == round(price, 4):
            return
        conn.execute(
            "UPDATE products SET sell_price=?, updated_at=CURRENT_TIMESTAMP WHERE barcode=?",
            (price, barcode))
        record_changes(conn, 'product', barcode,
                       {'sell_price': old['sell_price']}, {'sell_price': price}, get_user())
        conn.commit()


def update_cost_price(barcode, cost):
    """Update the cost_price on the product master record."""
    from models.audit_log import record_changes
    from database.audit_context import get_user
    with db_conn() as conn:
        old = conn.execute("SELECT cost_price FROM products WHERE barcode=?", (barcode,)).fetchone()
        conn.execute(
            "UPDATE products SET cost_price=?, updated_at=CURRENT_TIMESTAMP WHERE barcode=?",
            (cost, barcode)
        )
        record_changes(conn, 'product', barcode,
                       {'cost_price': old['cost_price'] if old else None},
                       {'cost_price': cost}, get_user())
        conn.commit()


def check_barcode_available(barcode):
    """Returns the description of the product using this barcode, or None if free."""
    with db_conn() as conn:
        row = conn.execute(
            "SELECT description FROM products WHERE barcode=?", (barcode,)
        ).fetchone()
        return row['description'] if row else None


def rename_barcode(old_bc, new_bc):
    """
    Rename a barcode across all referencing tables atomically.
    Raises ValueError if new_bc is already in use.
    Raises on DB error after rolling back.
    """
    import logging
    owner = check_barcode_available(new_bc)
    if owner is not None:
        raise ValueError(f"Barcode {new_bc!r} already belongs to: {owner}")

    with db_conn() as conn:
        conn.execute("PRAGMA defer_foreign_keys = ON")
        conn.execute("UPDATE products SET barcode=?, updated_at=CURRENT_TIMESTAMP WHERE barcode=?",
                     (new_bc, old_bc))
        conn.execute("UPDATE stock_movements SET barcode=? WHERE barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE stock_on_hand SET barcode=? WHERE barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE po_lines SET barcode=? WHERE barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE product_suppliers SET barcode=? WHERE barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE barcode_aliases SET master_barcode=? WHERE master_barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE barcode_aliases SET alias_barcode=? WHERE alias_barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE plu_barcode_map SET barcode=? WHERE barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE stocktake_counts SET barcode=? WHERE barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE bundle_eligible SET barcode=? WHERE barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE special_items SET barcode=? WHERE barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE season_levels SET barcode=? WHERE barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE kit_components SET parent_barcode=? WHERE parent_barcode=?", (new_bc, old_bc))
        conn.execute("UPDATE kit_components SET component_barcode=? WHERE component_barcode=?",
                     (new_bc, old_bc))
        conn.execute("UPDATE kit_builds SET parent_barcode=? WHERE parent_barcode=?", (new_bc, old_bc))
        conn.commit()


def barcode_exists(barcode: str) -> bool:
    """Return True if the barcode exists in the products table."""
    with db_conn() as conn:
        return conn.execute(
            "SELECT 1 FROM products WHERE barcode=?", (barcode,)
        ).fetchone() is not None


def get_all_with_stock() -> list:
    """All active products joined with dept, supplier, and stock on hand."""
    with db_conn() as conn:
        rows = conn.execute("""
            SELECT p.barcode, p.plu, p.description, p.brand,
                   d.name  AS dept_name,
                   s.name  AS supplier_name,
                   p.unit, p.sell_price, p.cost_price,
                   COALESCE(soh.quantity, 0) AS on_hand
            FROM products p
            LEFT JOIN departments   d   ON p.department_id = d.id
            LEFT JOIN suppliers     s   ON p.supplier_id   = s.id
            LEFT JOIN stock_on_hand soh ON soh.barcode     = p.barcode
            WHERE p.active = 1
        """).fetchall()
        return [dict(r) for r in rows]


def set_warehouse_order_include(barcode: str, value: int) -> None:
    """Toggle whether a product appears on the mobile Warehouse Order list."""
    from models.audit_log import record_changes
    from database.audit_context import get_user
    with db_conn() as conn:
        old = conn.execute(
            "SELECT warehouse_order_include FROM products WHERE barcode=?", (barcode,)
        ).fetchone()
        conn.execute(
            "UPDATE products SET warehouse_order_include=?, updated_at=CURRENT_TIMESTAMP WHERE barcode=?",
            (value, barcode)
        )
        record_changes(conn, 'product', barcode,
                       {'warehouse_order_include': old['warehouse_order_include'] if old else None},
                       {'warehouse_order_include': value}, get_user())
        conn.commit()
