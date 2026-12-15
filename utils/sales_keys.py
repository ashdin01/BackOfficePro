"""Which sales_daily PLUs count towards a product, and by how much."""

# Table expression (barcode, plu, mult): a product's own mapped PLUs, plus those
# of its selling units at the number of base units each sale uses (0.5 a half).
SALES_KEYS_SQL = """
    WITH sales_keys AS (
        SELECT barcode, plu, 1.0 AS mult FROM plu_barcode_map
        UNION ALL
        SELECT su.master_barcode, m.plu, su.unit_qty
        FROM product_selling_units su
        JOIN plu_barcode_map m ON m.barcode = su.barcode
        WHERE su.active = 1
    )
"""
