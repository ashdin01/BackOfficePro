"""Customer list, aged debtors, statements, credit notes and invoice list actions."""
from datetime import date, timedelta

import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

import controllers.ar_controller as ar_ctrl
from views.ar.invoice_list import InvoiceList


def _show(qtbot, widget):
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _invoice(customer, days_ago=0, price=100.0, qty=1, paid=0.0):
    """An invoice for qty x price (+10% GST) dated days_ago."""
    invoice_id, number = ar_ctrl.create_invoice(customer, date.today() - timedelta(days=days_ago))
    ar_ctrl.add_invoice_line(invoice_id, "Cider case", qty, price, gst_rate=10.0)
    if paid:
        ar_ctrl.record_payment(invoice_id, paid)
    return invoice_id, number


def _rows(table):
    return [[(table.item(r, c).text() if table.item(r, c) else '') for c in range(table.columnCount())]
            for r in range(table.rowCount())]


@pytest.fixture()
def boxes(monkeypatch):
    import views.ar.credit_note_detail as cn_mod
    import views.ar.statement_dialog as stmt_mod
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    errors = []
    for mod in (cn_mod, stmt_mod):
        monkeypatch.setattr(mod, "QMessageBox", box)
        monkeypatch.setattr(mod, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    return box


class TestCustomerList:
    @pytest.fixture()
    def customers(self, db_conn, customer_id):
        db_conn.execute("INSERT INTO customers (code, name, payment_terms_days, active, email)"
                        " VALUES ('OLD', 'Old Mate Cellars', 30, 0, 'old@x.example')")
        db_conn.commit()

    def test_lists_active_customers(self, qtbot, customers):
        from views.ar.customer_list import CustomerList
        view = _show(qtbot, CustomerList())
        assert [r[1] for r in _rows(view.table)] == ["Test Customer"]
        assert view.status.text() == "1 customer(s)"

    def test_inactive_customers_can_be_shown(self, qtbot, customers):
        from views.ar.customer_list import CustomerList
        view = _show(qtbot, CustomerList())
        view.chk_inactive.setChecked(True)
        assert {r[1]: r[6] for r in _rows(view.table)} == {"Test Customer": "Yes", "Old Mate Cellars": "No"}

    def test_search_matches_any_word_of_name_code_or_email(self, qtbot, customers):
        from views.ar.customer_list import CustomerList
        view = _show(qtbot, CustomerList())
        view.chk_inactive.setChecked(True)
        for term, expected in [("mate", 1), ("OLD", 1), ("x.example", 1), ("customer test", 1), ("zzz", 0), ("", 2)]:
            view.search.setText(term)
            view._filter()
            assert view.table.rowCount() == expected, term

    def test_add_and_edit_open_the_customer_form(self, qtbot, customers, monkeypatch):
        import views.ar.customer_list as list_mod
        made = MagicMock()
        monkeypatch.setattr(list_mod, "CustomerEdit", made)
        view = _show(qtbot, list_mod.CustomerList())
        view._add()
        assert made.call_args.kwargs["customer_id"] is None
        view.table.selectRow(0)
        view._edit()
        assert made.call_args.kwargs["customer_id"] is not None and made.call_count == 2

    def test_edit_with_nothing_selected(self, qtbot, customers, monkeypatch):
        import views.ar.customer_list as list_mod
        made = MagicMock()
        monkeypatch.setattr(list_mod, "CustomerEdit", made)
        view = _show(qtbot, list_mod.CustomerList())
        view.table.setCurrentCell(-1, -1)
        view._edit()
        made.assert_not_called()


class TestAgedDebtors:
    def test_buckets_and_total(self, qtbot, customer_id):
        from views.ar.aged_debtors import AgedDebtorsReport
        _invoice(customer_id, days_ago=0, price=100)        # not yet due: current
        _invoice(customer_id, days_ago=100, price=50)       # long overdue
        report = _show(qtbot, AgedDebtorsReport())
        [row] = _rows(report.table)
        assert row[0] == "Test Customer" and row[5] == "$165.00"
        assert row[1] == "$110.00" and row[4] == "$55.00"
        assert report.lbl_total.text() == "Total Outstanding: $165.00"
        assert report.table.item(0, 4).foreground().color().name() == "#b71c1c"

    def test_paid_invoices_are_left_out(self, qtbot, customer_id):
        from views.ar.aged_debtors import AgedDebtorsReport
        _invoice(customer_id, price=100, paid=110.0)
        report = _show(qtbot, AgedDebtorsReport())
        assert report.table.rowCount() == 0 and report.lbl_total.text() == "Total Outstanding: $0.00"

    def test_statement_opens_for_the_selected_customer(self, qtbot, customer_id, monkeypatch):
        import views.ar.statement_dialog as stmt_mod
        from views.ar.aged_debtors import AgedDebtorsReport
        _invoice(customer_id)
        made = MagicMock()
        monkeypatch.setattr(stmt_mod, "StatementDialog", made)
        report = _show(qtbot, AgedDebtorsReport())
        report.table.selectRow(0)
        report._statement()
        assert made.call_args.kwargs["customer_id"] == customer_id
        made.return_value.exec.assert_called_once()
        report.table.setCurrentCell(-1, -1)
        report._statement()
        assert made.call_args.kwargs["customer_id"] is None


class TestStatementDialog:
    @pytest.fixture()
    def dialog(self, qtbot, customer_id, boxes, monkeypatch):
        import views.ar.statement_dialog as stmt_mod
        launched = []
        monkeypatch.setattr(stmt_mod.subprocess, "Popen", lambda args: launched.append(args))
        monkeypatch.setattr(stmt_mod.os, "name", "posix")
        dlg = stmt_mod.StatementDialog(customer_id=customer_id)
        qtbot.addWidget(dlg)
        dlg.launched = launched
        return dlg

    def test_customer_is_preselected(self, dialog, customer_id):
        assert dialog.cust_combo.currentData() == customer_id
        assert dialog.date_from.date().day() == 1

    def test_generates_and_opens_the_pdf(self, dialog, boxes, monkeypatch):
        calls = []
        monkeypatch.setattr(ar_ctrl, "generate_statement_pdf",
                            lambda cid, a, b: calls.append((cid, a, b)) or "/tmp/stmt.pdf")
        dialog._generate()
        assert len(calls) == 1 and calls[0][1] <= calls[0][2]
        assert dialog.launched == [["xdg-open", "/tmp/stmt.pdf"]]
        assert dialog.result() == QDialog.DialogCode.Accepted

    def test_from_must_not_be_after_to(self, dialog, boxes, monkeypatch):
        dialog.date_from.setDate(QDate.currentDate().addDays(1))
        called = []
        monkeypatch.setattr(ar_ctrl, "generate_statement_pdf", lambda *a: called.append(1))
        dialog._generate()
        boxes.warning.assert_called_once()
        assert called == []

    def test_a_failure_is_reported(self, dialog, boxes, monkeypatch):
        def boom(*a):
            raise RuntimeError("no fonts")
        monkeypatch.setattr(ar_ctrl, "generate_statement_pdf", boom)
        dialog._generate()
        assert boxes.errors == ["Could not generate statement PDF."]
        assert dialog.launched == []


class TestCreditNote:
    def test_prefills_from_the_linked_invoice(self, qtbot, customer_id, boxes):
        from views.ar.credit_note_detail import CreditNoteDetail
        invoice_id, number = _invoice(customer_id, qty=2, price=50)
        screen = _show(qtbot, CreditNoteDetail(customer_id, linked_invoice_id=invoice_id))
        assert number in screen.lbl_inv.text()
        assert _rows(screen.table) == [["Cider case", "2", "$50.00", "$10.00", "$110.00"]]
        assert screen.lbl_total.text() == "Total Credit: $110.00"

    def test_a_reason_is_required(self, qtbot, customer_id, boxes):
        from views.ar.credit_note_detail import CreditNoteDetail
        screen = _show(qtbot, CreditNoteDetail(customer_id))
        screen._issue()
        boxes.warning.assert_called_once()
        assert screen._cn_id is None

    def test_issuing_creates_the_credit_note(self, qtbot, customer_id, boxes):
        from views.ar.credit_note_detail import CreditNoteDetail
        invoice_id, _ = _invoice(customer_id)
        screen = _show(qtbot, CreditNoteDetail(customer_id, linked_invoice_id=invoice_id))
        screen.reason.setPlainText("  Bottles damaged  ")
        screen._issue()
        assert screen.lbl_cn.text() == "Credit Note CN-00001" and not screen.btn_issue.isEnabled()
        stored = ar_ctrl.get_credit_note_by_id(screen._cn_id)
        assert (stored["reason"], stored["invoice_id"]) == ("Bottles damaged", invoice_id)

    def test_a_failure_is_reported(self, qtbot, customer_id, boxes, monkeypatch):
        from views.ar.credit_note_detail import CreditNoteDetail
        def boom(**kwargs):
            raise RuntimeError("locked")
        monkeypatch.setattr(ar_ctrl, "create_credit_note", boom)
        screen = _show(qtbot, CreditNoteDetail(customer_id))
        screen.reason.setPlainText("x")
        screen._issue()
        assert boxes.errors == ["Credit note could not be issued."] and screen.btn_issue.isEnabled()

    def test_reopening_an_issued_credit_note(self, qtbot, customer_id, boxes):
        from views.ar.credit_note_detail import CreditNoteDetail
        invoice_id, _ = _invoice(customer_id, price=20)
        cn_id, number = ar_ctrl.create_credit_note(customer_id, "Wrong item", invoice_id)
        screen = _show(qtbot, CreditNoteDetail(customer_id, cn_id=cn_id))
        assert screen.lbl_cn.text() == f"Credit Note {number}"
        assert screen.reason.toPlainText() == "Wrong item"
        assert screen.table.rowCount() == 1


class TestInvoiceListActions:
    @pytest.fixture()
    def invoices(self, customer_id):
        return {"fresh": _invoice(customer_id)[0], "paid": _invoice(customer_id, paid=110.0)[0]}

    def _patch(self, monkeypatch, module, name):
        import importlib
        made = MagicMock()
        monkeypatch.setattr(importlib.import_module(module), name, made)
        return made

    def test_status_filter_and_outstanding_total(self, qtbot, invoices):
        view = _show(qtbot, InvoiceList())
        assert "2 invoice(s)" in view.status_lbl.text() and "Outstanding: $110.00" in view.status_lbl.text()
        view.status_filter.setCurrentText("PAID")
        assert view.table.rowCount() == 1

    def test_new_invoice_form(self, qtbot, invoices, monkeypatch):
        made = self._patch(monkeypatch, "views.ar.invoice_detail", "InvoiceDetail")
        view = _show(qtbot, InvoiceList())
        view._new_invoice()
        assert made.call_args.kwargs["invoice_id"] is None

    def test_open_the_selected_invoice(self, qtbot, invoices, monkeypatch):
        made = self._patch(monkeypatch, "views.ar.invoice_detail", "InvoiceDetail")
        view = _show(qtbot, InvoiceList())
        view.table.setCurrentCell(-1, -1)
        view._open()
        made.assert_not_called()
        view.table.selectRow(0)
        view._open()
        assert made.call_args.kwargs["invoice_id"] in invoices.values()

    def test_other_screens_open(self, qtbot, invoices, monkeypatch):
        aged = self._patch(monkeypatch, "views.ar.aged_debtors", "AgedDebtorsReport")
        customers = self._patch(monkeypatch, "views.ar.customer_list", "CustomerList")
        view = _show(qtbot, InvoiceList())
        view._aged_debtors()
        view._open_customers()
        aged.return_value.show.assert_called_once()
        customers.return_value.show.assert_called_once()

    def test_reconciling_opens_a_session_after_a_successful_import(self, qtbot, invoices, monkeypatch):
        dialog = self._patch(monkeypatch, "views.ar.recon_csv_mapper", "ReconImportDialog")
        session = self._patch(monkeypatch, "views.ar.recon_session", "ReconSession")
        view = _show(qtbot, InvoiceList())
        dialog.return_value.exec.return_value = 1
        dialog.return_value.import_result.return_value = {"batch": "B-9"}
        view._reconcile()
        assert session.call_args.kwargs["batch"] == "B-9"
        session.reset_mock()
        dialog.return_value.exec.return_value = 0
        view._reconcile()
        session.assert_not_called()

    @pytest.mark.parametrize("key, target", [
        (Qt.Key.Key_C, "_open_customers"), (Qt.Key.Key_N, "_new_invoice"),
        (Qt.Key.Key_R, "_reconcile"), (Qt.Key.Key_Return, "_open")])
    def test_keyboard_shortcuts_on_the_table(self, qtbot, invoices, monkeypatch, key, target):
        view = _show(qtbot, InvoiceList())
        called = []
        monkeypatch.setattr(view, target, lambda: called.append(target))
        qtbot.keyClick(view.table, key)
        assert called == [target]
