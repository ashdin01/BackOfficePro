"""POReceive: the price-change prompt, Enter-key flow, promo lines, weighed items,
use-by dates, charges and opening a product."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

import controllers.purchase_order_controller as po_ctrl
import views.purchase_orders.po_receive as recv_mod
from views.purchase_orders.po_receive import _PriceChangeDialog

YES = QMessageBox.StandardButton.Yes


def _po(supplier_id, lines):
    """A SENT order; lines are (barcode, description, cartons, cost)."""
    po_id = po_ctrl.create_po(supplier_id, delivery_date="2026-07-01")
    po_ctrl.update_po_status(po_id, "SENT")
    for barcode, description, cartons, cost in lines:
        po_ctrl.add_po_line(po_id, barcode, description, cartons, unit_cost=cost)
    return po_id


def _open(qtbot, po_id, on_save=None):
    widget = recv_mod.POReceive(po_id, on_save=on_save)
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


@pytest.fixture()
def boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.question.return_value = YES
    monkeypatch.setattr(recv_mod, "QMessageBox", box)
    return box


@pytest.fixture()
def two_lines(db_conn, supplier_id, product_barcode, gst_free_barcode):
    return _po(supplier_id, [(product_barcode, "Test Product", 5, 2.00),
                             (gst_free_barcode, "GST Free Product", 3, 1.50)])


class TestPriceChangeDialog:
    def _dialog(self, qtbot, is_weight=False):
        dlg = _PriceChangeDialog("930", "Cheese", 2.00, 2.50, is_weight=is_weight)
        qtbot.addWidget(dlg)
        dlg.show()
        return dlg

    def test_buttons_set_the_choice(self, qtbot):
        dlg = self._dialog(qtbot)
        dlg._btn_update.click()
        assert dlg.choice == "new" and dlg.result() == QDialog.DialogCode.Accepted
        dlg = self._dialog(qtbot)
        dlg._btn_promo.click()
        assert dlg.choice == "promo"
        dlg = self._dialog(qtbot)
        dlg._btn_cancel.click()
        assert dlg.choice is None and dlg.result() == QDialog.DialogCode.Rejected

    @pytest.mark.parametrize("key, choice", [
        (Qt.Key.Key_U, "new"), (Qt.Key.Key_P, "promo"), (Qt.Key.Key_Escape, None),
        (Qt.Key.Key_Return, "new")])
    def test_keys(self, qtbot, key, choice):
        dlg = self._dialog(qtbot)
        qtbot.keyClick(dlg, key)
        assert dlg.choice == choice

    def test_enter_acts_on_the_focused_button(self, qtbot):
        dlg = self._dialog(qtbot)
        dlg._btn_promo.setFocus()
        qtbot.keyClick(dlg, Qt.Key.Key_Return)
        assert dlg.choice == "promo"
        dlg = self._dialog(qtbot)
        dlg._btn_cancel.setFocus()
        qtbot.keyClick(dlg, Qt.Key.Key_Enter)
        assert dlg.choice is None and dlg.result() == QDialog.DialogCode.Rejected

    def test_other_keys_are_passed_on(self, qtbot):
        dlg = self._dialog(qtbot)
        qtbot.keyClick(dlg, Qt.Key.Key_Z)
        assert dlg.choice is None and dlg.isVisible()

    def test_wording_for_weighed_items(self, qtbot):
        from PyQt6.QtWidgets import QLabel
        dlg = self._dialog(qtbot, is_weight=True)
        texts = " ".join(l.text() for l in dlg.findChildren(QLabel))
        assert "per kg" in texts and "+$0.5000" in texts


class TestEnterKeyFlow:
    def _enter(self, qtbot, widget):
        qtbot.keyClick(widget, Qt.Key.Key_Return)

    def test_enter_in_quantity_moves_to_cost(self, qtbot, supplier_id, two_lines):
        screen = _open(qtbot, two_lines)
        qty, cost = screen._inputs[0][2], screen._inputs[0][3]
        qty.setFocus()
        self._enter(qtbot, qty)
        assert cost.hasFocus()

    def test_unchanged_cost_goes_straight_to_the_next_line(self, qtbot, two_lines):
        screen = _open(qtbot, two_lines)
        cost = screen._inputs[0][3]
        cost.setFocus()
        self._enter(qtbot, cost)
        assert screen._inputs[1][2].hasFocus()

    @pytest.mark.parametrize("choice, promo", [("new", False), ("promo", True)])
    def test_a_changed_cost_asks_how_to_treat_it(self, qtbot, two_lines, monkeypatch, choice, promo):
        screen = _open(qtbot, two_lines)
        cost, promo_cb = screen._inputs[0][3], screen._inputs[0][4]
        promo_cb.setChecked(not promo)
        cost.setValue(2.60)

        def fake_exec(dlg):
            dlg.choice = choice
            return QDialog.DialogCode.Accepted
        monkeypatch.setattr(_PriceChangeDialog, "exec", fake_exec)
        self._enter(qtbot, cost)
        assert promo_cb.isChecked() == promo and cost.value() == 2.60
        assert screen._inputs[1][2].hasFocus()

    def test_cancelling_puts_the_old_cost_back(self, qtbot, two_lines, monkeypatch):
        screen = _open(qtbot, two_lines)
        cost = screen._inputs[0][3]
        cost.setValue(9.99)
        monkeypatch.setattr(_PriceChangeDialog, "exec", lambda dlg: QDialog.DialogCode.Rejected)
        self._enter(qtbot, cost)
        assert cost.value() == 2.00 and cost.hasFocus()

    def test_the_last_line_has_no_next_line_to_jump_to(self, qtbot, two_lines):
        screen = _open(qtbot, two_lines)
        last_cost = screen._inputs[1][3]
        last_cost.setFocus()
        self._enter(qtbot, last_cost)          # must not raise


class TestPromoLines:
    def test_a_promo_line_is_highlighted_and_totalled_separately(self, qtbot, two_lines):
        screen = _open(qtbot, two_lines)
        qty, promo = screen._inputs[0][2], screen._inputs[0][4]
        qty.setValue(5)
        promo.setChecked(True)
        assert "promo" in screen.total_label.text() and "cost price NOT updated" in screen.total_label.text()
        amber = screen.table.item(0, 1).background().color()
        promo.setChecked(False)
        assert screen.table.item(0, 1).background().color() != amber
        assert "promo" not in screen.total_label.text()

    def test_confirming_warns_that_promo_costs_are_not_kept(self, qtbot, two_lines, boxes, monkeypatch):
        screen = _open(qtbot, two_lines)
        screen.supplier_invoice_input.setText("INV-1")
        screen._inputs[0][2].setValue(2)
        screen._inputs[0][4].setChecked(True)
        screen._confirm()
        assert "1 promo line(s)" in boxes.question.call_args.args[2]

    def test_the_promo_flag_is_sent_with_the_receipt(self, qtbot, two_lines, boxes, product_barcode, db_conn):
        screen = _open(qtbot, two_lines)
        screen.supplier_invoice_input.setText("INV-1")
        screen._inputs[0][2].setValue(2)
        screen._inputs[0][3].setValue(1.00)
        screen._inputs[0][4].setChecked(True)
        screen._confirm()
        # promo: stock arrives, but the product's cost price is left alone
        assert db_conn.execute("SELECT cost_price FROM products WHERE barcode=?",
                               (product_barcode,)).fetchone()[0] == 2.00
        assert db_conn.execute("SELECT quantity FROM stock_on_hand WHERE barcode=?",
                               (product_barcode,)).fetchone()[0] == 2


class TestWeighedItems:
    @pytest.fixture()
    def weighed_po(self, db_conn, supplier_id, product_barcode):
        db_conn.execute("UPDATE products SET variable_weight=1, unit='EA' WHERE barcode=?", (product_barcode,))
        db_conn.commit()
        return _po(supplier_id, [(product_barcode, "Cheese wheel", 2, 10.00)])

    def test_has_a_separate_weight_box_and_prices_by_weight(self, qtbot, weighed_po):
        screen = _open(qtbot, weighed_po)
        qty, weight = screen._inputs[0][2], screen._inputs[0][8]
        assert screen.table.item(0, 1).text().startswith("⚖")
        qty.setValue(2)
        weight.setValue(3.5)
        screen._inputs[0][3].setValue(10.00)
        assert screen._line_totals[0][0] == pytest.approx(35.0)       # 3.5 kg x $10, not 2 units

    def test_the_weight_is_received_with_the_units(self, qtbot, weighed_po, boxes, db_conn):
        screen = _open(qtbot, weighed_po)
        screen.supplier_invoice_input.setText("INV-9")
        screen._inputs[0][2].setValue(2)
        screen._inputs[0][8].setValue(3.5)
        receipts, all_received = screen._build_line_receipts()
        assert receipts[0]["new_received_weight"] == 3.5 and all_received

    def test_a_kg_item_is_asked_for_once(self, qtbot, db_conn, supplier_id, product_barcode):
        db_conn.execute("UPDATE products SET variable_weight=1, unit='kg' WHERE barcode=?", (product_barcode,))
        db_conn.commit()
        screen = _open(qtbot, _po(supplier_id, [(product_barcode, "Loose apples", 1, 4.00)]))
        assert screen._inputs and len(screen._kg_weighed) == 1
        screen._inputs[0][2].setValue(7.5)
        receipts, _ = screen._build_line_receipts()
        assert receipts[0]["new_received_weight"] == 7.5


class TestUseBy:
    @pytest.fixture()
    def tracked(self, db_conn, dept_id, supplier_id, product_barcode):
        db_conn.execute("INSERT INTO product_groups (department_id, code, name, track_use_by)"
                        " VALUES (?, 'DAIRY', 'Dairy', 1)", (dept_id,))
        db_conn.execute("UPDATE products SET group_id=(SELECT id FROM product_groups WHERE code='DAIRY')"
                        " WHERE barcode=?", (product_barcode,))
        db_conn.commit()
        return _po(supplier_id, [(product_barcode, "Test Product", 5, 2.00)])

    def test_a_tracked_group_asks_for_a_date_before_confirming(self, qtbot, tracked, boxes):
        screen = _open(qtbot, tracked)
        screen.supplier_invoice_input.setText("INV-1")
        screen._inputs[0][2].setValue(2)
        screen._confirm()
        message = boxes.question.call_args.args[2]
        assert "need a use-by date" in message and "Test Product" in message

    def test_ticking_track_sends_the_date(self, qtbot, tracked):
        from PyQt6.QtCore import QDate
        screen = _open(qtbot, tracked)
        _, _, qty, _, _, _, _, _, _, _, _, use_by_cb, use_by_edit = screen._inputs[0]
        qty.setValue(2)
        assert not use_by_edit.isEnabled()
        use_by_cb.setChecked(True)
        use_by_edit.setDate(QDate(2026, 12, 25))
        receipts, _ = screen._build_line_receipts()
        assert receipts[0]["use_by_date"] == "2026-12-25"

    def test_untracked_lines_send_no_date(self, qtbot, two_lines):
        screen = _open(qtbot, two_lines)
        screen._inputs[0][2].setValue(1)
        assert screen._build_line_receipts()[0][0]["use_by_date"] is None


class TestChargesAndProduct:
    def test_adding_and_removing_a_charge(self, qtbot, two_lines, monkeypatch):
        screen = _open(qtbot, two_lines)

        class FakeDialog:
            def __init__(self, parent): pass
            def exec(self): return QDialog.DialogCode.Accepted
            def data(self): return {"charge_type": "FREIGHT", "description": "Freight",
                                    "tax_rate": 10.0, "amount_inc_tax": 22.0}
        monkeypatch.setattr(recv_mod, "AddChargeDialog", FakeDialog)
        screen._add_charge()
        assert screen.charges_table.rowCount() == 1
        assert screen.charges_table.item(0, 3).data(Qt.ItemDataRole.UserRole) == 22.0
        assert "$22.00" in screen.total_label.text()
        screen.charges_table.selectRow(0)
        screen._remove_charge()
        assert screen.charges_table.rowCount() == 0 and "$22.00" not in screen.total_label.text()

    def test_cancelling_the_charge_dialog_adds_nothing(self, qtbot, two_lines, monkeypatch):
        screen = _open(qtbot, two_lines)

        class FakeDialog:
            def __init__(self, parent): pass
            def exec(self): return QDialog.DialogCode.Rejected
        monkeypatch.setattr(recv_mod, "AddChargeDialog", FakeDialog)
        screen._add_charge()
        assert screen.charges_table.rowCount() == 0

    def test_removing_with_nothing_selected(self, qtbot, two_lines):
        screen = _open(qtbot, two_lines)
        screen.charges_table.setCurrentCell(-1, -1)
        screen._remove_charge()

    def test_double_click_opens_the_product(self, qtbot, two_lines, product_barcode, monkeypatch):
        import views.products.product_edit as edit_mod
        made = MagicMock()
        monkeypatch.setattr(edit_mod, "ProductEdit", made)
        screen = _open(qtbot, two_lines)
        screen._open_product(screen.table.model().index(0, 0))
        assert made.call_args.kwargs["barcode"] == product_barcode
        made.reset_mock()
        screen._open_product(screen.table.model().index(30, 0))
        made.assert_not_called()


class TestMobileStaging:
    def test_counts_staged_on_the_phone_are_prefilled(self, qtbot, db_conn, supplier_id, product_barcode):
        po_id = _po(supplier_id, [(product_barcode, "Test Product", 5, 2.00)])
        line = po_ctrl.get_po_lines(po_id)[0]
        db_conn.execute("UPDATE po_lines SET counted_units=4, counted_use_by='2026-11-20' WHERE id=?",
                        (line["id"],))
        db_conn.commit()
        screen = _open(qtbot, po_id)
        _, _, qty, _, _, _, _, _, _, _, _, use_by_cb, use_by_edit = screen._inputs[0]
        assert qty.value() == 4 and "mobile count" in qty.toolTip()
        assert use_by_cb.isChecked() and use_by_edit.date().toString("yyyy-MM-dd") == "2026-11-20"


class TestPromoNoteStaysCurrent:
    def test_ticking_promo_updates_the_note_straight_away(self, qtbot, two_lines):
        screen = _open(qtbot, two_lines)
        screen._inputs[0][2].setValue(5)
        assert "promo" not in screen.total_label.text()
        screen._inputs[0][4].setChecked(True)
        assert "includes <b>$11.00</b> promo" in screen.total_label.text()

    def test_the_mobile_count_note_survives_the_over_receive_check(self, qtbot, db_conn, supplier_id, product_barcode):
        po_id = _po(supplier_id, [(product_barcode, "Test Product", 1, 2.00)])
        line = po_ctrl.get_po_lines(po_id)[0]
        db_conn.execute("UPDATE po_lines SET counted_units=1 WHERE id=?", (line["id"],))
        db_conn.commit()
        qty = _open(qtbot, po_id)._inputs[0][2]
        qty.setValue(3)
        assert "Over-receiving" in qty.toolTip()
        qty.setValue(1)
        assert "prefilled from mobile count" in qty.toolTip()
