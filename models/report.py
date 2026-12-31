"""Model functions for report queries."""
from datetime import date, timedelta
from database.connection import db_conn
from utils.sales_keys import SALES_KEYS_SQL
from utils.quantity import as_qty
from utils.calculations import week_bounds, fy_bounds


# ── Stock Valuation ───────────────────────────────────────────────────────────

def _as_of_qty_expr(as_of_date, params):
    """
    Build the SQL quantity expression and JOIN clause for a stock valuation
    query. If as_of_date is set, reconstructs historical quantity by
    subtracting movements recorded after that date from the current SOH
    (movements are signed, so this reverses them cleanly). Uses today's
    cost_price/sell_price either way — no price history is kept.
    """
    if not as_of_date:
        return "COALESCE(s.quantity,0)", ""
    params.append(as_of_date)
    join = """
        LEFT JOIN (
            SELECT barcode, SUM(quantity) as qty_after
            FROM stock_movements
            WHERE date(created_at, 'localtime') > ?
            GROUP BY barcode
        ) future ON future.barcode = p.barcode
    """
    return "(COALESCE(s.quantity,0) - COALESCE(future.qty_after,0))", join


def get_stock_valuation_summary(dept_ids=None, as_of_date=None):
    """Department summary: product count, total units, cost and sell values.

    dept_ids: optional list of department ids to include (None = all).
    as_of_date: optional 'YYYY-MM-DD' string to reconstruct historical
    quantities as of that date (None = current stock on hand).
    """
    if dept_ids is not None and len(dept_ids) == 0:
        return []
    params = []
    qty_expr, future_join = _as_of_qty_expr(as_of_date, params)
    sql = f"""
        SELECT d.name as dept_name,
               COUNT(p.barcode) as product_count,
               SUM({qty_expr}) as total_units,
               SUM({qty_expr} * p.cost_price) as cost_value,
               SUM({qty_expr} * p.sell_price) as sell_value
        FROM products p
        LEFT JOIN stock_on_hand s ON p.barcode = s.barcode
        LEFT JOIN departments d ON p.department_id = d.id
        {future_join}
        WHERE p.active = 1
    """
    if dept_ids:
        placeholders = ",".join("?" * len(dept_ids))
        sql += f" AND p.department_id IN ({placeholders})"
        params.extend(dept_ids)
    sql += " GROUP BY d.name ORDER BY d.name"
    with db_conn() as conn:
        return conn.execute(sql, params).fetchall()


def get_stock_valuation_detail(dept_ids=None, as_of_date=None):
    """Full product detail: barcode, description, qty, cost and sell values.

    dept_ids: optional list of department ids to include (None = all).
    as_of_date: optional 'YYYY-MM-DD' string to reconstruct historical
    quantities as of that date (None = current stock on hand).
    """
    if dept_ids is not None and len(dept_ids) == 0:
        return []
    params = []
    qty_expr, future_join = _as_of_qty_expr(as_of_date, params)
    sql = f"""
        SELECT p.barcode, p.description, d.name as dept_name,
               p.unit, p.cost_price, p.sell_price,
               {qty_expr} as quantity,
               {qty_expr} * p.cost_price as cost_value,
               {qty_expr} * p.sell_price as sell_value
        FROM products p
        LEFT JOIN stock_on_hand s ON p.barcode = s.barcode
        LEFT JOIN departments d ON p.department_id = d.id
        {future_join}
        WHERE p.active = 1
    """
    if dept_ids:
        placeholders = ",".join("?" * len(dept_ids))
        sql += f" AND p.department_id IN ({placeholders})"
        params.extend(dept_ids)
    sql += " ORDER BY d.name, p.description"
    with db_conn() as conn:
        return conn.execute(sql, params).fetchall()


# ── Reorder Report ────────────────────────────────────────────────────────────

def get_reorder_items(dept_id=None, supplier_id=None):
    """Products that have fallen below their reorder point (minimum) — stock
    exactly at the minimum is not yet a trigger — with suggested order quantities."""
    sql = """
        SELECT p.barcode, p.description, d.name as dept_name,
               sup.name as supplier_name,
               COALESCE(s.quantity, 0) as on_hand,
               COALESCE(sn.min_qty, p.reorder_point) AS reorder_point,
               COALESCE(sn.max_qty, p.reorder_max, 0) as reorder_max,
               p.unit, p.cost_price,
               CASE
                   WHEN COALESCE(sn.max_qty, p.reorder_max, 0) > 0
                   THEN MAX(1, COALESCE(sn.max_qty, p.reorder_max, 0) - MAX(0, COALESCE(s.quantity, 0)))
                   ELSE 0
               END as suggested_qty,
               CASE
                   WHEN COALESCE(sn.max_qty, p.reorder_max, 0) > 0
                   THEN MAX(1, COALESCE(sn.max_qty, p.reorder_max, 0) - MAX(0, COALESCE(s.quantity, 0))) * p.cost_price
                   ELSE 0
               END as order_cost
        FROM products p
        LEFT JOIN stock_on_hand s ON p.barcode = s.barcode
        LEFT JOIN departments d ON p.department_id = d.id
        LEFT JOIN suppliers sup ON p.supplier_id = sup.id
        LEFT JOIN season_now sn ON sn.barcode = p.barcode
        WHERE p.active = 1
          AND COALESCE(s.quantity, 0) < COALESCE(sn.min_qty, p.reorder_point)
          AND COALESCE(sn.min_qty, p.reorder_point) > 0
    """
    params = []
    if dept_id:
        sql += " AND p.department_id = ?"
        params.append(dept_id)
    if supplier_id:
        sql += " AND p.supplier_id = ?"
        params.append(supplier_id)
    sql += " ORDER BY sup.name, d.name, p.description"
    with db_conn() as conn:
        return conn.execute(sql, params).fetchall()


# ── Movement History ──────────────────────────────────────────────────────────

def get_stock_movements(barcode=None, move_type=None, date_from=None, date_to=None, limit=2000):
    """Stock movements with optional filtering by barcode/description, type and date range."""
    sql = """
        SELECT sm.id, sm.barcode, p.description, sm.movement_type,
               sm.quantity, sm.reference, sm.notes, sm.created_at
        FROM stock_movements sm
        LEFT JOIN products p ON sm.barcode = p.barcode
        WHERE 1=1
    """
    params = []
    if barcode:
        sql += " AND (sm.barcode LIKE ? OR p.description LIKE ?)"
        params.extend([f"%{barcode}%", f"%{barcode}%"])
    if move_type and move_type != "ALL":
        sql += " AND sm.movement_type = ?"
        params.append(move_type)
    if date_from:
        sql += " AND date(sm.created_at, 'localtime') >= ?"
        params.append(date_from)
    if date_to:
        sql += " AND date(sm.created_at, 'localtime') <= ?"
        params.append(date_to)
    sql += f" ORDER BY sm.created_at DESC LIMIT {int(limit)}"
    with db_conn() as conn:
        return conn.execute(sql, params).fetchall()


# ── GST Report ────────────────────────────────────────────────────────────────

def get_gst_report(date_from, date_to) -> dict:
    """
    GST collected on sales and GST paid on received POs for a date range.
    Returns {'sales': {...}, 'purchases': {...}} matching BAS field names.
    """
    with db_conn() as conn:
        sales     = _gst_collected(conn, date_from, date_to)
        purchases = _gst_paid(conn, date_from, date_to)
    return {'sales': sales, 'purchases': purchases}


def _gst_collected(conn, d_from, d_to) -> dict:
    rows = conn.execute("""
        SELECT sd.sales_dollars, COALESCE(p.tax_rate, 0) AS tax_rate
        FROM sales_daily sd
        LEFT JOIN plu_barcode_map pbm ON CAST(sd.plu AS TEXT) = CAST(pbm.plu AS TEXT)
        LEFT JOIN products p ON pbm.barcode = p.barcode
        WHERE sd.sale_date BETWEEN ? AND ?
          AND sd.sales_dollars > 0
    """, (str(d_from), str(d_to))).fetchall()

    taxable_sales = exempt_sales = gst_collected = 0.0
    for row in rows:
        dollars  = float(row['sales_dollars'])
        tax_rate = float(row['tax_rate']) if row['tax_rate'] else 0.0
        if tax_rate > 0:
            taxable_sales += dollars
            gst_collected += dollars / (1 + tax_rate / 100) * (tax_rate / 100)
        else:
            exempt_sales += dollars
    return {
        'taxable_sales': round(taxable_sales, 2),
        'exempt_sales':  round(exempt_sales,  2),
        'total_sales':   round(taxable_sales + exempt_sales, 2),
        'gst_collected': round(gst_collected, 2),
        'sales_ex_gst':  round(taxable_sales - gst_collected, 2),
    }


def _gst_paid(conn, d_from, d_to) -> dict:
    rows = conn.execute("""
        SELECT pol.received_units,
               pol.received_weight,
               COALESCE(NULLIF(pol.actual_cost, 0), pol.unit_cost) AS unit_cost,
               COALESCE(p.tax_rate, 0) AS tax_rate,
               COALESCE(pol.pack_qty, 1) AS pack_qty,
               COALESCE(p.variable_weight, 0) AS variable_weight
        FROM po_lines pol
        JOIN purchase_orders po ON po.id = pol.po_id
        LEFT JOIN products p    ON p.barcode = pol.barcode
        WHERE po.status IN ('RECEIVED', 'PARTIAL', 'CLOSED')
          AND po.po_type <> 'RO'
          AND pol.received_units > 0
          AND DATE(po.received_at, 'localtime') BETWEEN ? AND ?
    """, (str(d_from), str(d_to))).fetchall()

    taxable_purchases = exempt_purchases = gst_paid = 0.0
    for row in rows:
        if row['variable_weight']:
            line_total = float(row['received_weight'] or 0) * float(row['unit_cost'] or 0)
        else:
            line_total = (float(row['received_units'] or 0)
                          * float(row['unit_cost'] or 0))
        tax_rate = float(row['tax_rate'] or 0)
        if tax_rate > 0:
            taxable_purchases += line_total
            gst_paid += line_total / (1 + tax_rate / 100) * (tax_rate / 100)
        else:
            exempt_purchases += line_total
    return {
        'taxable_purchases': round(taxable_purchases, 2),
        'exempt_purchases':  round(exempt_purchases,  2),
        'total_purchases':   round(taxable_purchases + exempt_purchases, 2),
        'gst_paid':          round(gst_paid, 2),
        'purchases_ex_gst':  round(taxable_purchases - gst_paid, 2),
    }


# ── GP Report ─────────────────────────────────────────────────────────────────

# Products as priced for margin: a product that is a selling unit takes the
# selling unit's price and costs its share of the master plus packaging.
_PRICED = """(
    SELECT p.barcode, p.description, p.department_id, p.active,
           CASE WHEN su.sell_price > 0 THEN su.sell_price ELSE p.sell_price END AS sell_price,
           CASE WHEN m.barcode IS NULL THEN p.cost_price
                ELSE m.cost_price * su.unit_qty + su.packaging_cost END AS cost_price,
           COALESCE(m.tax_rate, p.tax_rate) AS tax_rate
    FROM products p
    LEFT JOIN product_selling_units su ON su.barcode = p.barcode AND su.active = 1
    LEFT JOIN products m ON m.barcode = su.master_barcode
)"""

_GP_PCT = "(1.0 - p.cost_price * (1 + p.tax_rate / 100.0) / p.sell_price) * 100"


def get_gp_data(dept_id=None, gp_filter='all'):
    """Product-level GP% and GP$ with optional department and tier filtering."""
    sql = f"""
        SELECT p.barcode, p.description, d.name as dept_name,
               p.sell_price, p.cost_price,
               ROUND({_GP_PCT}, 1) as gp_pct,
               p.sell_price - (p.cost_price * (1 + p.tax_rate / 100.0)) as gp_dollars
        FROM {_PRICED} p
        LEFT JOIN departments d ON p.department_id = d.id
        WHERE p.active = 1 AND p.sell_price > 0
    """
    params = []
    if dept_id:
        sql += " AND p.department_id = ?"
        params.append(dept_id)
    if gp_filter == "healthy":
        sql += f" AND {_GP_PCT} >= 30"
    elif gp_filter == "marginal":
        sql += f" AND {_GP_PCT} >= 15 AND {_GP_PCT} < 30"
    elif gp_filter == "low":
        sql += f" AND {_GP_PCT} < 15"
    sql += " ORDER BY gp_pct ASC"
    with db_conn() as conn:
        return conn.execute(sql, params).fetchall()


def get_gp_summary(dept_id=None):
    """Department-level GP summary: avg GP%, healthy/marginal/low counts."""
    sql = f"""
        SELECT d.name as dept_name,
               COUNT(*) as product_count,
               ROUND(AVG({_GP_PCT}), 1) as avg_gp,
               SUM(CASE WHEN {_GP_PCT} >= 30 THEN 1 ELSE 0 END) as healthy,
               SUM(CASE WHEN {_GP_PCT} >= 15 AND {_GP_PCT} < 30 THEN 1 ELSE 0 END) as marginal,
               SUM(CASE WHEN {_GP_PCT} < 15 THEN 1 ELSE 0 END) as low_gp
        FROM {_PRICED} p
        LEFT JOIN departments d ON p.department_id = d.id
        WHERE p.active = 1 AND p.sell_price > 0
    """
    params = []
    if dept_id:
        sql += " AND p.department_id = ?"
        params.append(dept_id)
    sql += " GROUP BY d.name ORDER BY avg_gp ASC"
    with db_conn() as conn:
        return conn.execute(sql, params).fetchall()


# ── Liquor Tracking ───────────────────────────────────────────────────────────

def get_liquor_tracking(dept_id=None, date_from=None, date_to=None):
    """
    SOH start/end and IN/OUT movements per product for a date range.
    Returns rows ordered by group_name, description.
    """
    with db_conn() as conn:
        where  = "p.active = 1"
        params = [date_to, date_from, date_to]
        if dept_id is not None:
            where += " AND p.department_id = ?"
            params.append(dept_id)

        return conn.execute(f"""
            SELECT
                p.barcode,
                p.description,
                COALESCE(p.unit, 'EA')                   AS unit,
                COALESCE(g.name, '(No Group)')           AS group_name,
                COALESCE(soh.quantity, 0)                AS current_soh,
                COALESCE(after_end.qty,    0)            AS after_end_net,
                COALESCE(in_per.qty_in,    0)            AS period_in,
                COALESCE(in_per.qty_out,   0)            AS period_out,
                COALESCE(in_per.net,       0)            AS period_net
            FROM products p
            LEFT JOIN product_groups g    ON p.group_id      = g.id
            LEFT JOIN stock_on_hand  soh  ON soh.barcode     = p.barcode
            LEFT JOIN (
                SELECT barcode, SUM(quantity) AS qty
                FROM stock_movements
                WHERE date(created_at, 'localtime') > ?
                GROUP BY barcode
            ) after_end ON after_end.barcode = p.barcode
            LEFT JOIN (
                SELECT barcode,
                    SUM(CASE WHEN quantity > 0 THEN  quantity  ELSE 0 END) AS qty_in,
                    SUM(CASE WHEN quantity < 0 THEN -quantity  ELSE 0 END) AS qty_out,
                    SUM(quantity)                                           AS net
                FROM stock_movements
                WHERE date(created_at, 'localtime') BETWEEN ? AND ?
                GROUP BY barcode
            ) in_per ON in_per.barcode = p.barcode
            WHERE {where}
            ORDER BY group_name, p.description
        """, params).fetchall()


# ── Supplier Sales ────────────────────────────────────────────────────────────

def get_supplier_sales(supplier_id=None):
    """
    Per-product sales quantities across 8 time periods.
    Returns (rows, totals) where rows is a list of dicts with keys
    barcode, description, supplier_name, qty (list of 8 ints) and
    totals is a list of 8 column totals.

    Periods: this week, last week, 2 weeks ago, this month,
             last month, this FY, prior FY, all time.

    All 8 window sums are computed in a single SQL GROUP BY query so the
    entire sales_daily table is not fetched into Python memory.
    """
    today        = date.today()
    lw_s, lw_e   = week_bounds(0)
    tw_s, tw_e   = week_bounds(1)
    thisw_s      = today - timedelta(days=today.weekday())
    fy_s,  fy_e  = fy_bounds()
    pfy_year     = (today.year if today.month >= 7 else today.year - 1) - 1
    pfy_s, pfy_e = fy_bounds(pfy_year)
    tm_s         = today.replace(day=1)
    lm_e         = tm_s - timedelta(days=1)
    lm_s         = lm_e.replace(day=1)

    # 16 date-boundary parameters (start, end for each of 8 windows)
    window_params = [
        str(thisw_s), str(today),   # this week
        str(lw_s),    str(lw_e),    # last week
        str(tw_s),    str(tw_e),    # two weeks ago
        str(tm_s),    str(today),   # this month
        str(lm_s),    str(lm_e),    # last month
        str(fy_s),    str(fy_e),    # this FY
        str(pfy_s),   str(pfy_e),   # prior FY
        '2000-01-01', str(today),   # all time
    ]

    sup_filter = "AND p.supplier_id = ?" if supplier_id else ""
    sup_params = [supplier_id] if supplier_id else []

    with db_conn() as conn:
        db_rows = conn.execute(f"""
            {SALES_KEYS_SQL}
            SELECT p.barcode, p.description, s.name AS supplier_name,
                   COALESCE(SUM(CASE WHEN sd.sale_date BETWEEN ? AND ? THEN sd.quantity * k.mult ELSE 0 END), 0) AS w0,
                   COALESCE(SUM(CASE WHEN sd.sale_date BETWEEN ? AND ? THEN sd.quantity * k.mult ELSE 0 END), 0) AS w1,
                   COALESCE(SUM(CASE WHEN sd.sale_date BETWEEN ? AND ? THEN sd.quantity * k.mult ELSE 0 END), 0) AS w2,
                   COALESCE(SUM(CASE WHEN sd.sale_date BETWEEN ? AND ? THEN sd.quantity * k.mult ELSE 0 END), 0) AS w3,
                   COALESCE(SUM(CASE WHEN sd.sale_date BETWEEN ? AND ? THEN sd.quantity * k.mult ELSE 0 END), 0) AS w4,
                   COALESCE(SUM(CASE WHEN sd.sale_date BETWEEN ? AND ? THEN sd.quantity * k.mult ELSE 0 END), 0) AS w5,
                   COALESCE(SUM(CASE WHEN sd.sale_date BETWEEN ? AND ? THEN sd.quantity * k.mult ELSE 0 END), 0) AS w6,
                   COALESCE(SUM(CASE WHEN sd.sale_date BETWEEN ? AND ? THEN sd.quantity * k.mult ELSE 0 END), 0) AS w7
            FROM products p
            JOIN suppliers s ON s.id = p.supplier_id
            LEFT JOIN sales_keys k ON k.barcode = p.barcode
            LEFT JOIN sales_daily sd ON sd.plu = CAST(k.plu AS TEXT)
            WHERE p.active = 1
              -- Selling units are counted under their master, not twice.
              AND p.barcode NOT IN (
                  SELECT barcode FROM product_selling_units
                  WHERE active = 1 AND barcode IS NOT NULL)
              {sup_filter}
            GROUP BY p.barcode
            ORDER BY s.name, p.description
        """, window_params + sup_params).fetchall()

    rows   = []
    totals = [0] * 8
    for row in db_rows:
        vals = [as_qty(row[f'w{i}']) for i in range(8)]
        for i, v in enumerate(vals):
            totals[i] += v
        rows.append({
            'barcode':       row['barcode'],
            'description':   row['description'],
            'supplier_name': row['supplier_name'],
            'qty':           vals,
        })

    return rows, totals


def get_top_sellers(date_from, date_to, dept_id=None, rank_by='units',
                    limit=50, weighed_only=False):
    """
    Best-selling PLUs between date_from and date_to (inclusive, 'YYYY-MM-DD').

    sales_daily is keyed by PLU; a PLU's department comes from the product its
    PLU maps to (plu_barcode_map). PLUs with no mapped product have
    department_name 'Unmapped' and are excluded when dept_id is given.
    rank_by: 'units' (quantity) or 'sales' (sales_dollars).
    Returns dicts: plu, item, department_name, units, weight_kg,
    sold_by_weight (bool), sales_dollars.
    """
    order = "sales_dollars" if rank_by == 'sales' else "units"
    having = "HAVING SUM(sd.weight_kg) > 0" if weighed_only else ""
    dept_clause = "AND p.department_id = ?" if dept_id else ""
    params = [str(date_from), str(date_to)]
    if dept_id:
        params.append(dept_id)
    params.append(int(limit))
    with db_conn() as conn:
        rows = conn.execute(f"""
            SELECT sd.plu AS plu,
                   MAX(sd.plu_name)                     AS item,
                   COALESCE(d.name, 'Unmapped')         AS department_name,
                   COALESCE(SUM(sd.quantity), 0)        AS units,
                   COALESCE(SUM(sd.weight_kg), 0)       AS weight_kg,
                   COALESCE(SUM(sd.sales_dollars), 0)   AS sales_dollars
            FROM sales_daily sd
            LEFT JOIN plu_barcode_map pbm ON CAST(pbm.plu AS TEXT) = sd.plu
            LEFT JOIN products p    ON p.barcode = pbm.barcode
            LEFT JOIN departments d ON d.id = p.department_id
            WHERE sd.sale_date BETWEEN ? AND ?
              {dept_clause}
            GROUP BY sd.plu
            {having}
            ORDER BY {order} DESC, sd.plu
            LIMIT ?
        """, params).fetchall()
    return [{
        'plu':             r['plu'],
        'item':            r['item'] or '',
        'department_name': r['department_name'],
        'units':           r['units'],
        'weight_kg':       r['weight_kg'],
        'sold_by_weight':  r['weight_kg'] > 0,
        'sales_dollars':   r['sales_dollars'],
    } for r in rows]


# ── Write-off Report ─────────────────────────────────────────────────────────

_SPOILAGE_TYPES  = ['OD - Out of Date']
_SHRINKAGE_TYPES = ['IS - Incorrectly Sold', 'NS - Not on Shelf', 'DG', 'SE - Stocktake Error']
_ADMIN_TYPES     = ['IE - Invoice Error']
_ALL_WRITEOFF    = _SPOILAGE_TYPES + _SHRINKAGE_TYPES + _ADMIN_TYPES


def get_writeoff_data(date_from, date_to, dept_id=None, category=None):
    """Write-off/shrinkage movements for a date range with optional filtering."""
    placeholders = ','.join('?' for _ in _ALL_WRITEOFF)
    sql = f"""
        SELECT sm.id, sm.barcode, sm.movement_type, sm.quantity,
               sm.notes, sm.created_at, sm.created_by,
               p.description, p.cost_price,
               d.name as dept_name, s.name as supplier_name
        FROM stock_movements sm
        LEFT JOIN products p ON p.barcode = sm.barcode
        LEFT JOIN departments d ON d.id = p.department_id
        LEFT JOIN suppliers s ON s.id = p.supplier_id
        WHERE sm.movement_type IN ({placeholders})
          AND DATE(sm.created_at, 'localtime') BETWEEN ? AND ?
          AND sm.quantity < 0
    """
    params = list(_ALL_WRITEOFF) + [str(date_from), str(date_to)]
    if dept_id:
        sql += " AND p.department_id = ?"
        params.append(dept_id)
    if category == 'Spoilage':
        ph = ','.join('?' for _ in _SPOILAGE_TYPES)
        sql += f" AND sm.movement_type IN ({ph})"
        params += _SPOILAGE_TYPES
    elif category == 'Shrinkage':
        ph = ','.join('?' for _ in _SHRINKAGE_TYPES)
        sql += f" AND sm.movement_type IN ({ph})"
        params += _SHRINKAGE_TYPES
    elif category == 'Admin':
        ph = ','.join('?' for _ in _ADMIN_TYPES)
        sql += f" AND sm.movement_type IN ({ph})"
        params += _ADMIN_TYPES
    sql += " ORDER BY sm.created_at DESC"
    with db_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# ── Weight Variance Report ───────────────────────────────────────────────────

def get_weight_variance(date_from, date_to, dept_id=None):
    """
    Received weight (from receipted PO lines) vs sold weight (from the ATRIA
    sales import) per variable-weight product over a date range. Joined via
    plu_barcode_map, the same way get_supplier_sales() links sales to products.

    Not a shrinkage figure by itself — it ignores weight still sitting in
    stock at the start/end of the range, so short ranges will show large
    apparent variance purely from timing. Most meaningful over a full month
    or longer where that edge effect washes out.
    """
    sql = """
        SELECT p.barcode, p.description, d.name AS dept_name,
               COALESCE(recv.received_weight, 0) AS received_weight,
               COALESCE(sold.sold_weight, 0)     AS sold_weight
        FROM products p
        LEFT JOIN departments d ON d.id = p.department_id
        LEFT JOIN (
            SELECT pol.barcode, SUM(pol.received_weight) AS received_weight
            FROM po_lines pol
            JOIN purchase_orders po ON po.id = pol.po_id
            WHERE po.status IN ('RECEIVED', 'PARTIAL', 'CLOSED')
              AND po.po_type <> 'RO'
              AND DATE(po.received_at, 'localtime') BETWEEN ? AND ?
            GROUP BY pol.barcode
        ) recv ON recv.barcode = p.barcode
        LEFT JOIN plu_barcode_map pbm ON pbm.barcode = p.barcode
        LEFT JOIN (
            SELECT plu, SUM(weight_kg) AS sold_weight
            FROM sales_daily
            WHERE sale_date BETWEEN ? AND ?
            GROUP BY plu
        ) sold ON sold.plu = CAST(pbm.plu AS TEXT)
        WHERE p.variable_weight = 1
          AND p.active = 1
    """
    params = [str(date_from), str(date_to), str(date_from), str(date_to)]
    if dept_id:
        sql += " AND p.department_id = ?"
        params.append(dept_id)
    sql += """
          AND (COALESCE(recv.received_weight, 0) > 0 OR COALESCE(sold.sold_weight, 0) > 0)
        ORDER BY d.name, p.description
    """
    with db_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# ── Combined POS + AR daily revenue ──────────────────────────────────────────

def get_combined_daily_revenue(d_from: str, d_to: str) -> dict:
    """Return {date_str: {'pos': float, 'ar': float}} for the date range."""
    with db_conn() as conn:
        pos_rows = conn.execute("""
            SELECT sale_date, SUM(sales_dollars) AS total
            FROM sales_daily
            WHERE sale_date BETWEEN ? AND ?
            GROUP BY sale_date
        """, (d_from, d_to)).fetchall()

        ar_rows = conn.execute("""
            SELECT invoice_date, SUM(total) AS total
            FROM ar_invoices
            WHERE invoice_date BETWEEN ? AND ?
              AND status NOT IN ('VOID', 'DRAFT')
            GROUP BY invoice_date
        """, (d_from, d_to)).fetchall()

    data: dict = {}
    for r in pos_rows:
        data.setdefault(r['sale_date'], {'pos': 0.0, 'ar': 0.0})['pos'] = float(r['total'] or 0)
    for r in ar_rows:
        data.setdefault(r['invoice_date'], {'pos': 0.0, 'ar': 0.0})['ar'] = float(r['total'] or 0)
    return data
