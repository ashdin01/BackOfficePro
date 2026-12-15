"""ReconSession: matching bank lines to invoices, ignoring, unmatching, finishing."""
from datetime import date

import pytest
from unittest.mock import MagicMock
from PyQt6.QtWidgets import QApplication, QMessageBox

import controllers.ar_controller as ar_ctrl
import models.bank_recon as bank_model
import views.ar.recon_session as session_mod

YES, CANCEL = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Cancel


@pytest.fixture()
def boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.question.return_value = YES
    monkeypatch.setattr(session_mod, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(session_mod, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    return box


@pytest.fixture()
def books(customer_id):
    """A $110 invoice (sent), and a statement with a matching credit, a debit and a part-payment."""
    invoice_id, number = ar_ctrl.create_invoice(customer_id, date.today())
    ar_ctrl.add_invoice_line(invoice_id, "Cider case", 1, 100.0, gst_rate=10.0)
    ar_ctrl.update_invoice_status(invoice_id, "SENT")
    profile = bank_model.save_profile("Bank", ",", 1, 0, "%d/%m/%Y", "signed", col_date=0, col_amount=1)
    today = date.today().isoformat()
    bank_model.insert_transactions(profile, "B1", [
        {"txn_date": today, "amount": 110.0, "description": "EFT Test Customer", "reference": "R1"},
        {"txn_date": today, "amount": -15.5, "description": "Bank fee"},
        {"txn_date": today, "amount": 50.0, "description": "Part payment"}])
    return {"invoice": invoice_id, "number": number}


@pytest.fixture()
def session(qtbot, books, boxes):
    done = []
    widget = session_mod.ReconSession("B1", on_done=lambda: done.append(1))
    widget.done_calls = done
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _txn_row(widget, description):
    for r in range(widget.txn_table.rowCount()):
        if widget.txn_table.item(r, 2).text() == description:
            return r
    raise AssertionError(description)


def _select(widget, description, invoice=True):
    widget.txn_table.selectRow(_txn_row(widget, description))
    if invoice:
        widget.inv_table.selectRow(0)


def _status(widget, description):
    return widget.txn_table.item(_txn_row(widget, description), 3).text()


class TestLoading:
    def test_summary_and_open_invoices(self, session, books):
        assert "Total: 3" in session.summary_lbl.text() and "Unmatched: 3" in session.summary_lbl.text()
        assert session.inv_table.rowCount() == 1
        assert session.inv_table.item(0, 0).text() == books["number"]
        assert session.inv_table.item(0, 5).text() == "$110.00"

    def test_draft_and_paid_invoices_are_not_offered(self, qtbot, customer_id, books, boxes):
        draft, _ = ar_ctrl.create_invoice(customer_id, date.today())
        ar_ctrl.add_invoice_line(draft, "x", 1, 5.0)
        widget = session_mod.ReconSession("B1")
        qtbot.addWidget(widget)
        assert widget.inv_table.rowCount() == 1

    def test_amounts_are_signed(self, session):
        assert [session.txn_table.item(r, 1).text() for r in range(3)] == ["+110.00", "-15.50", "+50.00"]


class TestButtons:
    def test_match_needs_an_unmatched_credit(self, session):
        _select(session, "EFT Test Customer", invoice=False)
        assert session.btn_match.isEnabled() and session.btn_ignore.isEnabled() and not session.btn_unmatch.isEnabled()
        _select(session, "Bank fee", invoice=False)
        assert not session.btn_match.isEnabled() and session.btn_ignore.isEnabled()

    def test_nothing_selected(self, session):
        session.txn_table.setCurrentCell(-1, -1)
        session._on_txn_selected()
        assert not (session.btn_match.isEnabled() or session.btn_ignore.isEnabled() or session.btn_unmatch.isEnabled())

    def test_a_matching_invoice_is_highlighted(self, session):
        _select(session, "EFT Test Customer", invoice=False)
        assert session.inv_table.item(0, 0).background().color().green() > 150     # green when owing == amount
        _select(session, "Part payment", invoice=False)
        assert session.inv_table.item(0, 0).background().color().green() <= 150


class TestMatching:
    def test_matching_pays_the_invoice(self, session, books, boxes):
        _select(session, "EFT Test Customer")
        session._match()
        assert _status(session, "EFT Test Customer") == "MATCHED"
        invoice = ar_ctrl.get_invoice_by_id(books["invoice"])
        assert (invoice["amount_paid"], invoice["status"]) == (110.0, "PAID")
        assert "Matched: 1" in session.summary_lbl.text()
        assert session.inv_table.rowCount() == 0           # paid invoices drop off the list

    def test_an_invoice_must_be_chosen(self, session, boxes):
        _select(session, "EFT Test Customer", invoice=False)
        session.inv_table.setCurrentCell(-1, -1)
        session._match()
        assert boxes.information.call_args.args[1] == "Match"
        assert _status(session, "EFT Test Customer") == "UNMATCHED"

    def test_a_different_amount_records_a_part_payment_if_confirmed(self, session, books, boxes):
        _select(session, "Part payment")
        session._match()
        assert "$50.00" in boxes.question.call_args.args[2] and "$110.00" in boxes.question.call_args.args[2]
        invoice = ar_ctrl.get_invoice_by_id(books["invoice"])
        assert (invoice["amount_paid"], invoice["status"]) == (50.0, "PARTIAL")

    def test_declining_a_part_payment_changes_nothing(self, session, books, boxes):
        boxes.question.return_value = CANCEL
        _select(session, "Part payment")
        session._match()
        assert ar_ctrl.get_invoice_by_id(books["invoice"])["amount_paid"] == 0
        assert _status(session, "Part payment") == "UNMATCHED"

    def test_a_failure_is_reported(self, session, books, boxes, monkeypatch):
        def boom(**kwargs):
            raise RuntimeError("locked")
        monkeypatch.setattr(ar_ctrl, "record_payment", boom)
        _select(session, "EFT Test Customer")
        session._match()
        assert boxes.errors == ["Could not record payment."]
        assert _status(session, "EFT Test Customer") == "UNMATCHED"

    def test_matching_nothing_selected_does_nothing(self, session, boxes):
        session.txn_table.setCurrentCell(-1, -1)
        session._match()
        boxes.information.assert_not_called()


class TestIgnoreAndUnmatch:
    def test_ignore_a_line(self, session):
        _select(session, "Bank fee", invoice=False)
        session._ignore()
        assert _status(session, "Bank fee") == "IGNORED" and "Ignored: 1" in session.summary_lbl.text()

    def test_unmatching_undoes_the_payment(self, session, books):
        _select(session, "EFT Test Customer")
        session._match()
        _select(session, "EFT Test Customer", invoice=False)
        assert session.btn_unmatch.isEnabled()
        session._unmatch()
        assert _status(session, "EFT Test Customer") == "UNMATCHED"
        invoice = ar_ctrl.get_invoice_by_id(books["invoice"])
        assert invoice["amount_paid"] == 0 and invoice["status"] != "PAID"

    def test_buttons_follow_the_line_straight_after_matching_or_ignoring(self, session):
        """Without re-clicking the row: a just-matched line offers Unmatch, not Match."""
        _select(session, "EFT Test Customer")
        session._match()
        assert session.btn_unmatch.isEnabled() and not session.btn_match.isEnabled()
        _select(session, "Bank fee", invoice=False)
        session._ignore()
        assert session.btn_unmatch.isEnabled() and not session.btn_ignore.isEnabled()

    def test_an_ignored_line_can_be_restored(self, session):
        _select(session, "Bank fee", invoice=False)
        session._ignore()
        _select(session, "Bank fee", invoice=False)
        session._unmatch()
        assert _status(session, "Bank fee") == "UNMATCHED"

    def test_ignore_and_unmatch_do_nothing_for_the_wrong_status(self, session):
        _select(session, "Bank fee", invoice=False)
        session._unmatch()
        assert _status(session, "Bank fee") == "UNMATCHED"
        session._ignore()
        session._ignore()                                   # already ignored
        assert _status(session, "Bank fee") == "IGNORED"


class TestFinish:
    def test_finishing_with_unmatched_lines_asks_first(self, session, boxes):
        session._finish()
        assert "3 transaction(s) are still unmatched" in boxes.question.call_args.args[2]
        assert session.done_calls == [1] and not session.isVisible()

    def test_declining_keeps_the_session_open(self, session, boxes):
        boxes.question.return_value = CANCEL
        session._finish()
        assert session.done_calls == [] and session.isVisible()

    def test_a_fully_reconciled_batch_finishes_without_asking(self, session, boxes):
        for description in ("EFT Test Customer", "Bank fee", "Part payment"):
            _select(session, description)
            session._ignore()
        session._finish()
        boxes.question.assert_not_called()
        assert session.done_calls == [1]
