"""kg products have the weight sold taken off stock, not the number of weighings."""
import pytest

import models.sales_daily as sales_daily
import scripts.import_sales as import_sales

PLU = '901'


@pytest.fixture()
def mapped(db_conn, product_barcode):
    import_sales.ensure_tables()
    db_conn.execute("CREATE TABLE IF NOT EXISTS plu_barcode_map (plu INTEGER PRIMARY KEY, barcode TEXT)")
    db_conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (?, ?)", (PLU, product_barcode))
    db_conn.execute("INSERT OR REPLACE INTO stock_on_hand (barcode, quantity) VALUES (?, 100)",
                    (product_barcode,))
    db_conn.commit()
    return product_barcode


def _set_unit(db_conn, barcode, unit):
    db_conn.execute("UPDATE products SET unit=? WHERE barcode=?", (unit, barcode))
    db_conn.commit()


def _import(quantity, kg):
    import_sales._import_rows([{
        'sale_date': '2026-12-01', 'plu': PLU, 'plu_name': 'BANANAS', 'sub_group': '',
        'weight_kg': kg, 'quantity': quantity, 'nominal_price': 0, 'discount': 0,
        'rounding': 0, 'sales_dollars': 0, 'sales_pct': 0,
    }], source='test')


def _soh(db_conn, barcode):
    return db_conn.execute("SELECT quantity FROM stock_on_hand WHERE barcode=?",
                           (barcode,)).fetchone()['quantity']


@pytest.mark.parametrize("unit", ['kg', 'KG'])
def test_kg_product_deducts_weight(db_conn, mapped, unit):
    _set_unit(db_conn, mapped, unit)
    _import(16, 13.646)
    assert _soh(db_conn, mapped) == pytest.approx(86.354)


def test_reimport_tops_up_by_weight_difference_only(db_conn, mapped):
    _set_unit(db_conn, mapped, 'kg')
    _import(10, 8.0)
    _import(10, 8.0)
    assert _soh(db_conn, mapped) == pytest.approx(92)
    _import(16, 13.5)
    assert _soh(db_conn, mapped) == pytest.approx(86.5)


def test_weight_correction_with_same_count_applies(db_conn, mapped):
    _set_unit(db_conn, mapped, 'kg')
    _import(10, 8.0)
    _import(10, 7.5)
    assert _soh(db_conn, mapped) == pytest.approx(92.5)


def test_each_product_still_deducts_count(db_conn, mapped):
    _set_unit(db_conn, mapped, 'EA')
    _import(16, 13.646)
    assert _soh(db_conn, mapped) == 84


def test_kg_product_without_weight_deducts_count(db_conn, mapped):
    _set_unit(db_conn, mapped, 'kg')
    _import(3, 0)
    assert _soh(db_conn, mapped) == 97


def test_day_imported_before_change_is_not_rewritten(db_conn, mapped):
    _set_unit(db_conn, mapped, 'EA')
    _import(16, 13.646)
    _set_unit(db_conn, mapped, 'kg')
    _import(16, 13.646)
    assert _soh(db_conn, mapped) == 84


def test_backfill_uses_weight(db_conn, mapped):
    _set_unit(db_conn, mapped, 'kg')
    db_conn.execute("INSERT INTO sales_daily (sale_date, plu, plu_name, quantity, weight_kg) "
                    "VALUES ('2026-11-01', ?, 'BANANAS', 16, 13.5)", (PLU,))
    db_conn.commit()
    sales_daily.backfill_movements(PLU, mapped)
    assert _soh(db_conn, mapped) == pytest.approx(86.5)
