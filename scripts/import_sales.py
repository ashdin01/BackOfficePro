"""
Daily PLU Sales Importer for BackOfficePro
Imports CSV exports from the POS reporting system.
After import, creates negative stock movements for all matched products.
Products sold by the kilogram (unit 'kg') have the weight sold taken off stock;
the report's quantity for those is only the number of weighings.

Duplicate handling: keyed on (sale_date, plu). Re-importing the same file
overwrites existing sales_daily rows rather than creating duplicates. Stock
movements are based on the incremental quantity change since the last
import for that (sale_date, plu) — so importing a partial-day snapshot and
later re-importing the corrected/final report for the same day tops stock
up by just the difference, instead of double-counting or being skipped.
"""
import csv
import sys
import os

if getattr(sys, "frozen", False):
    _BASE = sys._MEIPASS
else:
    _BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if _BASE not in sys.path:
    sys.path.insert(0, _BASE)

from database.connection import get_connection
from models.stock_on_hand import clamp_negative_soh, sold_by_kg
from datetime import datetime


def ensure_tables():
    conn = get_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sales_daily (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_date     TEXT NOT NULL,
            plu           TEXT,
            plu_name      TEXT,
            sub_group     TEXT,
            weight_kg     REAL DEFAULT 0,
            quantity      REAL DEFAULT 0,
            nominal_price REAL DEFAULT 0,
            discount      REAL DEFAULT 0,
            rounding      REAL DEFAULT 0,
            sales_dollars REAL DEFAULT 0,
            sales_pct     REAL DEFAULT 0,
            imported_at   TEXT DEFAULT (datetime('now','localtime')),
            UNIQUE(sale_date, plu)
        )
    """)
    conn.commit()
    conn.release()


def _parse_date_dmy(text):
    return datetime.strptime(text.strip(), "%d/%m/%Y").strftime("%Y-%m-%d")


# ── CSV parser ────────────────────────────────────────────────────────────────
#
# The CSV export has 36 columns per row. Columns 0–18 repeat the report header
# and day totals on every row. The actual PLU data lives in columns 19–29.
# Row 1 is a header of internal widget names (textBox2, textBox5, …) — skipped.

_COL_REPORT_TOTAL  = 12  # day's total sales, repeated on every row
_COL_PLU           = 19
_COL_PLU_NAME      = 20
_COL_WEIGHT        = 21
_COL_NOMINAL       = 22
_COL_DISC          = 23
_COL_SALES_PCT     = 24
_COL_SALES_DOLLARS = 25
_COL_QUANTITY      = 26
_COL_SUB_GROUP     = 27
_COL_ROUNDING      = 28
_COL_DATE          = 29


def _num(text):
    """ATRIA writes 1000+ with a thousands comma ("1,311.99"); blank means 0."""
    return float(text.replace(',', '').replace('%', '').strip() or 0)


def parse_csv(path):
    rows = []
    sale_date = None
    report_total = None

    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        next(reader)  # skip textBox widget-name header row

        for line in reader:
            if len(line) <= _COL_DATE:
                continue

            plu      = line[_COL_PLU].strip()
            raw_date = line[_COL_DATE].strip()

            if not plu.isdigit() or not raw_date:
                continue

            try:
                row_date = _parse_date_dmy(raw_date)
            except ValueError:
                continue

            if sale_date is None:
                sale_date = row_date
                print(f"  Sale date: {sale_date}")

            if report_total is None:
                try:
                    report_total = _num(line[_COL_REPORT_TOTAL])
                except ValueError:
                    pass

            try:
                rows.append({
                    'sale_date':     row_date,
                    'plu':           plu,
                    'plu_name':      ' '.join(line[_COL_PLU_NAME].split()),
                    'sub_group':     line[_COL_SUB_GROUP].strip(),
                    'weight_kg':     _num(line[_COL_WEIGHT]),
                    'quantity':      _num(line[_COL_QUANTITY]),
                    'nominal_price': _num(line[_COL_NOMINAL]),
                    'discount':      _num(line[_COL_DISC]),
                    'rounding':      _num(line[_COL_ROUNDING]),
                    'sales_dollars': _num(line[_COL_SALES_DOLLARS]),
                    'sales_pct':     _num(line[_COL_SALES_PCT]),
                })
            except (ValueError, IndexError) as exc:
                print(f"  WARNING: PLU {plu} on {row_date} NOT imported, unreadable value: {exc}")
                continue

    if report_total is not None:
        parsed_total = sum(r['sales_dollars'] for r in rows)
        if abs(parsed_total - report_total) > 0.05:
            print(f"  WARNING: parsed sales ${parsed_total:,.2f} do not match "
                  f"the report total ${report_total:,.2f}")

    print(f"  Preview (first 5 rows):")
    for r in rows[:5]:
        print(f"    PLU {r['plu']:>6}  name: {r['plu_name']!r:<40}  sub: {r['sub_group']!r}")

    return rows


# ── Barcode resolution ────────────────────────────────────────────────────────

def _resolve_barcode(conn, plu):
    """
    Returns (master_barcode, unit_qty) where unit_qty is the stock multiplier.
    For regular products unit_qty=1. For selling units (case, 6-pack) unit_qty
    reflects how many base units are consumed per sale.
    """
    try:
        plu_int = int(str(plu).strip())
    except (ValueError, TypeError):
        return None, 1

    barcode = None
    for query, params in [
        ("SELECT barcode FROM plu_barcode_map WHERE plu=?",               (plu_int,)),
        ("SELECT barcode FROM products WHERE sku=? AND active=1",          (str(plu_int),)),
        ("SELECT barcode FROM products WHERE barcode=? AND active=1",      (f"02{plu_int:05d}",)),
        ("SELECT barcode FROM products WHERE barcode=? AND active=1",      (f"{plu_int:07d}",)),
    ]:
        row = conn.execute(query, params).fetchone()
        if row:
            barcode = row[0]
            break

    if not barcode:
        return None, 1

    su = conn.execute(
        "SELECT master_barcode, unit_qty FROM product_selling_units "
        "WHERE barcode=? AND active=1",
        (barcode,)
    ).fetchone()
    if su:
        return su['master_barcode'], su['unit_qty']

    return barcode, 1


def _create_sale_movement(conn, barcode, delta_quantity, sale_date, plu, plu_name, source, new_total_quantity,
                          new_total_kg=None):
    """
    Applies a stock change for delta_quantity — the incremental amount sold
    since the last import of this (sale_date, plu), not the report's full
    quantity. The reference is versioned on the new cumulative quantity, so
    re-importing an unchanged report computes delta_quantity=0 upstream and
    never reaches here, while a later import that raises the total (e.g. a
    partial-day snapshot followed by the corrected end-of-day figure) tops
    stock up by just the difference instead of being skipped outright. A
    lower total (e.g. a voided sale) produces a negative delta_quantity,
    which correctly credits stock back.

    new_total_kg is set for weighed lines: delta_quantity is then kilograms and
    the running total shown is the day's weight.
    """
    reference = f"SALE-{sale_date}-PLU{plu}-Q{new_total_quantity:g}"
    unit, total = "units", new_total_quantity
    if new_total_kg is not None:
        reference += f"-W{new_total_kg:g}"
        unit, total = "kg", new_total_kg
    existing = conn.execute(
        "SELECT id FROM stock_movements WHERE barcode=? AND reference=?",
        (barcode, reference)
    ).fetchone()
    if existing:
        return False

    conn.execute("""
        INSERT INTO stock_movements
            (barcode, movement_type, quantity, reference, notes, created_by)
        VALUES (?, 'SALE', ?, ?, ?, ?)
    """, (barcode, -delta_quantity, reference,
          f"Sale: {plu_name} ({delta_quantity:+g} {unit}, running total {total:g})", source))

    conn.execute("""
        INSERT INTO stock_on_hand (barcode, quantity)
        VALUES (?, ?)
        ON CONFLICT(barcode) DO UPDATE SET
            quantity     = quantity + excluded.quantity,
            last_updated = CURRENT_TIMESTAMP
    """, (barcode, -delta_quantity))

    clamp_negative_soh(conn, barcode, reference=reference, created_by=source)

    return True


# ── Shared import logic ───────────────────────────────────────────────────────

def _import_rows(rows, source):
    """
    Upsert parsed rows into sales_daily and create stock movements.

    sales_daily has UNIQUE(sale_date, plu). ON CONFLICT DO UPDATE means
    re-importing the same date silently overwrites existing values rather
    than inserting duplicates. Stock movements are sized to the change against
    the row's previous quantity (delta), so a repeat import of an unchanged
    day creates none. That check reads sales_daily, not stock_movements, so it
    holds regardless of which reference format earlier movements were written
    in.
    """
    if not rows:
        print("  WARNING: No data rows found")
        return 0, 0, 0

    conn = get_connection()
    try:
        upserted = movements_created = unmatched = 0

        for r in rows:
            prev_row = conn.execute(
                "SELECT quantity, weight_kg FROM sales_daily WHERE sale_date=? AND plu=?",
                (r['sale_date'], r['plu'])
            ).fetchone()
            prev_quantity = prev_row['quantity'] if prev_row else 0.0
            prev_kg = (prev_row['weight_kg'] or 0.0) if prev_row else 0.0

            conn.execute("""
                INSERT INTO sales_daily
                    (sale_date, plu, plu_name, sub_group, weight_kg, quantity,
                     nominal_price, discount, rounding, sales_dollars, sales_pct)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(sale_date, plu) DO UPDATE SET
                    plu_name      = excluded.plu_name,
                    sub_group     = excluded.sub_group,
                    weight_kg     = excluded.weight_kg,
                    quantity      = excluded.quantity,
                    nominal_price = excluded.nominal_price,
                    discount      = excluded.discount,
                    rounding      = excluded.rounding,
                    sales_dollars = excluded.sales_dollars,
                    sales_pct     = excluded.sales_pct,
                    imported_at   = datetime('now','localtime')
            """, (r['sale_date'], r['plu'], r['plu_name'], r['sub_group'],
                  r['weight_kg'], r['quantity'], r['nominal_price'],
                  r['discount'], r['rounding'], r['sales_dollars'], r['sales_pct']))
            upserted += 1

            delta_quantity = r['quantity'] - prev_quantity
            delta_kg = round(r['weight_kg'] - prev_kg, 3)
            if not delta_quantity and not delta_kg:
                continue
            barcode, unit_qty = _resolve_barcode(conn, r['plu'])
            if not barcode:
                if delta_quantity:
                    unmatched += 1
                continue
            # A kg product's weighed sales come off stock as kilograms. A line
            # with no weight (e.g. a pre-pack sold each) still goes by count.
            weighed = bool(r['weight_kg'] or prev_kg) and sold_by_kg(conn, barcode)
            stock_delta = delta_kg if weighed else delta_quantity * unit_qty
            if stock_delta and _create_sale_movement(
                    conn, barcode, stock_delta, r['sale_date'], r['plu'],
                    r['plu_name'], source, r['quantity'],
                    new_total_kg=r['weight_kg'] if weighed else None):
                movements_created += 1

        conn.commit()
    finally:
        conn.release()

    print(f"  Rows upserted:                {upserted}")
    print(f"  Stock movements created:      {movements_created}")
    print(f"  Unmatched PLUs (no barcode):  {unmatched}")
    return upserted, movements_created, unmatched


# ── Public entry point ────────────────────────────────────────────────────────

def import_csv(path):
    print(f"\nImporting CSV: {os.path.basename(path)}")
    rows = parse_csv(path)
    print(f"  Parsed {len(rows)} rows")
    return _import_rows(rows, source="CSV Import")


if __name__ == "__main__":
    ensure_tables()
    paths = sys.argv[1:]
    if not paths:
        print("Usage: python3 import_sales.py <file.csv> [...]")
        sys.exit(1)
    for p in paths:
        if not os.path.exists(p):
            print(f"File not found: {p}")
            continue
        if not p.lower().endswith('.csv'):
            print(f"Unsupported file type (CSV only): {p}")
            continue
        import_csv(p)
