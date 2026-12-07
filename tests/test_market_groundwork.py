"""Decimal carton sizes, market sellers and cash purchases."""
import pytest

import controllers.purchase_order_controller as po_ctrl
import controllers.supplier_controller as supplier_ctrl
import database.migrations as migrations
from utils.quantity import as_qty, pack_size


@pytest.mark.parametrize("value, expected", [
    (12, 12), (12.0, 12), (12.5, 12.5), ("13.25", 13.25), (None, 0), ('', 0),
])
def test_as_qty(value, expected):
    result = as_qty(value)
    assert result == expected and type(result) is type(expected)


@pytest.mark.parametrize("value, expected", [(0, 1), (None, 1), (0.5, 0.5), (12.5, 12.5)])
def test_pack_size(value, expected):
    assert pack_size(value) == expected


def _order(supplier_id, barcode, cartons=2, pack=12.5, **kwargs):
    po_id = po_ctrl.create_po(supplier_id, **kwargs)
    po_ctrl.add_po_line(po_id, barcode, "Test Product", cartons, unit_cost=3.0, pack_qty=pack)
    return po_id, po_ctrl.get_po_lines(po_id)[0]


def _soh(db_conn, barcode):
    row = db_conn.execute("SELECT quantity FROM stock_on_hand WHERE barcode=?", (barcode,)).fetchone()
    return row['quantity'] if row else 0


def test_decimal_carton_receives_and_reverses_exactly(db_conn, supplier_id, product_barcode):
    po_id, line = _order(supplier_id, product_barcode)
    assert line['pack_qty'] == 12.5
    po_ctrl.update_po_status(po_id, 'SENT')
    before = _soh(db_conn, product_barcode)
    po = po_ctrl.get_po_by_id(po_id)
    po_ctrl.receive_po_atomic(po_id, po['po_number'], [{
        'line_id': line['id'], 'barcode': product_barcode, 'new_received_qty': 2,
        'actual_cost': 3.0, 'unit_cost': 3.0, 'is_promo': False, 'qty_units': 25.0,
    }, ], 'RECEIVED', supplier_invoice_number='1')
    assert _soh(db_conn, product_barcode) == before + 25
    po_ctrl.reverse_po(po_id)
    assert _soh(db_conn, product_barcode) == before


def test_half_units_are_not_truncated(db_conn, supplier_id, product_barcode):
    po_id, line = _order(supplier_id, product_barcode, cartons=1)
    po_ctrl.update_po_status(po_id, 'SENT')
    before = _soh(db_conn, product_barcode)
    po = po_ctrl.get_po_by_id(po_id)
    po_ctrl.receive_po_atomic(po_id, po['po_number'], [{
        'line_id': line['id'], 'barcode': product_barcode, 'new_received_qty': 1,
        'actual_cost': None, 'unit_cost': None, 'is_promo': False, 'qty_units': 12.5,
    }], 'RECEIVED')
    assert _soh(db_conn, product_barcode) == before + 12.5
    assert po_ctrl.get_po_lines(po_id)[0]['received_units'] == 12.5


def _cash_supplier_id(db_conn):
    migrations.migrate_v84(db_conn)
    return db_conn.execute("SELECT id FROM suppliers WHERE code='CASH'").fetchone()['id']


def test_migration_seeds_one_cash_supplier(db_conn):
    first = _cash_supplier_id(db_conn)
    assert _cash_supplier_id(db_conn) == first
    assert supplier_ctrl.get_by_id(first)['trades_at_market'] == 1


def test_cash_order_shows_and_searches_by_seller_name(db_conn, product_barcode):
    cash = _cash_supplier_id(db_conn)
    po_id, _ = _order(cash, product_barcode, vendor_name="  Joe's Herbs ")
    assert po_ctrl.get_po_by_id(po_id)['supplier_name'] == "CASH – Joe's Herbs"
    assert po_ctrl.get_vendor_names() == ["Joe's Herbs"]
    import models.purchase_order as po_model
    found = po_model.get_all(supplier_search="joe")
    assert [r['id'] for r in found] == [po_id]


def test_vendor_name_ignored_for_ordinary_supplier(supplier_id, product_barcode):
    po_id, _ = _order(supplier_id, product_barcode, vendor_name="Someone")
    assert po_ctrl.get_po_by_id(po_id)['supplier_name'] == 'Test Supplier'


def test_market_tick_saved_and_kept_when_not_passed(supplier_id):
    supplier_ctrl.update(supplier_id, 'TST', 'Test Supplier', trades_at_market=1)
    assert supplier_ctrl.get_by_id(supplier_id)['trades_at_market'] == 1
    supplier_ctrl.update(supplier_id, 'TST', 'Test Supplier')
    assert supplier_ctrl.get_by_id(supplier_id)['trades_at_market'] == 1


@pytest.mark.parametrize("line, fallback, expected", [
    (12.5, 10, 12.5),   # size recorded on the line wins
    (1, 10, 10),        # older lines hold 1: use the product's size
    (6, 1, 6),
])
def test_line_pack_size(line, fallback, expected):
    from utils.quantity import line_pack_size
    assert line_pack_size(line, fallback) == expected
