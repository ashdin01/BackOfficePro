"""InvoiceDetail: loading, editing lines (drafts only), payments, PDF, and its dialogs."""
from datetime import date

import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

import controllers.ar_controller as ar_ctrl
import views.ar.invoice_detail as detail_mod
from views.ar.invoice_detail import _LineDialog, _ProductPickerDialog

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


@pytest.fixture()
def boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.question.return_value = YES
    monkeypatch.setattr(detail_mod, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(detail_mod, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    return box


@pytest.fixture()
def invoice(customer_id):
    """A draft invoice: 2 x $50 (+10% GST) = $110."""
    invoice_id, number = ar_ctrl.create_invoice(customer_id, date.today())
    ar_ctrl.add_invoice_line(invoice_id, "Cider case", 2, 50.0, gst_rate=10.0)
    return {"id": invoice_id, "number": number}


def _finalise(invoice_id, status):
    """Put an invoice in a non-draft status the way the app does (PAID needs a payment)."""
    ar_ctrl.update_invoice_status(invoice_id, "SENT")
    if status == "PAID":
        ar_ctrl.record_payment(invoice_id, 110.0)
    elif status != "SENT":
        ar_ctrl.update_invoice_status(invoice_id, status)


def _open(qtbot, invoice_id, on_saved=None):
    widget = detail_mod.InvoiceDetail(invoice_id, on_saved=on_saved)
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


@pytest.fixture()
def screen(qtbot, invoice, boxes):
    saved = []
    widget = _open(qtbot, invoice["id"], on_saved=lambda: saved.append(1))
    widget.saved = saved
    return widget


def _fake_line_dialog(monkeypatch, **data):
    class Fake:
        def __init__(self, parent=None, line=None): self.line = line
        def exec(self): return QDialog.DialogCode.Accepted
        def data(self):
            base = {"barcode": "", "description": "Extra", "quantity": 1.0, "unit_price": 10.0,
                    "discount_pct": 0.0, "gst_rate": 10.0}
            base.update(data)
            return base
    monkeypatch.setattr(detail_mod, "_LineDialog", Fake)


def _line_texts(widget):
    return [[widget.table.item(r, c).text() for c in range(widget.table.columnCount())]
            for r in range(widget.table.rowCount())]


class TestLoad:
    def test_header_lines_and_totals(self, screen, invoice):
        assert screen.windowTitle() == f"Invoice {invoice['number']}"
        assert "Test Customer" in screen.lbl_customer.text()
        assert _line_texts(screen) == [["Cider case", "2", "$50.00", "—", "10%", "$100.00", "$10.00", "$110.00"]]
        assert screen.lbl_total.text() == "TOTAL: $110.00" and screen.lbl_owing.text() == "OWING: $110.00"
        assert screen.status_combo.currentText() == "DRAFT" and screen.btn_add_line.isEnabled()

    def test_payments_are_listed_and_reduce_what_is_owing(self, qtbot, invoice, boxes):
        ar_ctrl.update_invoice_status(invoice["id"], "SENT")
        ar_ctrl.record_payment(invoice["id"], 40.0, method="EFT", reference="R5")
        widget = _open(qtbot, invoice["id"])
        assert widget.payments_tbl.item(0, 1).text() == "$40.00" and widget.payments_tbl.item(0, 3).text() == "R5"
        assert widget.lbl_paid.text() == "Paid: $40.00" and widget.lbl_owing.text() == "OWING: $70.00"
        assert "color:#e65100" in widget.lbl_owing.styleSheet().replace(" ", "")

    def test_a_paid_invoice_owes_nothing(self, qtbot, invoice, boxes):
        ar_ctrl.update_invoice_status(invoice["id"], "SENT")
        ar_ctrl.record_payment(invoice["id"], 110.0)
        widget = _open(qtbot, invoice["id"])
        assert widget.lbl_owing.text() == "OWING: $0.00" and not widget.btn_add_line.isEnabled()

    def test_a_discount_is_shown(self, qtbot, customer_id, boxes):
        invoice_id, _ = ar_ctrl.create_invoice(customer_id, date.today())
        ar_ctrl.add_invoice_line(invoice_id, "Deal", 1, 100.0, discount_pct=15.0)
        assert _line_texts(_open(qtbot, invoice_id))[0][3] == "15%"

    def test_an_unknown_invoice_leaves_the_screen_empty(self, qtbot, test_db, boxes):
        widget = _open(qtbot, 99999)
        assert widget._inv is None and widget.table.rowCount() == 0


class TestLines:
    def test_add_a_line(self, screen, monkeypatch):
        _fake_line_dialog(monkeypatch, description="Delivery", unit_price=20.0)
        screen._add_line()
        assert [r[0] for r in _line_texts(screen)] == ["Cider case", "Delivery"]
        assert screen.lbl_total.text() == "TOTAL: $132.00" and screen.saved == [1]

    def test_edit_a_line(self, screen, monkeypatch):
        _fake_line_dialog(monkeypatch, description="Cider case", quantity=3.0, unit_price=50.0)
        screen.table.selectRow(0)
        screen._edit_line()
        assert screen.table.item(0, 1).text() == "3" and screen.lbl_total.text() == "TOTAL: $165.00"

    def test_delete_a_line(self, screen):
        screen.table.selectRow(0)
        screen._delete_line()
        assert screen.table.rowCount() == 0 and screen.lbl_total.text() == "TOTAL: $0.00"

    def test_declining_keeps_the_line(self, screen, boxes):
        boxes.question.return_value = NO
        screen.table.selectRow(0)
        screen._delete_line()
        assert screen.table.rowCount() == 1

    def test_nothing_selected(self, screen, monkeypatch):
        _fake_line_dialog(monkeypatch)
        screen.table.setCurrentCell(-1, -1)
        screen._edit_line()
        screen._delete_line()
        assert screen.table.rowCount() == 1 and screen.saved == []

    @pytest.mark.parametrize("status", ["SENT", "PAID", "VOID"])
    def test_only_drafts_can_have_lines_edited_or_removed(self, qtbot, invoice, boxes, monkeypatch, status):
        _finalise(invoice["id"], status)
        widget = _open(qtbot, invoice["id"])
        _fake_line_dialog(monkeypatch, description="Sneaky", unit_price=1.0)
        widget.table.selectRow(0)
        widget._edit_line()
        widget._delete_line()
        assert [r[0] for r in _line_texts(widget)] == ["Cider case"]

    @pytest.mark.parametrize("status", ["SENT", "PAID", "VOID"])
    def test_the_add_line_shortcut_cannot_change_a_finalised_invoice(
            self, qtbot, invoice, boxes, monkeypatch, status):
        """The button is greyed out for these, but Ctrl+Enter calls _add_line directly."""
        _finalise(invoice["id"], status)
        widget = _open(qtbot, invoice["id"])
        _fake_line_dialog(monkeypatch, description="Sneaky", unit_price=1.0)
        widget._add_line()
        assert [r[0] for r in _line_texts(widget)] == ["Cider case"]
        assert ar_ctrl.get_invoice_by_id(invoice["id"])["total"] == 110.0


class TestStatusNotesPayments:
    def test_changing_the_status(self, screen, invoice):
        screen.status_combo.setCurrentText("SENT")
        assert ar_ctrl.get_invoice_by_id(invoice["id"])["status"] == "SENT"
        assert not screen.btn_add_line.isEnabled() and screen.saved == [1]

    def test_notes_are_saved_when_editing_finishes(self, screen, invoice):
        screen.notes_edit.setText("  Deliver Friday  ")
        screen.notes_edit.editingFinished.emit()
        assert ar_ctrl.get_invoice_by_id(invoice["id"])["notes"] == "Deliver Friday"

    def test_recording_a_payment(self, screen, invoice, monkeypatch):
        import views.ar.payment_dialog as pay_mod
        ar_ctrl.update_invoice_status(invoice["id"], "SENT")
        screen.load()
        class Fake:
            def __init__(self, invoice, parent=None): pass
            def exec(self): return QDialog.DialogCode.Accepted
            def data(self): return {"amount": 110.0, "date": date.today().isoformat(),
                                    "method": "EFT", "reference": "X1", "notes": ""}
        monkeypatch.setattr(pay_mod, "PaymentDialog", Fake)
        screen._record_payment()
        assert screen.lbl_owing.text() == "OWING: $0.00" and screen.payments_tbl.rowCount() == 1

    def test_cancelled_payment_dialog(self, screen, monkeypatch):
        import views.ar.payment_dialog as pay_mod
        class Fake:
            def __init__(self, invoice, parent=None): pass
            def exec(self): return QDialog.DialogCode.Rejected
        monkeypatch.setattr(pay_mod, "PaymentDialog", Fake)
        screen._record_payment()
        assert screen.payments_tbl.rowCount() == 0

    def test_credit_note_for_this_invoice(self, screen, invoice, customer_id, monkeypatch):
        import views.ar.credit_note_detail as cn_mod
        made = MagicMock()
        monkeypatch.setattr(cn_mod, "CreditNoteDetail", made)
        screen._credit_note()
        assert made.call_args.kwargs == {"customer_id": customer_id, "linked_invoice_id": invoice["id"]}
        made.return_value.show.assert_called_once()


class TestPdf:
    def test_pdf_is_saved_and_opened(self, screen, boxes, monkeypatch):
        launched = []
        monkeypatch.setattr(detail_mod.subprocess, "Popen", lambda args: launched.append(args))
        monkeypatch.setattr(detail_mod.os, "name", "posix")
        monkeypatch.setattr(ar_ctrl, "generate_invoice_pdf", lambda invoice_id: "/tmp/inv.pdf")
        screen._export_pdf()
        assert launched == [["xdg-open", "/tmp/inv.pdf"]]
        assert boxes.information.call_args.args[1] == "PDF Saved"

    def test_pdf_failure_is_reported(self, screen, boxes, monkeypatch):
        def boom(invoice_id):
            raise RuntimeError("no fonts")
        monkeypatch.setattr(ar_ctrl, "generate_invoice_pdf", boom)
        screen._export_pdf()
        assert boxes.errors == ["Could not generate PDF."]


class TestLineDialog:
    @pytest.fixture()
    def dialog(self, qtbot, product_barcode, boxes):
        dlg = _LineDialog()
        qtbot.addWidget(dlg)
        return dlg

    def test_a_description_is_required(self, dialog, boxes):
        dialog._accept()
        boxes.warning.assert_called_once()
        assert dialog.result() != QDialog.DialogCode.Accepted

    def test_data_returns_what_was_entered(self, dialog):
        dialog.barcode.setText(" 123 ")
        dialog.description.setText(" Thing ")
        dialog.qty.setValue(2.5)
        dialog.unit_price.setValue(4.2)
        dialog.discount.setValue(10)
        dialog.gst_rate.setValue(0)
        dialog._accept()
        assert dialog.data() == {"barcode": "123", "description": "Thing", "quantity": 2.5,
                                 "unit_price": 4.2, "discount_pct": 10.0, "gst_rate": 0.0}

    def test_scanning_a_barcode_fills_the_line(self, dialog, product_barcode):
        dialog.barcode.setText(product_barcode)
        dialog._lookup_barcode()
        assert dialog.description.text() == "Test Product"
        assert dialog.unit_price.value() == 3.5 and dialog.gst_rate.value() == 10.0

    def test_an_unknown_or_blank_barcode_changes_nothing(self, dialog):
        dialog.description.setText("Typed")
        dialog.barcode.setText("")
        dialog._lookup_barcode()
        dialog.barcode.setText("0000000000000")
        dialog._lookup_barcode()
        assert dialog.description.text() == "Typed"

    def test_gst_free_products_set_zero_gst(self, dialog, gst_free_barcode):
        dialog.barcode.setText(gst_free_barcode)
        dialog._lookup_barcode()
        assert dialog.gst_rate.value() == 0.0

    def test_editing_an_existing_line_fills_the_form(self, qtbot, customer_id, boxes):
        invoice_id, _ = ar_ctrl.create_invoice(customer_id, date.today())
        ar_ctrl.add_invoice_line(invoice_id, "Old", 3, 9.5, discount_pct=5, gst_rate=0)
        dlg = _LineDialog(line=ar_ctrl.get_invoice_lines(invoice_id)[0])
        qtbot.addWidget(dlg)
        assert dlg.windowTitle() == "Edit Line" and dlg.description.text() == "Old"
        assert (dlg.qty.value(), dlg.unit_price.value(), dlg.discount.value(), dlg.gst_rate.value()) == (3, 9.5, 5, 0)

    def test_browsing_for_a_product(self, dialog, product_barcode, monkeypatch):
        class Fake:
            def __init__(self, parent=None): pass
            def exec(self): return QDialog.DialogCode.Accepted
            def selected_product(self):
                return {"barcode": product_barcode, "description": "Picked", "sell_price": 8.0, "tax_rate": 0}
        monkeypatch.setattr(detail_mod, "_ProductPickerDialog", Fake)
        dialog._open_picker()
        assert (dialog.barcode.text(), dialog.description.text(), dialog.unit_price.value()) == (
            product_barcode, "Picked", 8.0)


class TestProductPicker:
    @pytest.fixture()
    def picker(self, qtbot, product_barcode, gst_free_barcode):
        dlg = _ProductPickerDialog()
        qtbot.addWidget(dlg)
        return dlg

    def test_lists_active_products(self, picker):
        assert picker.table.rowCount() == 2 and picker.lbl_count.text() == "2 product(s)"
        assert picker.table.currentRow() == 0

    def test_search_by_name_or_barcode(self, picker, gst_free_barcode):
        picker.search.setText("gst free")
        picker._filter()
        assert picker.table.rowCount() == 1
        picker.search.setText(gst_free_barcode[:6])
        picker._filter()
        assert picker.table.rowCount() == 2
        picker.search.setText("")
        picker._filter()
        assert picker.table.rowCount() == 2

    def test_picking_returns_the_product(self, picker, product_barcode):
        picker.table.selectRow(next(r for r in range(picker.table.rowCount())
                                    if picker.table.item(r, 0).text() == product_barcode))
        picker._pick()
        assert picker.selected_product()["barcode"] == product_barcode
        assert picker.result() == QDialog.DialogCode.Accepted

    def test_picking_with_nothing_selected(self, picker):
        picker.table.setCurrentCell(-1, -1)
        picker._pick()
        assert picker.selected_product() is None
