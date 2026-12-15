"""PO lifecycle: received orders stay active until closed; received_at is recorded."""
from datetime import date

import pytest

import controllers.purchase_order_controller as po_ctrl
import models.po_lines as lines_model
import models.report as report_model
from database.migrations import migrate_v89


def _order(supplier_id, barcode, po_type='PO'):
    po_id = po_ctrl.create_po(supplier_id, po_type=po_type)
    po_ctrl.update_po_status(po_id, 'SENT')
    lines_model.add(po_id, barcode, 'Test Product', 10, 2.00, '', 1)
    return po_id


def _receive(po_id, barcode, units=10, status='RECEIVED'):
    line = lines_model.get_by_po(po_id)[0]
    po_ctrl.receive_po_atomic(po_id, po_ctrl.get_po_by_id(po_id)['po_number'], [{
        'line_id': line['id'], 'barcode': barcode, 'new_received_qty': units,
        'actual_cost': 2.00, 'unit_cost': 2.00, 'is_promo': False,
        'qty_units': units}], status)


def _purchases():
    today = date.today().isoformat()
    return report_model.get_gst_report(today, today)['purchases']


def _get(po_id):
    return dict(po_ctrl.get_po_by_id(po_id))


def test_receipt_records_first_received_date(
        test_db, supplier_id, product_barcode, db_conn):
    po_id = _order(supplier_id, product_barcode)
    _receive(po_id, product_barcode, 4, 'PARTIAL')
    assert _get(po_id)['received_at']
    db_conn.execute("UPDATE purchase_orders SET received_at='2026-01-01 00:00:00'"
                    " WHERE id=?", (po_id,))
    db_conn.commit()
    _receive(po_id, product_barcode, 6)
    assert _get(po_id)['received_at'] == '2026-01-01 00:00:00'


def test_gst_counts_a_receipt_before_and_after_closing(
        test_db, supplier_id, product_barcode):
    po_id = _order(supplier_id, product_barcode)
    _receive(po_id, product_barcode)
    before = _purchases()
    assert any(before.values())
    po_ctrl.close_po(po_id)
    assert _purchases() == before


@pytest.mark.parametrize('status', ['SENT', 'CLOSED', 'CANCELLED'])
def test_only_received_orders_can_be_closed(
        test_db, supplier_id, product_barcode, status):
    po_id = _order(supplier_id, product_barcode)
    po_ctrl.update_po_status(po_id, status)
    with pytest.raises(ValueError):
        po_ctrl.close_po(po_id)


def test_closed_order_can_be_reversed(test_db, supplier_id, product_barcode):
    po_id = _order(supplier_id, product_barcode)
    _receive(po_id, product_barcode)
    po_ctrl.close_po(po_id)
    po_ctrl.reverse_po(po_id)
    assert _get(po_id)['status'] == 'SENT' and _get(po_id)['received_at'] is None


def test_closed_credit_return_cannot_be_reversed(test_db, supplier_id, product_barcode):
    po_id = _order(supplier_id, product_barcode, po_type='RO')
    po_ctrl.update_po_status(po_id, 'CLOSED')
    with pytest.raises(ValueError):
        po_ctrl.reverse_po(po_id)


def test_migration_closes_archived_orders_and_backfills_dates(
        test_db, supplier_id, product_barcode, db_conn):
    received = _order(supplier_id, product_barcode)
    _receive(received, product_barcode)
    held = _order(supplier_id, product_barcode)
    _receive(held, product_barcode)
    unlogged = _order(supplier_id, product_barcode)
    _receive(unlogged, product_barcode)
    # Look numbers up first: a lookup mid-setup would roll back the pending writes.
    logged_no, unlogged_no = _get(received)['po_number'], _get(unlogged)['po_number']
    db_conn.execute("UPDATE purchase_orders SET received_at=NULL")
    db_conn.execute("UPDATE purchase_orders SET held_open=1 WHERE id=?", (held,))
    db_conn.execute("UPDATE stock_movements SET created_at='2026-02-03 01:02:03'"
                    " WHERE reference=?", (logged_no,))
    db_conn.execute("DELETE FROM stock_movements WHERE reference=?",
                    (unlogged_no,))
    db_conn.execute("UPDATE purchase_orders SET updated_at='2026-03-04 05:06:07'"
                    " WHERE id=?", (unlogged,))
    db_conn.commit()

    migrate_v89(db_conn)

    assert _get(received)['status'] == 'CLOSED'
    assert _get(received)['received_at'] == '2026-02-03 01:02:03'
    assert _get(held)['status'] == 'RECEIVED' and _get(held)['received_at']
    assert _get(unlogged)['received_at'] == '2026-03-04 05:06:07'


@pytest.mark.parametrize('status', ['PARTIAL', 'RECEIVED'])
def test_order_with_received_stock_cannot_be_cancelled(
        test_db, supplier_id, product_barcode, status):
    po_id = _order(supplier_id, product_barcode)
    _receive(po_id, product_barcode, 4, status)
    with pytest.raises(ValueError):
        po_ctrl.cancel_po(po_id)
    assert _get(po_id)['status'] == status


def test_reversed_order_can_be_cancelled(test_db, supplier_id, product_barcode):
    po_id = _order(supplier_id, product_barcode)
    _receive(po_id, product_barcode)
    po_ctrl.reverse_po(po_id)
    po_ctrl.cancel_po(po_id)
    assert _get(po_id)['status'] == 'CANCELLED'


def test_cleanup_keeps_cancelled_order_with_received_stock(
        test_db, supplier_id, product_barcode, db_conn):
    """Orders cancelled before cancelling was blocked keep their lines."""
    po_id = _order(supplier_id, product_barcode)
    _receive(po_id, product_barcode, 4, 'PARTIAL')
    db_conn.execute("UPDATE purchase_orders SET status='CANCELLED',"
                    " updated_at=datetime('now', '-2 days') WHERE id=?", (po_id,))
    db_conn.commit()
    assert po_ctrl.cleanup_old_pos() == 0
    assert lines_model.get_by_po(po_id)


@pytest.mark.parametrize('screen', ['list', 'detail'])
def test_screens_refuse_to_cancel_after_a_receipt(
        qtbot, test_db, supplier_id, product_barcode, monkeypatch, screen):
    from PyQt6.QtWidgets import QMessageBox
    from views.purchase_orders.po_detail import PODetail
    from views.purchase_orders.po_list import POList
    po_id = _order(supplier_id, product_barcode)
    _receive(po_id, product_barcode, 4, 'PARTIAL')
    shown = []
    monkeypatch.setattr(QMessageBox, 'information', lambda *a, **k: shown.append(a[1]))
    if screen == 'list':
        view = POList()
        view.active_table.selectRow(0)
    else:
        view = PODetail(po_id=po_id)
    qtbot.addWidget(view)
    view._cancel_po()
    assert shown == ['Cannot Cancel']
    assert _get(po_id)['status'] == 'PARTIAL'
