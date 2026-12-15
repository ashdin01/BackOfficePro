"""VarianceReport (views/stocktake/variance_report.py): filters, summary, export, apply."""
import csv
import pytest
from unittest.mock import MagicMock
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

import controllers.stocktake_controller as stocktake_ctrl
import views.stocktake.variance_report as report_mod


def _product(db_conn, dept_id, barcode, name, soh, cost):
    db_conn.execute(
        "INSERT INTO products (barcode, description, department_id, sell_price, cost_price, tax_rate,"
        " pack_qty, pack_unit, active, unit) VALUES (?, ?, ?, 5, ?, 0, 1, 'EA', 1, 'EA')",
        (barcode, name, dept_id, cost))
    db_conn.execute("INSERT INTO stock_on_hand (barcode, quantity) VALUES (?, ?)", (barcode, soh))
    db_conn.commit()


@pytest.fixture()
def session(db_conn, dept_id):
    """Four products: exact, surplus (+3 at $2), shortage (-2 at $4) and never counted."""
    _product(db_conn, dept_id, "1000000000001", "Exact", 10, 1.0)
    _product(db_conn, dept_id, "1000000000002", "Surplus", 5, 2.0)
    _product(db_conn, dept_id, "1000000000003", "Shortage", 8, 4.0)
    _product(db_conn, dept_id, "1000000000004", "Uncounted", 6, 3.0)
    sid = stocktake_ctrl.create_session("Shop")
    stocktake_ctrl.upsert_count(sid, "1000000000001", 10)
    stocktake_ctrl.upsert_count(sid, "1000000000002", 8)
    stocktake_ctrl.upsert_count(sid, "1000000000003", 6)
    return sid


@pytest.fixture()
def boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    monkeypatch.setattr(report_mod, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(report_mod, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    return box


@pytest.fixture()
def report(qtbot, session, boxes):
    applied = []
    widget = report_mod.VarianceReport(session, "March count", on_apply=lambda: applied.append(1))
    widget.applied = applied
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _rows(widget):
    t = widget.table
    return {t.item(r, 1).text(): [t.item(r, c).text() for c in range(t.columnCount())]
            for r in range(t.rowCount())}


def _show(widget, name):
    widget.filter_combo.setCurrentIndex(widget.filter_combo.findText(name))
    return set(_rows(widget))


class TestTable:
    def test_every_product_is_listed_with_its_status(self, report):
        rows = _rows(report)
        assert {n: r[8] for n, r in rows.items()} == {
            "Exact": "OK", "Surplus": "SURPLUS", "Shortage": "SHORTAGE", "Uncounted": "NOT COUNTED"}
        assert rows["Surplus"][3:8] == ["5", "8", "+3", "$2.00", "$+6.00"]
        assert rows["Shortage"][3:8] == ["8", "6", "-2", "$4.00", "$-8.00"]
        assert rows["Uncounted"][4:8] == ["—", "—", "$3.00", "—"]

    def test_summary(self, report):
        text = report.summary.text()
        assert "Total Products: 4" in text and "Counted: 3" in text and "Not Counted: 1" in text
        assert "Variance Units: +1" in text and "Variance Value: $-2.00" in text
        assert "Shrinkage: $-8.00" in text

    @pytest.mark.parametrize("name, expected", [
        ("Show All", {"Exact", "Surplus", "Shortage", "Uncounted"}),
        ("Variances Only", {"Surplus", "Shortage"}),
        ("Shortages Only (negative)", {"Shortage"}),
        ("Surpluses Only (positive)", {"Surplus"}),
        ("Not Counted", {"Uncounted"}),
    ])
    def test_filters(self, report, name, expected):
        assert _show(report, name) == expected

    def test_filtering_does_not_change_the_summary(self, report):
        before = report.summary.text()
        _show(report, "Shortages Only (negative)")
        assert report.summary.text() == before

    def test_fractional_counts_are_not_rounded(self, report, session, db_conn):
        stocktake_ctrl.upsert_count(session, "1000000000004", 5.5)
        report.load()
        assert _rows(report)["Uncounted"][4:6] == ["5.5", "-0.5"]


class TestExport:
    def test_writes_every_row_with_barcodes_protected_from_excel(self, report, tmp_path, monkeypatch):
        out = tmp_path / "variance.csv"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
        report._export_csv()
        with open(out, newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        assert rows[0][0] == "Barcode" and rows[0][8] == "Status"
        assert len(rows) == 5 and all(r[0].startswith('="') for r in rows[1:])

    def test_export_follows_the_filter(self, report, tmp_path, monkeypatch):
        _show(report, "Not Counted")
        out = tmp_path / "v.csv"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
        report._export_csv()
        assert len(out.read_text(encoding="utf-8").strip().splitlines()) == 2

    def test_nothing_to_export(self, report, boxes):
        _show(report, "Not Counted")
        report.filter_combo.setCurrentIndex(report.filter_combo.findText("Surpluses Only (positive)"))
        report.table.setRowCount(0)
        report._export_csv()
        boxes.information.assert_called_once()

    def test_cancelled_dialog_writes_nothing(self, report, boxes, monkeypatch):
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
        report._export_csv()
        boxes.information.assert_not_called()

    def test_unwritable_path_is_reported(self, report, boxes, tmp_path, monkeypatch):
        monkeypatch.setattr(QFileDialog, "getSaveFileName",
                            lambda *a, **k: (str(tmp_path / "missing" / "v.csv"), ""))
        report._export_csv()
        assert boxes.errors == ["Could not export variance report."]


class TestApply:
    def test_confirming_applies_counts_and_closes(self, report, session, boxes, db_conn):
        boxes.question.return_value = QMessageBox.StandardButton.Yes
        report._apply_session()
        message = boxes.question.call_args.args[2]
        assert "Counted products:     3" in message and "Not counted products: 1" in message
        assert stocktake_ctrl.get_session(session)["status"] == "CLOSED"
        soh = {r[0]: r[1] for r in db_conn.execute("SELECT barcode, quantity FROM stock_on_hand")}
        assert soh["1000000000002"] == 8 and soh["1000000000003"] == 6
        assert soh["1000000000004"] == 6          # not counted: untouched
        assert report.applied == [1]

    def test_declining_changes_nothing(self, report, session, boxes):
        boxes.question.return_value = QMessageBox.StandardButton.No
        report._apply_session()
        assert stocktake_ctrl.get_session(session)["status"] == "OPEN"
        assert report.applied == []

    def test_a_failure_is_reported_and_the_report_stays_open(self, report, boxes, monkeypatch):
        boxes.question.return_value = QMessageBox.StandardButton.Yes
        def boom(session_id):
            raise ValueError("already closed")
        monkeypatch.setattr(stocktake_ctrl, "apply_session", boom)
        report._apply_session()
        assert boxes.errors == ["Could not apply stocktake counts."]
        assert report.applied == [] and report.isVisible()
