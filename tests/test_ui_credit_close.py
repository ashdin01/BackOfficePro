"""CreditClose (views/purchase_orders/credit_close.py): confirming a supplier return."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtWidgets import QApplication, QMessageBox

import controllers.purchase_order_controller as po_ctrl
import views.purchase_orders.credit_close as close_mod


def _soh(db_conn, barcode):
    row = db_conn.execute("SELECT quantity FROM stock_on_hand WHERE barcode=?", (barcode,)).fetchone()
    return row[0] if row else None


@pytest.fixture()
def return_po(db_conn, supplier_id, product_barcode):
    """A SENT return of 6 units ($2.00 each) of a product with 10 on hand."""
    db_conn.execute("INSERT INTO stock_on_hand (barcode, quantity) VALUES (?, 10)", (product_barcode,))
    db_conn.commit()
    po_id = po_ctrl.create_po(supplier_id, po_type="RO")
    po_ctrl.update_po_status(po_id, "SENT")
    po_ctrl.add_po_line(po_id, product_barcode, "Test Product", 6, unit_cost=2.00)
    return po_id


@pytest.fixture()
def boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.question.return_value = QMessageBox.StandardButton.Yes
    monkeypatch.setattr(close_mod, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(close_mod, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    return box


@pytest.fixture()
def screen(qtbot, return_po, boxes):
    saved = []
    widget = close_mod.CreditClose(return_po, on_save=lambda: saved.append(1))
    widget.saved = saved
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _spin(widget, row=0):
    return widget.table.cellWidget(row, 2)


class TestLoad:
    def test_header_and_defaults_to_returning_everything(self, screen):
        assert "Credit / Return" in screen.header.text() and "Test Supplier" in screen.header.text()
        assert screen.table.rowCount() == 1
        assert _spin(screen).value() == -6 and _spin(screen).minimum() == -6 and _spin(screen).maximum() == 0
        assert screen.table.item(0, 4).text() == "-$12.00"
        assert "-$12.00" in screen.total_label.text()

    def test_changing_a_quantity_updates_the_value_and_total(self, screen):
        _spin(screen).setValue(-2)
        assert screen.table.item(0, 4).text() == "-$4.00"
        assert "-$4.00" in screen.total_label.text()
        _spin(screen).setValue(0)
        assert screen.table.item(0, 4).text() == "$0.00"

    def test_fill_all_returns_the_whole_quantity_again(self, screen):
        _spin(screen).setValue(0)
        screen._fill_all()
        assert _spin(screen).value() == -6

    def test_carton_orders_show_units(self, qtbot, db_conn, supplier_id, product_barcode, boxes):
        """A credit note (carton mode) of 2 cartons of 6 returns up to 12 units."""
        po_id = po_ctrl.create_po(supplier_id, po_type="CN")
        po_ctrl.update_po_status(po_id, "SENT")
        po_ctrl.add_po_line(po_id, product_barcode, "Test Product", 2, unit_cost=2.00, pack_qty=6)
        widget = close_mod.CreditClose(po_id)
        qtbot.addWidget(widget)
        assert _spin(widget).minimum() == -12


class TestConfirm:
    def test_closing_the_return_takes_stock_off_and_logs_it(
            self, screen, return_po, product_barcode, boxes, db_conn):
        screen._confirm()
        assert po_ctrl.get_po_by_id(return_po)["status"] == "CLOSED"
        assert _soh(db_conn, product_barcode) == 4
        move = db_conn.execute(
            "SELECT movement_type, quantity FROM stock_movements WHERE barcode=?",
            (product_barcode,)).fetchone()
        assert (move[0], move[1]) == ("RETURN", -6)
        assert screen.saved == [1]
        boxes.information.assert_called_once()
        assert not screen.isVisible()

    def test_a_partial_return(self, screen, return_po, product_barcode, db_conn):
        _spin(screen).setValue(-2)
        screen._confirm()
        assert _soh(db_conn, product_barcode) == 8

    def test_all_zero_quantities_are_refused(self, screen, return_po, boxes):
        _spin(screen).setValue(0)
        screen._confirm()
        boxes.warning.assert_called_once()
        assert po_ctrl.get_po_by_id(return_po)["status"] == "SENT"

    def test_declining_changes_nothing(self, screen, return_po, product_barcode, boxes, db_conn):
        boxes.question.return_value = QMessageBox.StandardButton.No
        screen._confirm()
        assert po_ctrl.get_po_by_id(return_po)["status"] == "SENT"
        assert _soh(db_conn, product_barcode) == 10 and screen.saved == []

    def test_an_already_closed_return_cannot_be_closed_twice(
            self, screen, return_po, product_barcode, boxes, db_conn):
        screen._confirm()
        boxes.warning.reset_mock()
        screen._confirm()
        boxes.warning.assert_called_once()
        assert _soh(db_conn, product_barcode) == 4          # stock only reduced once

    def test_a_failure_is_reported_and_nothing_changes(
            self, screen, return_po, product_barcode, boxes, monkeypatch, db_conn):
        def boom(*args):
            raise RuntimeError("database is locked")
        monkeypatch.setattr(po_ctrl, "close_credit_atomic", boom)
        screen._confirm()
        assert boxes.errors == ["Close failed — no changes were saved."]
        assert screen.saved == [] and _soh(db_conn, product_barcode) == 10
