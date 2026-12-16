"""StocktakeSession actions: edit, remove, import, apply, variance report hand-off."""
import sqlite3
import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QPushButton

import controllers.stocktake_controller as stocktake_ctrl
import views.stocktake.stocktake_session as session_mod
from views.widgets.qty_spin import QtySpinBox

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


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
def sid(test_db):
    return stocktake_ctrl.create_session("Count")


@pytest.fixture()
def counted(sid, product_barcode):
    stocktake_ctrl.upsert_count(sid, product_barcode, 3)
    return sid


def _view(qtbot, session_id, on_close=None):
    widget = session_mod.StocktakeSession(session_id, on_close=on_close)
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


@pytest.fixture()
def view(qtbot, counted, boxes):
    return _view(qtbot, counted)


def _pick_file(monkeypatch, path):
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))


# ── Edit Count: replaces, never adds ─────────────────────────────────────────

class TestEditCount:
    def _edit(self, view, monkeypatch, value, save=True):
        def fake_exec(dlg):
            dlg.findChild(QtySpinBox).setValue(value)
            if save:
                next(b for b in dlg.findChildren(QPushButton) if b.text().startswith("Save")).click()
                return True
            return False
        monkeypatch.setattr(QDialog, "exec", fake_exec)
        view.table.selectRow(0)
        view._edit_count()

    def test_the_new_number_replaces_the_old_one(self, view, counted, product_barcode, monkeypatch):
        self._edit(view, monkeypatch, 5)
        assert stocktake_ctrl.get_count_for_barcode(counted, product_barcode) == 5
        assert view.table.item(0, 4).text() == "5"

    def test_lowering_a_count_works(self, view, counted, product_barcode, monkeypatch):
        self._edit(view, monkeypatch, 1)
        assert stocktake_ctrl.get_count_for_barcode(counted, product_barcode) == 1

    def test_half_counts_are_kept(self, view, counted, product_barcode, monkeypatch):
        self._edit(view, monkeypatch, 5.5)
        assert stocktake_ctrl.get_count_for_barcode(counted, product_barcode) == 5.5
        assert view.table.item(0, 4).text() == "5.5"

    def test_cancelling_changes_nothing(self, view, counted, product_barcode, monkeypatch):
        self._edit(view, monkeypatch, 9, save=False)
        assert stocktake_ctrl.get_count_for_barcode(counted, product_barcode) == 3

    def test_no_line_selected(self, view, boxes):
        view.table.setCurrentCell(-1, -1)
        view._edit_count()
        boxes.information.assert_called_once()

    def test_scanning_still_adds_to_the_count(self, view, counted, product_barcode):
        view.scan_input.setText(product_barcode)
        view.qty_input.setValue(2)
        view._on_scan()
        assert stocktake_ctrl.get_count_for_barcode(counted, product_barcode) == 5


class TestSetCount:
    def test_creates_a_missing_line(self, sid, product_barcode):
        stocktake_ctrl.set_count(sid, product_barcode, 4)
        assert stocktake_ctrl.get_count_for_barcode(sid, product_barcode) == 4

    def test_refuses_a_closed_session(self, counted, product_barcode):
        stocktake_ctrl.apply_session(counted)
        with pytest.raises(ValueError):
            stocktake_ctrl.set_count(counted, product_barcode, 1)


# ── Remove / scan ────────────────────────────────────────────────────────────

class TestRemoveAndScan:
    def test_remove_a_line(self, view, counted, product_barcode):
        view.table.selectRow(0)
        view._remove_line()
        assert view.table.rowCount() == 0
        assert stocktake_ctrl.get_count_for_barcode(counted, product_barcode) == 0

    def test_declining_keeps_the_line(self, view, boxes):
        boxes.question.return_value = NO
        view.table.selectRow(0)
        view._remove_line()
        assert view.table.rowCount() == 1

    def test_nothing_selected(self, view, boxes):
        view.table.setCurrentCell(-1, -1)
        view._remove_line()
        boxes.information.assert_called_once()

    def test_blank_scan_is_ignored(self, view):
        view.scan_input.setText("   ")
        view._on_scan()
        assert view.table.rowCount() == 1


# ── Import ───────────────────────────────────────────────────────────────────

class TestImport:
    def test_csv_adds_to_the_counts_and_reports(self, view, counted, product_barcode, boxes, tmp_path, monkeypatch):
        path = tmp_path / "counts.csv"
        path.write_text(f"barcode,qty\n{product_barcode},4\n0000000000000,1\n,2\n")
        _pick_file(monkeypatch, path)
        view._import_csv()
        assert stocktake_ctrl.get_count_for_barcode(counted, product_barcode) == 7
        message = boxes.information.call_args.args[2]
        assert "counts.csv" in message and "Imported:  1" in message and "Skipped:   2" in message
        assert "Unknown barcode: 0000000000000" in message
        assert view.import_status.text() == "Last import: 1 in, 2 skipped"

    def test_only_ten_issues_are_listed(self, view, boxes):
        view._show_import_result(0, 15, [f"problem {i}" for i in range(15)], "/x/f.csv")
        message = boxes.information.call_args.args[2]
        assert "problem 9" in message and "problem 10" not in message and "and 5 more" in message

    def test_csv_without_a_barcode_column_is_reported(self, view, boxes, tmp_path, monkeypatch):
        path = tmp_path / "bad.csv"
        path.write_text("name,qty\nx,1\n")
        _pick_file(monkeypatch, path)
        view._import_csv()
        assert boxes.errors == ["Could not import stocktake from CSV."]

    def test_sqlite_file(self, view, counted, product_barcode, boxes, tmp_path, monkeypatch):
        path = tmp_path / "scanner.db"
        ext = sqlite3.connect(path)
        ext.execute("CREATE TABLE scans (EAN TEXT, Quantity REAL)")
        ext.execute("INSERT INTO scans VALUES (?, 2.5)", (product_barcode,))
        ext.commit()
        ext.close()
        _pick_file(monkeypatch, path)
        view._import_sqlite()
        assert stocktake_ctrl.get_count_for_barcode(counted, product_barcode) == 5.5
        assert "Imported:  1" in boxes.information.call_args.args[2]

    def test_sqlite_file_with_no_suitable_table(self, view, boxes, tmp_path, monkeypatch):
        path = tmp_path / "odd.db"
        ext = sqlite3.connect(path)
        ext.execute("CREATE TABLE notes (text TEXT)")
        ext.commit()
        ext.close()
        _pick_file(monkeypatch, path)
        view._import_sqlite()
        assert boxes.errors == ["Could not import stocktake from database file."]

    @pytest.mark.parametrize("action", ["_import_csv", "_import_sqlite"])
    def test_cancelled_file_dialog(self, view, boxes, monkeypatch, action):
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
        getattr(view, action)()
        boxes.information.assert_not_called()

    @pytest.mark.parametrize("action", ["_import_csv", "_import_sqlite"])
    def test_a_closed_session_cannot_be_imported_into(self, qtbot, counted, boxes, action):
        stocktake_ctrl.apply_session(counted)
        closed = _view(qtbot, counted)
        getattr(closed, action)()
        assert boxes.information.call_args.args[1] == "Closed"


# ── Apply ────────────────────────────────────────────────────────────────────

class TestApply:
    def test_closed_session(self, qtbot, counted, boxes):
        stocktake_ctrl.apply_session(counted)
        _view(qtbot, counted)._apply_session()
        assert boxes.information.call_args.args[1] == "Closed"

    def test_empty_session(self, qtbot, sid, boxes):
        _view(qtbot, sid)._apply_session()
        assert boxes.warning.call_args.args[1] == "Empty"

    def test_review_first_opens_the_variance_report(self, view, counted, boxes, monkeypatch):
        made = MagicMock()
        monkeypatch.setattr("views.stocktake.variance_report.VarianceReport", made)
        view._apply_session()                      # first question: review? -> Yes
        kwargs = made.call_args.kwargs
        assert kwargs["session_id"] == counted and kwargs["session_label"] == "Count"
        kwargs["on_apply"]()                       # the report applied the counts
        made.return_value.show.assert_called_once()

    def test_skipping_the_review_applies_after_confirming(self, qtbot, counted, boxes, product_barcode, db_conn):
        closed = []
        view = _view(qtbot, counted, on_close=lambda: closed.append(1))
        boxes.question.side_effect = [NO, YES]     # skip review, then confirm
        view._apply_session()
        assert stocktake_ctrl.get_session(counted)["status"] == "CLOSED"
        assert db_conn.execute("SELECT quantity FROM stock_on_hand WHERE barcode=?",
                               (product_barcode,)).fetchone()[0] == 3
        assert closed == [1] and "OPEN" not in view.header.text()

    def test_declining_the_final_confirmation(self, view, counted, boxes):
        boxes.question.side_effect = [NO, NO]
        view._apply_session()
        assert stocktake_ctrl.get_session(counted)["status"] == "OPEN"

    def test_a_failure_is_reported(self, view, boxes, monkeypatch):
        boxes.question.side_effect = [NO, YES]
        def boom(session_id):
            raise ValueError("locked")
        monkeypatch.setattr(stocktake_ctrl, "apply_session", boom)
        view._apply_session()
        assert boxes.errors == ["Could not apply stocktake counts."]

    def test_report_applying_refreshes_this_screen(self, qtbot, counted):
        closed = []
        view = _view(qtbot, counted, on_close=lambda: closed.append(1))
        stocktake_ctrl.apply_session(counted)
        view._on_applied()
        assert "CLOSED" in view.header.text() and closed == [1]
        assert not view.scan_input.isEnabled()


# ── Refresh ──────────────────────────────────────────────────────────────────

class TestRefresh:
    def test_auto_refresh_picks_up_a_new_count(self, view, counted, db_conn, dept_id):
        db_conn.execute("INSERT INTO products (barcode, description, department_id, active, unit)"
                        " VALUES ('7', 'Other', ?, 1, 'EA')", (dept_id,))
        db_conn.commit()
        stocktake_ctrl.upsert_count(counted, "7", 1)
        view._auto_refresh()
        assert view.table.rowCount() == 2

    def test_a_failed_auto_refresh_is_logged_not_raised(self, view, monkeypatch, caplog):
        def locked(session_id):
            raise RuntimeError("database is locked")
        monkeypatch.setattr(stocktake_ctrl, "get_session", locked)
        view._auto_refresh()
        assert "auto-refresh failed" in caplog.text

    def test_closing_stops_the_timer(self, view):
        assert view._refresh_timer.isActive()
        view.close()
        assert not view._refresh_timer.isActive()

    def test_variance_colours(self, view, counted, db_conn, product_barcode):
        # 3 counted against 0 on hand: surplus shown in green
        assert view.table.item(0, 5).text() == "+3"
        assert view.table.item(0, 5).foreground().color() == Qt.GlobalColor.green
