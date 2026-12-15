"""PODetail actions: send, email, export, open a product, cancel."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

import controllers.purchase_order_controller as po_ctrl
import views.purchase_orders.po_detail as detail_mod

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


@pytest.fixture()
def boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.Icon = QMessageBox.Icon
    box.question.return_value = YES
    box.warning.return_value = YES
    monkeypatch.setattr(detail_mod, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(detail_mod, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    opened = []
    monkeypatch.setattr(detail_mod.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    box.opened = opened
    return box


@pytest.fixture()
def po_id(db_conn, supplier_id, product_barcode):
    po_id = po_ctrl.create_po(supplier_id)
    po_ctrl.add_po_line(po_id, product_barcode, "Test Product", 4, unit_cost=2.50)
    return po_id


def _open(qtbot, po_id, on_save=None):
    widget = detail_mod.PODetail(po_id, on_save=on_save, blank=True)
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


@pytest.fixture()
def screen(qtbot, po_id, boxes):
    saved = []
    widget = _open(qtbot, po_id, on_save=lambda: saved.append(1))
    widget.saved = saved
    return widget


class TestMarkSent:
    def test_marks_the_order_sent(self, screen, po_id, boxes):
        screen._mark_sent()
        assert po_ctrl.get_po_by_id(po_id)["status"] == "SENT" and screen.saved == [1]

    def test_declining_leaves_it_a_draft(self, screen, po_id, boxes):
        boxes.question.return_value = NO
        screen._mark_sent()
        assert po_ctrl.get_po_by_id(po_id)["status"] == "DRAFT"

    def test_an_empty_order_cannot_be_sent(self, qtbot, supplier_id, boxes):
        empty = _open(qtbot, po_ctrl.create_po(supplier_id))
        empty._mark_sent()
        boxes.warning.assert_called_once()
        assert boxes.warning.call_args.args[1] == "Cannot Send"

    @pytest.mark.parametrize("answer, status", [(YES, "SENT"), (NO, "DRAFT")])
    def test_below_the_suppliers_minimum_asks_first(
            self, qtbot, db_conn, po_id, supplier_id, boxes, answer, status):
        db_conn.execute("UPDATE suppliers SET order_minimum=500 WHERE id=?", (supplier_id,))
        db_conn.commit()
        widget = _open(qtbot, po_id)
        boxes.warning.return_value = answer
        widget._mark_sent()
        assert "order minimum of $500.00" in boxes.warning.call_args.args[2]
        assert po_ctrl.get_po_by_id(po_id)["status"] == status


class TestExport:
    def test_csv_is_written_and_opened(self, screen, po_id, boxes, tmp_path, monkeypatch):
        out = tmp_path / "po.csv"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
        screen._export_csv()
        text = out.read_text(encoding="utf-8")
        assert "Test Supplier" in text and "Test Product" in text
        assert boxes.opened == [str(out)]

    def test_csv_cancelled(self, screen, boxes, monkeypatch):
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
        screen._export_csv()
        assert boxes.opened == []

    def test_csv_with_no_lines(self, qtbot, supplier_id, boxes):
        _open(qtbot, po_ctrl.create_po(supplier_id))._export_csv()
        boxes.information.assert_called_once()

    def test_csv_failure_is_reported(self, screen, boxes, tmp_path, monkeypatch):
        monkeypatch.setattr(QFileDialog, "getSaveFileName",
                            lambda *a, **k: (str(tmp_path / "no" / "po.csv"), ""))
        screen._export_csv()
        assert boxes.errors == ["Could not export CSV."]

    def test_pdf_is_generated_and_opened(self, screen, boxes, monkeypatch):
        monkeypatch.setattr(po_ctrl, "generate_po_pdf_to_disk", lambda po_id: "/tmp/po.pdf")
        screen._export_pdf()
        assert boxes.opened == ["/tmp/po.pdf"] and screen.saved == [1]
        boxes.information.assert_called_once()

    def test_pdf_failure_is_reported(self, screen, boxes, monkeypatch):
        def boom(po_id):
            raise RuntimeError("no printer")
        monkeypatch.setattr(po_ctrl, "generate_po_pdf_to_disk", boom)
        screen._export_pdf()
        assert boxes.critical.call_args.args[1] == "PDF Export Failed"
        assert boxes.opened == []


class _InstantWorker(QObject):
    """Stands in for the email thread: reports its result as soon as it starts."""
    success = pyqtSignal(str)
    failure = pyqtSignal(str)
    finished = pyqtSignal()
    outcome = ("ok", "/tmp/po.pdf")

    def __init__(self, po_id, address):
        super().__init__()
        self.po_id, self.address = po_id, address

    def start(self):
        kind, value = self.outcome
        (self.success if kind == "ok" else self.failure).emit(value)
        self.finished.emit()


class TestEmail:
    @pytest.fixture(autouse=True)
    def _fake_email(self, monkeypatch):
        monkeypatch.setattr(detail_mod, "_PoEmailWorker", _InstantWorker)
        monkeypatch.setattr(detail_mod, "QProgressDialog", MagicMock())
        _InstantWorker.outcome = ("ok", "/tmp/po.pdf")

    def _supplier(self, db_conn, supplier_id, **fields):
        for column, value in fields.items():
            db_conn.execute(f"UPDATE suppliers SET {column}=? WHERE id=?", (value, supplier_id))
        db_conn.commit()

    def test_sends_to_the_suppliers_address(self, qtbot, db_conn, po_id, supplier_id, boxes):
        self._supplier(db_conn, supplier_id, email_orders="orders@test.example")
        widget = _open(qtbot, po_id)
        widget._email_po()
        assert widget._email_worker.address == "orders@test.example"
        assert boxes.information.call_args.args[1] == "Email Sent"

    def test_asks_for_an_address_when_there_is_none(self, qtbot, po_id, boxes, monkeypatch):
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("typed@test.example ", True))
        widget = _open(qtbot, po_id)
        widget._email_po()
        assert widget._email_worker.address == "typed@test.example"

    def test_cancelling_the_address_prompt_sends_nothing(self, qtbot, po_id, boxes, monkeypatch):
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("", False))
        widget = _open(qtbot, po_id)
        widget._email_po()
        assert not hasattr(widget, "_email_worker")

    def test_declining_the_confirmation_sends_nothing(self, qtbot, db_conn, po_id, supplier_id, boxes):
        self._supplier(db_conn, supplier_id, email_orders="orders@test.example")
        boxes.question.return_value = NO
        widget = _open(qtbot, po_id)
        widget._email_po()
        assert not hasattr(widget, "_email_worker")

    def test_a_failed_send_is_reported(self, qtbot, db_conn, po_id, supplier_id, boxes):
        self._supplier(db_conn, supplier_id, email_orders="orders@test.example")
        _InstantWorker.outcome = ("fail", "mailbox full")
        widget = _open(qtbot, po_id)
        widget._email_po()
        assert boxes.critical.call_args.args[1] == "Email Failed"
        assert "mailbox full" in boxes.critical.call_args.args[2]

    def test_an_empty_order_cannot_be_emailed(self, qtbot, supplier_id, boxes):
        _open(qtbot, po_ctrl.create_po(supplier_id))._email_po()
        assert boxes.warning.call_args.args[1] == "Cannot Send"

    def test_online_ordering_suppliers_get_a_warning_first(
            self, qtbot, db_conn, po_id, supplier_id, boxes):
        self._supplier(db_conn, supplier_id, online_order=1, email_orders="orders@test.example")
        boxes.return_value.exec.return_value = QMessageBox.StandardButton.Cancel
        widget = _open(qtbot, po_id)
        widget._email_po()
        assert not hasattr(widget, "_email_worker")
        boxes.return_value.exec.return_value = QMessageBox.StandardButton.Ignore
        widget._email_po()
        assert widget._email_worker.address == "orders@test.example"


class TestOpenProductAndCancel:
    def test_double_clicking_a_line_opens_the_product(self, screen, product_barcode, monkeypatch):
        import views.products.product_edit as edit_mod
        made = MagicMock()
        monkeypatch.setattr(edit_mod, "ProductEdit", made)
        screen._open_product(screen.table.model().index(0, 0))
        assert made.call_args.kwargs["barcode"] == product_barcode
        made.return_value.show.assert_called_once()

    def test_clicking_outside_the_lines_does_nothing(self, screen, monkeypatch):
        import views.products.product_edit as edit_mod
        made = MagicMock()
        monkeypatch.setattr(edit_mod, "ProductEdit", made)
        screen._open_product(screen.table.model().index(40, 0))
        made.assert_not_called()

    def test_cancelling_a_draft(self, screen, po_id, boxes):
        screen._cancel_po()
        assert po_ctrl.get_po_by_id(po_id)["status"] == "CANCELLED" and screen.saved == [1]

    def test_declining_to_cancel(self, screen, po_id, boxes):
        boxes.question.return_value = NO
        screen._cancel_po()
        assert po_ctrl.get_po_by_id(po_id)["status"] == "DRAFT"
