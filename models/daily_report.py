"""Queries behind the daily sales report email."""
from database.connection import db_conn


def get_lines(sale_date: str) -> list[dict]:
    """One row per PLU sold on sale_date, with the product it maps to.

    A PLU that belongs to a selling unit (a half, a 6-pack) also carries the
    main product's cost and tax rate, which is what it is costed from.
    """
    with db_conn() as conn:
        rows = conn.execute("""
            SELECT sd.plu, sd.plu_name,
                   COALESCE(sd.quantity, 0)      AS quantity,
                   COALESCE(sd.weight_kg, 0)     AS weight_kg,
                   COALESCE(sd.sales_dollars, 0) AS sales_inc,
                   p.barcode, p.description, p.unit, p.variable_weight,
                   p.cost_price, p.tax_rate,
                   su.unit_qty, su.packaging_cost,
                   mp.cost_price AS master_cost, mp.tax_rate AS master_tax,
                   COALESCE(md.name, d.name) AS department
            FROM sales_daily sd
            LEFT JOIN plu_barcode_map pbm        ON sd.plu = CAST(pbm.plu AS TEXT)
            LEFT JOIN products p                 ON p.barcode = pbm.barcode
            LEFT JOIN departments d              ON d.id = p.department_id
            LEFT JOIN product_selling_units su   ON su.barcode = p.barcode AND su.active = 1
            LEFT JOIN products mp                ON mp.barcode = su.master_barcode
            LEFT JOIN departments md             ON md.id = mp.department_id
            WHERE sd.sale_date = ?
        """, (sale_date,)).fetchall()
        return [dict(r) for r in rows]


def get_sales_total(date_from: str, date_to: str) -> float | None:
    """Sales inc. GST between two dates inclusive, or None if nothing is on file."""
    with db_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(sales_dollars), 0) AS total"
            " FROM sales_daily WHERE sale_date BETWEEN ? AND ?", (date_from, date_to)).fetchone()
        return float(row["total"]) if row["n"] else None


def get_customers(sale_date: str) -> int | None:
    """Customer count from the hourly import, or None if that day has not been imported."""
    with db_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(customers), 0) AS total"
            " FROM sales_hourly WHERE sale_date = ?", (sale_date,)).fetchone()
        return int(row["total"]) if row["n"] else None


def get_import_status(sale_date: str) -> dict | None:
    """The ATRIA import log row for sale_date ({status, row_count, error_message}), or None."""
    with db_conn() as conn:
        row = conn.execute(
            "SELECT status, row_count, error_message FROM atria_import_log WHERE sale_date = ?",
            (sale_date,)).fetchone()
        return dict(row) if row else None


def get_latest_sale_date() -> str | None:
    with db_conn() as conn:
        row = conn.execute("SELECT MAX(sale_date) FROM sales_daily").fetchone()
        return row[0] if row else None


def claim(key: str, sale_date: str) -> bool:
    """Atomically record sale_date under settings `key`. False if it is already
    recorded, so only one of two processes running at once gets to send."""
    with db_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, '')", (key,))
        cur = conn.execute(
            "UPDATE settings SET value = ? WHERE key = ? AND COALESCE(value, '') <> ?",
            (sale_date, key, sale_date))
        conn.commit()
        return cur.rowcount == 1


def release(key: str, sale_date: str) -> None:
    """Undo a claim whose email could not be sent, so a later run retries it."""
    with db_conn() as conn:
        conn.execute("UPDATE settings SET value = '' WHERE key = ? AND value = ?", (key, sale_date))
        conn.commit()
