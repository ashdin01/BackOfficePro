"""PLU management queries for the products table."""
from database.connection import db_conn


def get_all_plu() -> list:
    """All products that have a PLU assigned, ordered by PLU numerically then barcode."""
    with db_conn() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT p.barcode, p.plu, p.description, p.active,
                   d.name AS dept_name, s.name AS supplier_name
            FROM products p
            LEFT JOIN departments d ON d.id = p.department_id
            LEFT JOIN suppliers   s ON s.id = p.supplier_id
            WHERE p.plu IS NOT NULL AND p.plu != ''
            ORDER BY CAST(p.plu AS INTEGER), p.barcode
        """).fetchall()]


def get_duplicate_plu_groups() -> list:
    """
    All products sharing a PLU with at least one other product.
    Grouped by PLU; within a group sorted by active desc then barcode.
    """
    with db_conn() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT p.plu, p.barcode, p.description, p.active,
                   d.name AS dept_name, s.name AS supplier_name
            FROM products p
            LEFT JOIN departments d ON d.id = p.department_id
            LEFT JOIN suppliers   s ON s.id = p.supplier_id
            WHERE p.plu IN (
                SELECT plu FROM products
                WHERE plu IS NOT NULL AND plu != ''
                GROUP BY plu HAVING COUNT(*) > 1
            )
            ORDER BY CAST(p.plu AS INTEGER), p.active DESC, p.barcode
        """).fetchall()]


def get_plu_map_conflicts() -> list:
    """
    Barcodes where plu_barcode_map.plu differs from products.plu.
    Returns list of dicts with keys: map_plu, barcode, prod_plu, description.
    """
    with db_conn() as conn:
        return [dict(r) for r in conn.execute("""
            SELECT m.plu AS map_plu, m.barcode, p.plu AS prod_plu, p.description
            FROM plu_barcode_map m
            JOIN products p ON p.barcode = m.barcode
            WHERE p.plu IS NOT NULL AND p.plu != ''
              AND CAST(p.plu AS INTEGER) != m.plu
            ORDER BY m.plu
        """).fetchall()]


def check_plu_free(conn, plu, barcode) -> str:
    """
    Return plu trimmed, or '' for none. A PLU belongs to one product only,
    active or not; '0759' and '759' are the same PLU.
    Raises ValueError if another product already has it.
    """
    plu = str(plu).strip() if plu is not None else ''
    if plu in ('', '0'):
        return plu
    key = int(plu) if plu.isascii() and plu.isdigit() else plu
    row = conn.execute(
        "SELECT description, active FROM products WHERE barcode != ? "
        "AND TRIM(COALESCE(plu, '')) NOT IN ('', '0') "
        "AND (CASE WHEN TRIM(plu) GLOB '*[^0-9]*' THEN TRIM(plu) "
        "ELSE CAST(TRIM(plu) AS INTEGER) END) = ?",
        (barcode, key)
    ).fetchone()
    if row:
        inactive = '' if row['active'] else ' (inactive)'
        raise ValueError(f"PLU {plu} is already assigned to {row['description']}{inactive}.")
    return plu


def move_plu_mapping(conn, barcode, old_plu, new_plu) -> None:
    """
    Keep plu_barcode_map, which sales imports read first, in step when a
    product's PLU changes. Other PLUs matched to the same product by hand are
    left alone. Uses the caller's connection; no commit.
    """
    def number(plu):
        plu = str(plu or '').strip()
        return int(plu) if plu.isascii() and plu.isdigit() and int(plu) else None

    old, new = number(old_plu), number(new_plu)
    if old == new:
        return
    if old is not None:
        conn.execute("DELETE FROM plu_barcode_map WHERE plu=? AND barcode=?", (old, barcode))
    if new is not None:
        conn.execute(
            "INSERT INTO plu_barcode_map(plu, barcode) VALUES(?,?) "
            "ON CONFLICT(plu) DO UPDATE SET barcode=excluded.barcode, "
            "mapped_at=CURRENT_TIMESTAMP", (new, barcode))


def set_plu(barcode, new_plu) -> None:
    """
    Assign a PLU to a product. new_plu may be a string or int; pass '' or None to clear.
    Raises ValueError if new_plu is already used by a different product.
    """
    with db_conn() as conn:
        new_plu = check_plu_free(conn, new_plu, barcode)
        old = conn.execute("SELECT plu FROM products WHERE barcode=?", (barcode,)).fetchone()
        if old:
            move_plu_mapping(conn, barcode, old['plu'], new_plu)
        conn.execute(
            "UPDATE products SET plu=?, updated_at=CURRENT_TIMESTAMP WHERE barcode=?",
            (new_plu or None, barcode)
        )
        conn.commit()


def find_barcode_by_plu(plu_str) -> str | None:
    """Return barcode for a product whose plu column matches plu_str, or None."""
    with db_conn() as conn:
        row = conn.execute(
            "SELECT barcode FROM products WHERE plu = ? AND active = 1 LIMIT 1",
            (str(plu_str),)
        ).fetchone()
        return row['barcode'] if row else None
