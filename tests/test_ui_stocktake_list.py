"""StocktakeList and NewSessionDialog (views/stocktake/stocktake_list.py)."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

import controllers.stocktake_controller as stocktake_ctrl
import views.stocktake.stocktake_list as list_mod


@pytest.fixture()
def list_view(qtbot, test_db):
    widget = list_mod.StocktakeList()
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


@pytest.fixture()
def dialog(qtbot, supplier_id):
    dlg = list_mod.NewSessionDialog()
    qtbot.addWidget(dlg)
    return dlg


@pytest.fixture()
def mocked_boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    monkeypatch.setattr(list_mod, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(list_mod, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    return box


def _texts(table, row):
    return [table.item(row, c).text() for c in range(table.columnCount())]


class TestSessionTable:
    def test_empty(self, list_view):
        assert list_view.table.rowCount() == 0
        assert list_view.status.text() == "0 sessions"

    def test_scope_text_for_each_kind_of_session(self, list_view, db_conn, dept_id, supplier_id):
        db_conn.execute("INSERT INTO product_groups (department_id, code, name) VALUES (?, 'G1', 'Tinned')",
                        (dept_id,))
        db_conn.commit()
        group_id = db_conn.execute("SELECT id FROM product_groups WHERE code='G1'").fetchone()[0]
        dept_name = db_conn.execute("SELECT name FROM departments WHERE id=?", (dept_id,)).fetchone()[0]
        everything = stocktake_ctrl.create_session("Whole shop")
        by_dept = stocktake_ctrl.create_session("One dept", department_id=dept_id)
        by_group = stocktake_ctrl.create_session("One group", department_id=dept_id, group_id=group_id)
        by_supplier = stocktake_ctrl.create_session("One supplier", supplier_id=supplier_id)
        list_view.load()

        scopes = {list_view.table.item(r, 1).text(): list_view.table.item(r, 2).text()
                  for r in range(list_view.table.rowCount())}
        assert scopes == {
            "Whole shop": "All Departments",
            "One dept": dept_name,
            "One group": f"{dept_name} > Tinned",
            "One supplier": "Supplier: Test Supplier",
        }
        assert list_view.status.text() == "4 sessions"
        assert {everything, by_dept, by_group, by_supplier} == {
            list_view.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            for r in range(4)}

    def test_open_session_shows_status_and_line_count(self, list_view, product_barcode):
        sid = stocktake_ctrl.create_session("Counted")
        stocktake_ctrl.upsert_count(sid, product_barcode, 3)
        list_view.load()
        row = _texts(list_view.table, 0)
        assert (row[1], row[3], row[4]) == ("Counted", "OPEN", "1")
        assert list_view.table.item(0, 3).foreground().color() == Qt.GlobalColor.green

    def test_closed_session_is_not_green(self, list_view):
        sid = stocktake_ctrl.create_session("Done")
        stocktake_ctrl.apply_session(sid)
        list_view.load()
        assert list_view.table.item(0, 3).text() == "CLOSED"
        assert list_view.table.item(0, 3).foreground().color() != Qt.GlobalColor.green


class TestOpening:
    def test_nothing_selected_does_nothing(self, list_view, monkeypatch):
        opened = []
        monkeypatch.setattr(list_view, "_open_by_id", opened.append)
        list_view.table.setCurrentCell(-1, -1)
        list_view._open_session()
        assert opened == []

    def test_open_selected_session(self, list_view, monkeypatch):
        sid = stocktake_ctrl.create_session("Open me")
        list_view.load()
        list_view.table.selectRow(0)
        opened = []
        monkeypatch.setattr(list_view, "_open_by_id", opened.append)
        list_view._open_session()
        assert opened == [sid]

    def test_open_by_id_builds_the_session_screen(self, list_view, monkeypatch):
        import views.stocktake.stocktake_session as session_mod
        made = MagicMock()
        monkeypatch.setattr(session_mod, "StocktakeSession", made)
        list_view._open_by_id(7)
        made.assert_called_once_with(session_id=7, on_close=list_view.load)
        made.return_value.show.assert_called_once()

    def test_new_session_is_opened_straight_away(self, list_view, monkeypatch):
        class FakeDialog:
            created_id = 42
            def __init__(self, parent=None): pass
            def exec(self): return True
        monkeypatch.setattr(list_mod, "NewSessionDialog", FakeDialog)
        opened = []
        monkeypatch.setattr(list_view, "_open_by_id", opened.append)
        list_view._new_session()
        assert opened == [42]

    def test_cancelled_new_session_opens_nothing(self, list_view, monkeypatch):
        class FakeDialog:
            created_id = None
            def __init__(self, parent=None): pass
            def exec(self): return False
        monkeypatch.setattr(list_mod, "NewSessionDialog", FakeDialog)
        opened = []
        monkeypatch.setattr(list_view, "_open_by_id", opened.append)
        list_view._new_session()
        assert opened == []


class TestNewSessionDialog:
    def test_label_is_required(self, dialog, mocked_boxes):
        dialog._create()
        mocked_boxes.warning.assert_called_once()
        assert dialog.created_id is None

    def test_creates_a_department_session(self, dialog, dept_id):
        dialog.label.setText("  March count  ")
        dialog.dept.setCurrentIndex(dialog.dept.findData(dept_id))
        dialog.notes.setPlainText("shelves only")
        dialog._create()
        session = stocktake_ctrl.get_session(dialog.created_id)
        assert (session["label"], session["department_id"], session["notes"]) == (
            "March count", dept_id, "shelves only")
        assert dialog.result() == QDialog.DialogCode.Accepted

    def test_choosing_a_department_offers_its_groups(self, dialog, db_conn, dept_id):
        db_conn.execute("INSERT INTO product_groups (department_id, code, name) VALUES (?, 'G1', 'Tinned')",
                        (dept_id,))
        db_conn.commit()
        assert not dialog.group.isEnabled()
        dialog.dept.setCurrentIndex(dialog.dept.findData(dept_id))
        assert dialog.group.isEnabled()
        assert [dialog.group.itemText(i) for i in range(dialog.group.count())] == ["All Groups", "Tinned"]
        dialog.dept.setCurrentIndex(0)
        assert not dialog.group.isEnabled() and dialog.group.count() == 1

    def test_creates_a_group_session(self, dialog, db_conn, dept_id):
        db_conn.execute("INSERT INTO product_groups (department_id, code, name) VALUES (?, 'G1', 'Tinned')",
                        (dept_id,))
        db_conn.commit()
        dialog.label.setText("Tins")
        dialog.dept.setCurrentIndex(dialog.dept.findData(dept_id))
        dialog.group.setCurrentIndex(1)
        dialog._create()
        assert stocktake_ctrl.get_session(dialog.created_id)["group_id"] is not None

    def test_supplier_scope_hides_department_rows(self, dialog, supplier_id):
        dialog.show()
        dialog.scope_type.setCurrentText("Supplier")
        assert dialog.supplier.isVisible() and not dialog.dept.isVisible() and not dialog.group.isVisible()
        dialog.scope_type.setCurrentText("Department")
        assert dialog.dept.isVisible() and not dialog.supplier.isVisible()

    def test_creates_a_supplier_session_ignoring_department(self, dialog, dept_id, supplier_id):
        dialog.label.setText("By supplier")
        dialog.dept.setCurrentIndex(dialog.dept.findData(dept_id))
        dialog.scope_type.setCurrentText("Supplier")
        dialog._create()
        session = stocktake_ctrl.get_session(dialog.created_id)
        assert (session["supplier_id"], session["department_id"]) == (supplier_id, None)

    def test_supplier_scope_without_suppliers_is_refused(self, qtbot, test_db, mocked_boxes):
        dlg = list_mod.NewSessionDialog()
        qtbot.addWidget(dlg)
        dlg.label.setText("No suppliers")
        dlg.scope_type.setCurrentText("Supplier")
        dlg._create()
        mocked_boxes.warning.assert_called_once()
        assert dlg.created_id is None

    def test_a_failure_is_reported_not_raised(self, dialog, mocked_boxes, monkeypatch):
        def boom(**kwargs):
            raise RuntimeError("disk full")
        monkeypatch.setattr(stocktake_ctrl, "create_session", boom)
        dialog.label.setText("Will fail")
        dialog._create()
        assert mocked_boxes.errors == ["Could not create stocktake session."]
        assert dialog.created_id is None


class TestAutoRefresh:
    """The 10s refresh must not outlive the screen: a timer firing after a test's
    database had gone used to abort the whole CI run."""

    def test_not_running_until_the_screen_is_shown(self, qtbot, test_db):
        widget = list_mod.StocktakeList()
        qtbot.addWidget(widget)
        assert not widget._refresh_timer.isActive()

    def test_runs_only_while_the_screen_is_visible(self, list_view):
        assert list_view._refresh_timer.isActive()
        list_view.hide()
        assert not list_view._refresh_timer.isActive()
        list_view.show()
        assert list_view._refresh_timer.isActive()
        list_view.close()
        assert not list_view._refresh_timer.isActive()

    def test_coming_back_to_the_screen_refreshes_straight_away(self, list_view):
        list_view.hide()
        stocktake_ctrl.create_session("Started elsewhere")
        list_view.show()
        assert list_view.table.rowCount() == 1

    def test_a_failed_background_refresh_is_silent(self, list_view, monkeypatch):
        import views.base_view as base_mod
        shown = []
        monkeypatch.setattr(base_mod, "show_error", lambda *a, **k: shown.append(a))
        def locked():
            raise RuntimeError("database is locked")
        monkeypatch.setattr(stocktake_ctrl, "get_all_sessions", locked)
        list_view._refresh_timer.timeout.emit()
        assert shown == []
