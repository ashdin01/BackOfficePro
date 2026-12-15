"""POList: opening orders, the right-click menu, the unreceived-lines prompt, the archive."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QApplication, QDialog, QLineEdit, QMenu, QPushButton

import controllers.purchase_order_controller as po_ctrl
import views.purchase_orders.po_list as list_mod


def _po(supplier_id, status="DRAFT", po_type="PO"):
    po_id = po_ctrl.create_po(supplier_id, po_type=po_type)
    if status != "DRAFT":
        po_ctrl.update_po_status(po_id, status)
    return po_id


def _receive(po_id, barcode, units, status):
    po_ctrl.add_po_line(po_id, barcode, "Test Product", 10, unit_cost=2.0)
    line = po_ctrl.get_po_lines(po_id)[0]
    po_ctrl.receive_po_atomic(po_id, po_ctrl.get_po_by_id(po_id)["po_number"], [{
        "line_id": line["id"], "barcode": barcode, "new_received_qty": units, "actual_cost": 2.0,
        "unit_cost": 2.0, "is_promo": False, "qty_units": units}], final_status=status)


@pytest.fixture()
def screen(qtbot, test_db, supplier_id):
    widget = list_mod.POList()
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _select(widget, po_id):
    widget.load()
    for r in range(widget.active_table.rowCount()):
        if widget.active_table.item(r, 0).data(Qt.ItemDataRole.UserRole) == po_id:
            widget.active_table.selectRow(r)
            return
    raise AssertionError("PO not listed")


def _menu_actions(widget, monkeypatch):
    """Open the right-click menu on the first row without blocking; return its labels."""
    shown = []
    monkeypatch.setattr(QMenu, "exec", lambda self, *a, **k: shown.extend(a.text() for a in self.actions()))
    row_rect = widget.active_table.visualRect(widget.active_table.model().index(0, 0))
    widget._show_context_menu(QPoint(row_rect.x() + 5, row_rect.y() + 5))
    return [t for t in shown if t]


class TestOpen:
    def test_received_orders_open_read_only_history(self, screen, supplier_id, monkeypatch):
        import views.purchase_orders.po_history as history_mod
        made = MagicMock()
        monkeypatch.setattr(history_mod, "POHistory", made)
        po_id = _po(supplier_id, "RECEIVED")
        _select(screen, po_id)
        screen._open()
        made.assert_called_once_with(po_id=po_id, on_close=screen.load)

    def test_other_orders_open_the_editor(self, screen, supplier_id, monkeypatch):
        import views.purchase_orders.po_detail as detail_mod
        made = MagicMock()
        monkeypatch.setattr(detail_mod, "PODetail", made)
        po_id = _po(supplier_id, "SENT")
        _select(screen, po_id)
        screen._open()
        made.assert_called_once_with(po_id=po_id, on_save=screen._load)

    def test_nothing_selected(self, screen, monkeypatch):
        import views.purchase_orders.po_detail as detail_mod
        made = MagicMock()
        monkeypatch.setattr(detail_mod, "PODetail", made)
        screen.active_table.setCurrentCell(-1, -1)
        screen._open()
        made.assert_not_called()

    def test_archived_orders_open_history(self, screen, supplier_id, monkeypatch):
        import views.purchase_orders.po_history as history_mod
        made = MagicMock()
        monkeypatch.setattr(history_mod, "POHistory", made)
        po_id = _po(supplier_id, "CLOSED")
        screen._load_archive()
        screen.archive_table.selectRow(0)
        screen._open_archive()
        made.assert_called_once_with(po_id=po_id)
        made.reset_mock()
        screen.archive_table.setCurrentCell(-1, -1)
        screen._open_archive()
        made.assert_not_called()

    def test_new_order_opens_the_create_screen(self, screen, monkeypatch):
        import views.purchase_orders.po_create as create_mod
        made = MagicMock()
        monkeypatch.setattr(create_mod, "POCreate", made)
        screen._create()
        made.assert_called_once_with(on_save=screen._load)
        made.return_value.show.assert_called_once()

    def test_switching_to_the_archive_tab_loads_it(self, screen, supplier_id):
        _po(supplier_id, "CLOSED")
        screen.tabs.setCurrentIndex(1)
        assert screen.archive_table.rowCount() == 1
        assert screen.archive_status.text() == "1 archived purchase orders"


class TestContextMenu:
    @pytest.mark.parametrize("status, expected, absent", [
        ("DRAFT", ["Open / Edit", "Cancel PO"], ["Receive Stock", "Close PO"]),
        ("SENT", ["Open / Edit", "Receive Stock", "Cancel PO"], ["Close PO"]),
    ])
    def test_unreceived_orders(self, screen, supplier_id, monkeypatch, status, expected, absent):
        _select(screen, _po(supplier_id, status))
        labels = " | ".join(_menu_actions(screen, monkeypatch))
        for text in expected:
            assert text in labels
        for text in absent:
            assert text not in labels

    def test_part_received_orders_can_be_closed_but_not_cancelled(
            self, screen, supplier_id, product_barcode, monkeypatch):
        po_id = _po(supplier_id, "SENT")
        _receive(po_id, product_barcode, 4, "PARTIAL")
        _select(screen, po_id)
        labels = " | ".join(_menu_actions(screen, monkeypatch))
        assert "Receive Stock" in labels and "Close PO" in labels and "Cancel PO" not in labels

    def test_received_orders_are_viewed_and_closed(self, screen, supplier_id, monkeypatch):
        _select(screen, _po(supplier_id, "RECEIVED"))
        labels = " | ".join(_menu_actions(screen, monkeypatch))
        assert "View" in labels and "Close PO" in labels and "Receive Stock" not in labels

    def test_return_orders_are_closed_as_credit_returns(self, screen, supplier_id, monkeypatch):
        _select(screen, _po(supplier_id, "SENT", po_type="RO"))
        assert any("Close Credit Return" in t for t in _menu_actions(screen, monkeypatch))

    def test_clicking_empty_space_shows_no_menu(self, screen, monkeypatch):
        shown = []
        monkeypatch.setattr(QMenu, "exec", lambda self, *a, **k: shown.append(1))
        screen._show_context_menu(QPoint(5, 5))
        assert shown == []


class TestNotSuppliedPrompt:
    def _ask(self, screen, monkeypatch, typed=None, accept=True):
        po = {"po_number": "PO-1", "supplier_name": "Fords"}
        lines = [{"description": "Apples", "ordered_qty": 10, "received_qty": 4}]

        def fake_exec(dlg):
            if typed is not None:
                dlg.findChild(QLineEdit).setText(typed)
            if accept:
                next(b for b in dlg.findChildren(QPushButton) if "Close PO" in b.text()).click()
                return QDialog.DialogCode.Accepted
            return QDialog.DialogCode.Rejected

        monkeypatch.setattr(QDialog, "exec", fake_exec)
        return screen._ask_not_supplied_reason(po, lines)

    def test_returns_the_typed_reason(self, screen, monkeypatch):
        assert self._ask(screen, monkeypatch, "Out of season") == "Out of season"

    def test_blank_reason_gets_a_default(self, screen, monkeypatch):
        assert self._ask(screen, monkeypatch, "   ") == "Not supplied — PO closed"

    def test_cancelling_returns_nothing(self, screen, monkeypatch):
        assert self._ask(screen, monkeypatch, "x", accept=False) is None


class TestCloseAndCancel:
    def test_close_fails_gracefully_if_the_order_changed(self, screen, supplier_id, monkeypatch):
        box = MagicMock()
        box.StandardButton = list_mod.QMessageBox.StandardButton
        box.question.return_value = box.StandardButton.Yes
        monkeypatch.setattr(list_mod, "QMessageBox", box)
        po_id = _po(supplier_id, "RECEIVED")
        _select(screen, po_id)
        po_ctrl.update_po_status(po_id, "CLOSED")        # closed elsewhere meanwhile
        screen._update_po()
        box.warning.assert_called_once()
