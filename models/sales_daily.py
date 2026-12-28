"""Model for sales_daily table and related PLU-based sales queries."""
import logging
from datetime import date, timedelta
from database.connection import db_conn
from utils.quantity import as_qty
from utils.sales_keys import SALES_KEYS_SQL


# ── Internal helper ───────────────────────────────────────────────────────────

def _where_params(d_from, d_to, group=None):
    where  = "WHERE sale_date BETWEEN ? AND ?"
    params = [d_from, d_to]
    if group:
        where += " AND sub_group = ?"
        params.append(group)
    return where, params


# ── Table helpers ─────────────────────────────────────────────────────────────

def table_exists() -> bool:
    """Return True if the sales_daily table exists."""
    with db_conn() as conn:
        return conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='sales_daily'"
        ).fetchone() is not None


def get_groups() -> list:
    """Distinct sub_group values from sales_daily, sorted."""
    with db_conn() as conn:
        try:
            rows = conn.execute(
                "SELECT DISTINCT sub_group FROM sales_daily "
                "WHERE sub_group IS NOT NULL ORDER BY sub_group"
            ).fetchall()
            return [r[0] for r in rows]
        except Exception:
            logging.exception("sales_daily.get_groups failed")
            return []


def get_stats(d_from: str, d_to: str, group=None) -> dict:
    """
    Aggregate stats for the date range.
    Returns: total_rev, total_qty, total_days, top_name, top_sales.
    """
    where, params = _where_params(d_from, d_to, group)
    with db_conn() as conn:
        stats = conn.execute(f"""
            SELECT SUM(sales_dollars) + SUM(discount), SUM(quantity),
                   COUNT(DISTINCT sale_date)
            FROM sales_daily {where}
        """, params).fetchone()
        top = conn.execute(f"""
            SELECT plu_name, SUM(sales_dollars) AS s
            FROM sales_daily {where}
            GROUP BY plu ORDER BY s DESC LIMIT 1
        """, params).fetchone()
        return {
            'total_rev':   stats[0] or 0,
            'total_qty':   stats[1] or 0,
            'total_days':  stats[2] or 0,
            'top_name':    top[0][:30] if top else None,
            'top_sales':   top[1]      if top else None,
        }


def get_by_product(d_from: str, d_to: str, group=None) -> list:
    """
    Sales aggregated by PLU for the date range.
    Returns list of dicts: plu, plu_name, sub_group, qty, sales, avg_day.
    """
    where, params = _where_params(d_from, d_to, group)
    with db_conn() as conn:
        rows = conn.execute(f"""
            SELECT
                sd.plu,
                sd.plu_name,
                sd.sub_group,
                SUM(sd.quantity)      AS qty,
                SUM(sd.sales_dollars) AS sales,
                SUM(sd.sales_dollars) / NULLIF(COUNT(DISTINCT sd.sale_date), 0) AS avg_day
            FROM sales_daily sd
            {where}
            GROUP BY sd.plu
            ORDER BY sales DESC
        """, params).fetchall()
        return [dict(r) for r in rows]


def get_by_day(d_from: str, d_to: str, group=None) -> list:
    """
    Sales aggregated by date.
    Returns list of dicts: sale_date, quantity, sales_dollars, discount, net_sales.
    """
    where, params = _where_params(d_from, d_to, group)
    with db_conn() as conn:
        rows = conn.execute(f"""
            SELECT sale_date,
                   SUM(quantity)      AS quantity,
                   SUM(sales_dollars) AS sales_dollars,
                   SUM(discount)      AS discount,
                   SUM(sales_dollars) + SUM(discount) AS net_sales
            FROM sales_daily {where}
            GROUP BY sale_date ORDER BY sale_date DESC
        """, params).fetchall()
        return [dict(r) for r in rows]


def get_by_group(d_from: str, d_to: str, group=None) -> list:
    """
    Sales aggregated by sub_group.
    Returns list of dicts: sub_group, quantity, sales_dollars.
    """
    where, params = _where_params(d_from, d_to, group)
    with db_conn() as conn:
        rows = conn.execute(f"""
            SELECT sub_group,
                   SUM(quantity)      AS quantity,
                   SUM(sales_dollars) AS sales_dollars
            FROM sales_daily {where}
            GROUP BY sub_group ORDER BY SUM(sales_dollars) DESC
        """, params).fetchall()
        return [dict(r) for r in rows]


def get_last_import_date():
    """Return the most recent sale_date in sales_daily as a date object, or None."""
    with db_conn() as conn:
        row = conn.execute("SELECT MAX(sale_date) FROM sales_daily").fetchone()
        if row and row[0]:
            return date.fromisoformat(row[0])
        return None


# ── Per-barcode sales queries ─────────────────────────────────────────────────

def _period_bounds():
    """Returns (last_week_start, last_week_end, two_weeks_start, two_weeks_end,
    month_start, year_start, today) — the window boundaries shared by the
    per-barcode last_week/two_weeks/this_month/ytd breakdowns."""
    today = date.today()
    this_week_start = today - timedelta(days=today.weekday())
    last_week_start = this_week_start - timedelta(days=7)
    last_week_end   = this_week_start - timedelta(days=1)
    two_weeks_start = last_week_start - timedelta(days=7)
    two_weeks_end   = last_week_start - timedelta(days=1)
    month_start = today.replace(day=1)
    year_start  = today.replace(month=1, day=1)
    return (last_week_start, last_week_end, two_weeks_start, two_weeks_end,
            month_start, year_start, today)


def _totals(conn, barcodes, date_from, date_to, weight=False) -> dict:
    """{barcode: total sold} including selling units (see SALES_KEYS_SQL).

    Barcodes with no PLU mapped, directly or through a selling unit, are absent.
    Weights are already kilograms, so only unit counts are multiplied.
    """
    value = "d.weight_kg" if weight else "d.quantity * k.mult"
    marks = ','.join('?' * len(barcodes))
    rows = conn.execute(f"""
        {SALES_KEYS_SQL}
        SELECT k.barcode, COALESCE(SUM({value}), 0) AS total
        FROM sales_keys k
        LEFT JOIN sales_daily d
               ON d.plu = CAST(k.plu AS TEXT) AND d.sale_date BETWEEN ? AND ?
        WHERE k.barcode IN ({marks})
        GROUP BY k.barcode
    """, [str(date_from), str(date_to), *barcodes]).fetchall()
    return {r['barcode']: as_qty(r['total']) for r in rows}


def _period_totals(barcode, weight) -> dict | None:
    (last_week_start, last_week_end, two_weeks_start, two_weeks_end,
     month_start, year_start, today) = _period_bounds()
    windows = {
        "last_week":  (last_week_start, last_week_end),
        "two_weeks":  (two_weeks_start, two_weeks_end),
        "this_month": (month_start, today),
        "ytd":        (year_start, today),
    }
    with db_conn() as conn:
        try:
            result = {}
            for name, (d_from, d_to) in windows.items():
                totals = _totals(conn, [barcode], d_from, d_to, weight)
                if barcode not in totals:
                    return None
                result[name] = totals[barcode]
            return result
        except Exception:
            logging.exception("sales_daily period totals failed")
            return None


def get_sales_for_barcode(barcode):
    """
    Units sold (last_week, two_weeks, this_month, ytd), selling units included.
    Returns None if no PLU mapping exists.
    """
    return _period_totals(barcode, weight=False)


def get_weight_for_barcode(barcode):
    """
    Weight sold in kg (last_week, two_weeks, this_month, ytd) for a
    variable-weight product. Returns None if no PLU mapping exists.
    """
    return _period_totals(barcode, weight=True)


def get_sales_for_barcode_range(barcode, date_from, date_to):
    """
    Units sold between date_from and date_to (inclusive), selling units included.
    Returns None if no PLU mapping exists.
    """
    with db_conn() as conn:
        try:
            return _totals(conn, [barcode], date_from, date_to).get(barcode)
        except Exception:
            logging.exception("sales_daily.get_sales_for_barcode_range failed")
            return None


def get_sales_for_barcodes_range(barcodes, date_from, date_to):
    """
    Bulk version of get_sales_for_barcode_range.
    Returns {barcode: number|None} — None means no PLU mapping exists.
    """
    if not barcodes:
        return {}
    with db_conn() as conn:
        totals = _totals(conn, list(barcodes), date_from, date_to)
    return {b: totals.get(b) for b in barcodes}


def get_recent_sales(days=7, today=None) -> dict:
    """What each product sold in the `days` days before today (today excluded).

    Products with no PLU mapped are absent. Returns {'from', 'to', 'products': {barcode: {'units', 'kg'}}}:
    'units' counts pre-packs by their size, 'kg' is the weight sold.
    """
    today = today or date.today()
    start, end = str(today - timedelta(days=days)), str(today - timedelta(days=1))
    with db_conn() as conn:
        rows = conn.execute("""
            SELECT COALESCE(su.master_barcode, m.barcode)               AS barcode,
                   COALESCE(SUM(d.quantity * COALESCE(su.unit_qty, 1)), 0) AS units,
                   COALESCE(SUM(d.weight_kg), 0)                        AS kg
            FROM plu_barcode_map m
            LEFT JOIN product_selling_units su ON su.barcode = m.barcode AND su.active = 1
            LEFT JOIN sales_daily d ON d.plu = CAST(m.plu AS TEXT)
                                   AND d.sale_date BETWEEN ? AND ?
            GROUP BY 1
        """, (start, end)).fetchall()
        return {'from': start, 'to': end,
                'products': {r['barcode']: {'units': r['units'], 'kg': round(r['kg'], 3)}
                             for r in rows}}


# ── Backfill helper ───────────────────────────────────────────────────────────

def backfill_movements(plu, barcode: str):
    """Create stock movements for sales_daily rows imported before PLU was mapped.

    As in the import, a selling unit (case, 6-pack) comes off its master
    product, unit_qty at a time. A day already deducted from either the master
    or the case itself (its history before it became a selling unit) is skipped.

    A day already has its stock deducted if any SALE movement exists for it
    under either reference format: the plain ``SALE-<date>-PLU<n>`` written
    before v2.17.1, or the versioned ``SALE-<date>-PLU<n>-Q<total>`` written by
    scripts/import_sales.py since. Matching only the plain form makes every
    delta-imported day look orphaned and deducts it a second time.
    """
    try:
        plu_str = str(plu).strip()
        with db_conn() as conn:
            su = conn.execute(
                "SELECT master_barcode, unit_qty FROM product_selling_units "
                "WHERE barcode=? AND active=1", (barcode,)
            ).fetchone()
            target, unit_qty = (su['master_barcode'], su['unit_qty'] or 1) if su else (barcode, 1)

            orphaned = conn.execute("""
                SELECT sd.sale_date, sd.plu, sd.plu_name, sd.quantity, sd.weight_kg
                FROM sales_daily sd
                WHERE sd.plu = ?
                AND NOT EXISTS (
                    SELECT 1 FROM stock_movements sm
                    WHERE sm.barcode IN (?, ?)
                    AND (sm.reference = 'SALE-' || sd.sale_date || '-PLU' || sd.plu
                         OR sm.reference LIKE 'SALE-' || sd.sale_date || '-PLU' || sd.plu || '-Q%')
                )
                ORDER BY sd.sale_date
            """, (plu_str, barcode, target)).fetchall()

            if not orphaned:
                return

            import models.stock_on_hand as stock_on_hand
            by_kg = stock_on_hand.sold_by_kg(conn, target)
            backfilled = 0
            for row in orphaned:
                reference = f"SALE-{row['sale_date']}-PLU{row['plu']}"
                weighed   = by_kg and bool(row['weight_kg'])
                quantity  = float(row['weight_kg'] if weighed else row['quantity'] * unit_qty)
                plu_name  = row['plu_name'] or ""

                conn.execute("""
                    INSERT INTO stock_movements
                        (barcode, movement_type, quantity, reference, notes, created_by)
                    VALUES (?, 'SALE', ?, ?, ?, 'PDF Import (backfill)')
                """, (target, -quantity, reference,
                      f"Backfill: {plu_name} ({quantity} {'kg' if weighed else 'units'})"))

                conn.execute("""
                    INSERT INTO stock_on_hand (barcode, quantity)
                    VALUES (?, ?)
                    ON CONFLICT(barcode) DO UPDATE SET
                        quantity = quantity + excluded.quantity,
                        last_updated = CURRENT_TIMESTAMP
                """, (target, -quantity))

                backfilled += 1

            stock_on_hand.clamp_negative_soh(
                conn, target, reference=f"PLU{plu_str} backfill",
                created_by='PDF Import (backfill)')
            conn.commit()
            if backfilled:
                logging.info("Backfilled %d sale movements for PLU %s → %s",
                             backfilled, plu, target)
    except Exception as e:
        logging.warning("Sales backfill error: %s", e, exc_info=True)


def _sales_keys(conn, barcode) -> dict:
    """{sales_daily.plu value: base units per sale} for a product and its pack sizes.

    Mirrors how the import matches a PLU (PLU map, then SKU, then the PLU-style
    barcodes), plus the product PLU / barcode that RetailPOS sales are filed under.
    A PLU mapped to some other product never counts here.
    """
    family = {barcode: 1.0}
    for r in conn.execute(
            "SELECT barcode, unit_qty FROM product_selling_units"
            " WHERE master_barcode=? AND active=1 AND barcode IS NOT NULL", (barcode,)):
        family[r['barcode']] = float(r['unit_qty'] or 1)
    mapped = {str(r['plu']): r['barcode']
              for r in conn.execute("SELECT plu, barcode FROM plu_barcode_map")}
    keys = {plu: family[bc] for plu, bc in mapped.items() if bc in family}

    for member, multiplier in family.items():
        row = conn.execute(
            "SELECT sku, plu FROM products WHERE barcode=?", (member,)).fetchone()
        candidates = [member]
        if row:
            candidates += [str(v).strip() for v in (row['sku'], row['plu']) if v]
        if member.isdigit() and len(member) == 7:
            candidates.append(str(int(member)))
            if member.startswith('02'):
                candidates.append(str(int(member[2:])))
        for key in candidates:
            if key and key not in mapped:
                keys.setdefault(key, multiplier)
    return keys


def get_daily_history(barcode) -> dict:
    """{'has_key': bool, 'days': {'YYYY-MM-DD': (units, kg, dollars)}} for a product."""
    with db_conn() as conn:
        keys = _sales_keys(conn, barcode)
        has_key = conn.execute(
            "SELECT 1 FROM plu_barcode_map WHERE barcode=?", (barcode,)).fetchone() is not None
        days = {}
        marks = ','.join('?' * len(keys))
        for r in conn.execute(
                f"SELECT sale_date, plu, quantity, weight_kg, sales_dollars"
                f" FROM sales_daily WHERE plu IN ({marks})", list(keys)):
            units, kg, dollars = days.get(r['sale_date'], (0.0, 0.0, 0.0))
            days[r['sale_date']] = (
                units + float(r['quantity'] or 0) * keys[r['plu']],
                kg + float(r['weight_kg'] or 0),
                dollars + float(r['sales_dollars'] or 0))
        return {'has_key': has_key or bool(days), 'days': days}


def get_imported_dates() -> list[str]:
    """Every date with any sales on file, for spotting missed imports."""
    with db_conn() as conn:
        return [r[0] for r in conn.execute(
            "SELECT DISTINCT sale_date FROM sales_daily ORDER BY sale_date")]
