"""Widget regression tests for POList (views/purchase_orders/po_list.py) —
the main Purchase Orders screen: active/archive tabs, and the guard clauses
around receiving, updating, cancelling, and force-closing an order.

Requires pytest-qt (installed) and a live display (DISPLAY=:0).
"""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QMessageBox

import controllers.purchase_order_controller as po_ctrl


def _make_po(supplier_id, status='DRAFT', po_type='PO'):
    po_id = po_ctrl.create_po(supplier_id, po_type=po_type)
    if status != 'DRAFT':
        po_ctrl.update_po_status(po_id, status)
    return po_id


def _select_row(table, po_id):
    for r in range(table.rowCount()):
        if table.item(r, 0).data(Qt.ItemDataRole.UserRole) == po_id:
            table.selectRow(r)
            return
    raise AssertionError(f"po_id {po_id} not found in table")


@pytest.fixture()
def po_list_view(qtbot, test_db, supplier_id):
    from views.purchase_orders.po_list import POList
    widget = POList()
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _mock_qmessagebox(monkeypatch, question_return=None, warning_return=None):
    import views.purchase_orders.po_list as _mod
    mock_mb = MagicMock(spec=QMessageBox)
    mock_mb.StandardButton = QMessageBox.StandardButton
    if question_return is not None:
        mock_mb.question.return_value = question_return
    if warning_return is not None:
        mock_mb.warning.return_value = warning_return
    monkeypatch.setattr(_mod, 'QMessageBox', mock_mb)
    return mock_mb


# ── Startup cleanup ───────────────────────────────────────────────────────────

class TestStartupCleanup:
    def test_cleanup_called_on_construction(self, qtbot, test_db, monkeypatch):
        spy = MagicMock(wraps=po_ctrl.cleanup_old_pos)
        monkeypatch.setattr(po_ctrl, 'cleanup_old_pos', spy)
        from views.purchase_orders.po_list import POList
        w = POList()
        qtbot.addWidget(w)
        spy.assert_called_once()

    def test_cleanup_failure_does_not_crash_widget(self, qtbot, test_db, monkeypatch):
        monkeypatch.setattr(
            po_ctrl, 'cleanup_old_pos',
            lambda: (_ for _ in ()).throw(RuntimeError("db locked")),
        )
        from views.purchase_orders.po_list import POList
        w = POList()  # must not raise
        qtbot.addWidget(w)


# ── Loading ───────────────────────────────────────────────────────────────────

class TestLoad:
    def test_active_table_lists_non_archived_pos(self, po_list_view, supplier_id):
        _make_po(supplier_id, status='SENT')
        po_list_view.load()
        assert po_list_view.active_table.rowCount() == 1

    def test_received_stays_active_until_closed(self, po_list_view, supplier_id):
        pid = _make_po(supplier_id, status='RECEIVED')
        po_list_view.load()
        assert po_list_view.active_table.rowCount() == 1
        po_ctrl.close_po(pid)
        po_list_view.load()
        assert po_list_view.active_table.rowCount() == 0

    def test_archive_tab_lists_closed_and_cancelled(self, po_list_view, supplier_id):
        _make_po(supplier_id, status='CLOSED')
        _make_po(supplier_id, status='CANCELLED')
        po_list_view._load_archive()
        assert po_list_view.archive_table.rowCount() == 2

    def test_archive_filter_narrows_to_status(self, po_list_view, supplier_id):
        _make_po(supplier_id, status='CLOSED')
        _make_po(supplier_id, status='CANCELLED')
        idx = po_list_view.archive_filter.findData('CANCELLED')
        po_list_view.archive_filter.setCurrentIndex(idx)
        assert po_list_view.archive_table.rowCount() == 1
        assert po_list_view.archive_table.item(0, 3).text() == 'CANCELLED'

    def test_archive_search_filters_by_supplier_name(
        self, po_list_view, db_conn, supplier_id
    ):
        other_id = db_conn.execute(
            "INSERT INTO suppliers (code, name) VALUES ('FORDS', 'Fords Dairy')"
        ).lastrowid
        db_conn.commit()
        _make_po(supplier_id, status='CLOSED')
        _make_po(other_id, status='CLOSED')

        po_list_view.archive_search.setText('fords')
        po_list_view._load_archive()

        assert po_list_view.archive_table.rowCount() == 1
        assert po_list_view.archive_table.item(0, 2).text() == 'Fords Dairy'

    def test_archive_search_combines_with_status_filter(
        self, po_list_view, db_conn, supplier_id
    ):
        other_id = db_conn.execute(
            "INSERT INTO suppliers (code, name) VALUES ('FORDS', 'Fords Dairy')"
        ).lastrowid
        db_conn.commit()
        _make_po(supplier_id, status='CLOSED')
        _make_po(other_id, status='CANCELLED')

        idx = po_list_view.archive_filter.findData('CANCELLED')
        po_list_view.archive_filter.setCurrentIndex(idx)
        po_list_view.archive_search.setText('fords')
        po_list_view._load_archive()

        assert po_list_view.archive_table.rowCount() == 1
        assert po_list_view.archive_table.item(0, 2).text() == 'Fords Dairy'

    def test_archive_search_no_match_returns_empty(self, po_list_view, supplier_id):
        _make_po(supplier_id, status='CLOSED')
        po_list_view.archive_search.setText('nonexistent supplier xyz')
        po_list_view._load_archive()
        assert po_list_view.archive_table.rowCount() == 0


# ── Selection helpers ─────────────────────────────────────────────────────────

class TestSelectionHelpers:
    def test_no_selection_returns_none(self, po_list_view):
        po_list_view.active_table.clearSelection()
        po_list_view.active_table.setCurrentCell(-1, -1)
        po_id, status = po_list_view._get_selected()
        assert po_id is None and status is None

    def test_selected_row_returns_id_and_status(self, po_list_view, supplier_id):
        pid = _make_po(supplier_id, status='SENT')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        got_id, status = po_list_view._get_selected()
        assert got_id == pid
        assert status == 'SENT'


# ── _open_receive guards ───────────────────────────────────────────────────────

class TestOpenReceive:
    def test_no_selection_shows_info(self, po_list_view, monkeypatch):
        po_list_view.active_table.clearSelection()
        po_list_view.active_table.setCurrentCell(-1, -1)
        mock_mb = _mock_qmessagebox(monkeypatch)
        po_list_view._open_receive()
        mock_mb.information.assert_called_once()

    def test_draft_po_cannot_be_received(self, po_list_view, supplier_id, monkeypatch):
        pid = _make_po(supplier_id, status='DRAFT')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        mock_mb = _mock_qmessagebox(monkeypatch)
        po_list_view._open_receive()
        mock_mb.information.assert_called_once()

    def test_sent_po_opens_po_receive(self, po_list_view, supplier_id, monkeypatch):
        pid = _make_po(supplier_id, status='SENT')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        import views.purchase_orders.po_receive as _recv_mod
        mock_cls = MagicMock()
        monkeypatch.setattr(_recv_mod, 'POReceive', mock_cls)
        po_list_view._open_receive()
        mock_cls.assert_called_once_with(po_id=pid, on_save=po_list_view._load)

    def test_second_call_reuses_existing_visible_window(self, po_list_view, supplier_id, monkeypatch):
        """Opening Receive twice for the same PO while the first window is
        still open must focus the existing window, not open a second one."""
        pid = _make_po(supplier_id, status='SENT')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        import views.purchase_orders.po_receive as _recv_mod
        mock_cls = MagicMock()
        mock_instance = mock_cls.return_value
        mock_instance.isVisible.return_value = True
        monkeypatch.setattr(_recv_mod, 'POReceive', mock_cls)

        po_list_view._open_receive()
        po_list_view._open_receive()

        mock_cls.assert_called_once_with(po_id=pid, on_save=po_list_view._load)
        mock_instance.raise_.assert_called_once()
        mock_instance.activateWindow.assert_called_once()

    def test_reopens_after_previous_window_closed(self, po_list_view, supplier_id, monkeypatch):
        pid = _make_po(supplier_id, status='SENT')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        import views.purchase_orders.po_receive as _recv_mod
        mock_cls = MagicMock()
        mock_instance = mock_cls.return_value
        mock_instance.isVisible.return_value = False  # closed
        monkeypatch.setattr(_recv_mod, 'POReceive', mock_cls)

        po_list_view._open_receive()
        po_list_view._open_receive()

        assert mock_cls.call_count == 2

    def test_ro_type_requires_sent_status(self, po_list_view, supplier_id, monkeypatch):
        pid = _make_po(supplier_id, status='DRAFT', po_type='RO')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        mock_mb = _mock_qmessagebox(monkeypatch)
        po_list_view._open_receive()
        mock_mb.information.assert_called_once()

    def test_ro_type_sent_opens_credit_close(self, po_list_view, supplier_id, monkeypatch):
        pid = _make_po(supplier_id, status='SENT', po_type='RO')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        import views.purchase_orders.credit_close as _cc_mod
        mock_cls = MagicMock()
        monkeypatch.setattr(_cc_mod, 'CreditClose', mock_cls)
        po_list_view._open_receive()
        mock_cls.assert_called_once_with(po_id=pid, on_save=po_list_view._load)


# ── _update_po guards ──────────────────────────────────────────────────────────

class TestUpdatePo:
    def test_no_selection_shows_info(self, po_list_view, monkeypatch):
        po_list_view.active_table.clearSelection()
        po_list_view.active_table.setCurrentCell(-1, -1)
        mock_mb = _mock_qmessagebox(monkeypatch)
        po_list_view._update_po()
        mock_mb.information.assert_called_once()

    def test_unreceived_po_blocked(self, po_list_view, supplier_id, monkeypatch):
        pid = _make_po(supplier_id, status='SENT')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        mock_mb = _mock_qmessagebox(monkeypatch)
        po_list_view._update_po()
        mock_mb.information.assert_called_once()
        assert po_ctrl.get_po_by_id(pid)['status'] == 'SENT'

    def test_partial_with_zero_received_blocked(self, po_list_view, supplier_id, monkeypatch):
        pid = _make_po(supplier_id, status='PARTIAL')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        mock_mb = _mock_qmessagebox(monkeypatch)
        po_list_view._update_po()
        mock_mb.warning.assert_called_once()
        assert po_ctrl.get_po_by_id(pid)['status'] == 'PARTIAL'

    def _part_received(self, po_list_view, supplier_id, barcode):
        pid = _make_po(supplier_id, status='SENT')
        po_ctrl.add_po_line(pid, barcode, 'Test Product', 10, unit_cost=2.00)
        line = po_ctrl.get_po_lines(pid)[0]
        po_ctrl.receive_po_atomic(
            pid, po_ctrl.get_po_by_id(pid)['po_number'],
            [{'line_id': line['id'], 'barcode': barcode, 'new_received_qty': 3,
              'actual_cost': 2.00, 'unit_cost': 2.00, 'is_promo': False, 'qty_units': 3}],
            final_status='PARTIAL',
        )
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        return pid

    def test_partial_closes_and_notes_the_shortfall(
        self, po_list_view, supplier_id, product_barcode, monkeypatch
    ):
        pid = self._part_received(po_list_view, supplier_id, product_barcode)
        monkeypatch.setattr(po_list_view, '_ask_not_supplied_reason',
                            lambda po, lines: 'Short supply')

        po_list_view._update_po()

        assert po_ctrl.get_po_by_id(pid)['status'] == 'CLOSED'
        assert po_ctrl.get_po_lines(pid)[0]['notes'] == 'NOT SUPPLIED: Short supply'
        assert po_list_view.active_table.rowCount() == 0

    def test_dismissed_reason_prompt_changes_nothing(
        self, po_list_view, supplier_id, product_barcode, monkeypatch
    ):
        pid = self._part_received(po_list_view, supplier_id, product_barcode)
        monkeypatch.setattr(po_list_view, '_ask_not_supplied_reason', lambda po, lines: None)

        po_list_view._update_po()

        assert po_ctrl.get_po_by_id(pid)['status'] == 'PARTIAL'

    @pytest.mark.parametrize("answer, status", [
        (QMessageBox.StandardButton.Yes, 'CLOSED'),
        (QMessageBox.StandardButton.No, 'RECEIVED')])
    def test_received_po_asks_before_closing(
        self, po_list_view, supplier_id, monkeypatch, answer, status
    ):
        pid = _make_po(supplier_id, status='RECEIVED')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        _mock_qmessagebox(monkeypatch, question_return=answer)

        po_list_view._update_po()

        assert po_ctrl.get_po_by_id(pid)['status'] == status


# ── _cancel_po guards ──────────────────────────────────────────────────────────

class TestCancelPo:
    def test_no_selection_shows_info(self, po_list_view, monkeypatch):
        po_list_view.active_table.clearSelection()
        po_list_view.active_table.setCurrentCell(-1, -1)
        mock_mb = _mock_qmessagebox(monkeypatch)
        po_list_view._cancel_po()
        mock_mb.information.assert_called_once()

    def test_received_po_cannot_be_cancelled(self, po_list_view, supplier_id, monkeypatch):
        """A received order is still on the Active tab but must not be cancelled."""
        pid = _make_po(supplier_id, status='RECEIVED')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        mock_mb = _mock_qmessagebox(monkeypatch)

        po_list_view._cancel_po()

        mock_mb.information.assert_called_once()
        assert po_ctrl.get_po_by_id(pid)['status'] == 'RECEIVED'

    def test_confirmed_cancel_sets_cancelled(self, po_list_view, supplier_id, monkeypatch):
        pid = _make_po(supplier_id, status='SENT')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        _mock_qmessagebox(monkeypatch, warning_return=QMessageBox.StandardButton.Yes)

        po_list_view._cancel_po()

        assert po_ctrl.get_po_by_id(pid)['status'] == 'CANCELLED'

    def test_declined_cancel_leaves_status_unchanged(self, po_list_view, supplier_id, monkeypatch):
        pid = _make_po(supplier_id, status='SENT')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        _mock_qmessagebox(monkeypatch, warning_return=QMessageBox.StandardButton.No)

        po_list_view._cancel_po()

        assert po_ctrl.get_po_by_id(pid)['status'] == 'SENT'


# ── Update-PO button enablement ────────────────────────────────────────────────

class TestOnSelectionChanged:
    def test_button_enabled_for_received(self, po_list_view, supplier_id):
        pid = _make_po(supplier_id, status='RECEIVED')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        assert po_list_view.btn_update_po.isEnabled()

    def test_button_disabled_for_sent(self, po_list_view, supplier_id):
        pid = _make_po(supplier_id, status='SENT')
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        assert not po_list_view.btn_update_po.isEnabled()

    def test_button_enabled_for_partial_with_received_lines(
        self, po_list_view, supplier_id, product_barcode
    ):
        pid = _make_po(supplier_id, status='SENT')
        po_ctrl.add_po_line(pid, product_barcode, 'Test Product', 5, unit_cost=2.00)
        line = po_ctrl.get_po_lines(pid)[0]
        po_ctrl.receive_po_atomic(
            pid, po_ctrl.get_po_by_id(pid)['po_number'],
            [{'line_id': line['id'], 'barcode': product_barcode, 'new_received_qty': 2,
              'actual_cost': 2.00, 'unit_cost': 2.00, 'is_promo': False, 'qty_units': 2}],
            final_status='PARTIAL',
        )
        po_list_view.load()
        _select_row(po_list_view.active_table, pid)
        assert po_list_view.btn_update_po.isEnabled()
