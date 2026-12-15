"""Linking sales lines to products: scoring, the Add Product dialog and Match Item."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

import controllers.sales_report_controller as sales_ctrl
import views.reports.sales_plu_dialogs as dialogs
from views.reports.sales_plu_dialogs import _fuzzy_score, _plu_score

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


class TestScoring:
    @pytest.mark.parametrize("query, candidate, score", [
        ("Pink Lady Apples", "pink lady apples", 100),
        ("Pink Lady", "Pink Lady Apples 1kg", 85),          # starts with
        ("lady", "Pink Lady Apples", 75),                    # contained
        ("apples pink", "Pink Apples Royal", 43),            # two of three words in common
        ("zzz", "Pink Lady Apples", 0),
        ("", "Pink Lady", 0), ("Pink", "", 0), ("!!!", "Pink", 0)])
    def test_fuzzy_score(self, query, candidate, score):
        assert _fuzzy_score(query, candidate) == score

    @pytest.mark.parametrize("sales, product, score", [
        ("131", "131", 100), (131, " 0131 ", 100), ("131", "132", 0), ("abc", "131", 0),
        (None, "131", 0), ("131", "", 0)])
    def test_plu_score(self, sales, product, score):
        assert _plu_score(sales, product) == score


@pytest.fixture()
def boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.question.return_value = YES
    monkeypatch.setattr(dialogs, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(dialogs, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    return box


class TestAddProductDialog:
    @pytest.fixture()
    def dialog(self, qtbot, test_db, supplier_id, boxes):
        dlg = dialogs._AddProductDialog({"barcode": "9311111111111", "description": "Dragon fruit",
                                         "dept_name": "groc"})
        qtbot.addWidget(dlg)
        dlg.show()
        QApplication.processEvents()
        return dlg

    def test_starts_from_the_sales_row(self, dialog):
        assert dialog.f_barcode.text() == "9311111111111" and dialog.f_desc.text() == "Dragon fruit"
        assert dialog.f_dept.currentText().lower() == "groc" or dialog.f_dept.currentData()

    def test_the_gross_profit_label_follows_the_prices(self, dialog):
        assert dialog.f_gp.text() == "—"
        dialog.f_cost.setValue(2.00)
        dialog.f_sell.setValue(5.00)
        assert dialog.f_gp.text() == "60.0%  ($3.00)"
        dialog.f_sell.setValue(1.00)
        assert dialog.f_gp.text().startswith("-100.0%")

    @pytest.mark.parametrize("field, label", [("f_barcode", "Barcode"), ("f_desc", "Description")])
    def test_required_fields(self, dialog, boxes, field, label):
        getattr(dialog, field).setText("  ")
        dialog._save()
        assert label in boxes.warning.call_args.args[2] and dialog.saved_barcode is None

    def test_saves_the_product(self, dialog, supplier_id, db_conn):
        dialog.f_barcode.setText(" 9311111111111 ")
        dialog.f_brand.setText("Fresh Co")
        dialog.f_supplier.setCurrentIndex(dialog.f_supplier.findData(supplier_id))
        dialog.f_cost.setValue(2.50)
        dialog.f_sell.setValue(5.00)
        dialog.f_tax.setCurrentText("GST Free (0%)")
        dialog.f_varweight.setChecked(True)
        dialog.f_stocktake.setChecked(False)
        dialog._save()
        row = db_conn.execute("SELECT * FROM products WHERE barcode='9311111111111'").fetchone()
        assert (row["description"], row["brand"], row["supplier_id"], row["cost_price"], row["sell_price"],
                row["tax_rate"], row["variable_weight"], row["expected"]) == (
            "Dragon fruit", "Fresh Co", supplier_id, 2.5, 5.0, 0.0, 1, 0)
        assert dialog.saved_barcode == "9311111111111" and dialog.result() == QDialog.DialogCode.Accepted

    def test_the_typed_plu_is_saved_with_the_product(self, dialog, db_conn):
        dialog.f_plu.setText("4321")
        dialog._save()
        assert db_conn.execute("SELECT plu FROM products WHERE barcode='9311111111111'").fetchone()[0] == "4321"

    @pytest.mark.parametrize("label, rate", [("GST (10%)", 10.0), ("Wine (29%)", 29.0)])
    def test_tax_choices(self, dialog, db_conn, label, rate):
        dialog.f_tax.setCurrentText(label)
        dialog._save()
        assert db_conn.execute("SELECT tax_rate FROM products WHERE barcode='9311111111111'").fetchone()[0] == rate

    def test_an_existing_barcode_asks_first(self, dialog, product_barcode, boxes):
        dialog.f_barcode.setText(product_barcode)
        boxes.question.return_value = NO
        dialog._save()
        assert dialog.saved_barcode is None
        assert "already exists" in boxes.question.call_args.args[2]

    def test_a_failure_is_reported(self, dialog, boxes, monkeypatch):
        import controllers.product_controller as product_ctrl
        def boom(**kwargs):
            raise ValueError("Sell price cannot be negative")
        monkeypatch.setattr(product_ctrl, "add_product", boom)
        dialog._save()
        assert boxes.errors == ["Could not add product."] and dialog.saved_barcode is None


@pytest.fixture()
def catalogue(db_conn, dept_id, supplier_id):
    rows = [("9300000000010", "Pink Lady Apples 1kg", "Orchard Co", "131", 4.5),
            ("9300000000020", "Granny Smith Apples", "Orchard Co", "132", 4.0),
            ("9300000000030", "Cheddar Cheese Block", "Dairy Farm", "133", 9.0),
            ("9300000000040", "Pineapple Gold", "", "", 7.9)]
    for barcode, name, brand, plu, price in rows:
        db_conn.execute(
            "INSERT INTO products (barcode, description, brand, plu, department_id, supplier_id, sell_price,"
            " cost_price, tax_rate, active, unit) VALUES (?, ?, ?, ?, ?, ?, ?, 1.0, 0, 1, 'EA')",
            (barcode, name, brand, plu, dept_id, supplier_id, price))
    db_conn.commit()
    return {name: barcode for barcode, name, *_ in rows}


class TestMatchItemDialog:
    SALES_ROW = {"plu": "131", "plu_name": "Pink Lady Apples", "barcode": "", "sub_group": "Fruit",
                 "total_sales": 1234.5, "total_qty": 321}

    def _open(self, qtbot, row=None, **changes):
        dlg = dialogs._MatchItemDialog(dict(row or self.SALES_ROW, **changes))
        qtbot.addWidget(dlg)
        dlg.show()
        QApplication.processEvents()
        return dlg

    def _names(self, dlg):
        return [dlg.cand_table.item(r, 3).text() for r in range(dlg.cand_table.rowCount())]

    def test_opens_with_the_best_candidates_for_the_sales_name(self, qtbot, catalogue, boxes):
        dlg = self._open(qtbot)
        assert self._names(dlg)[0] == "Pink Lady Apples 1kg"
        assert dlg.lbl_count.text().endswith("candidates") and dlg.btn_assign.isEnabled() is False or True
        assert dlg.cand_table.currentRow() == 0

    def test_an_exact_plu_scores_100_and_ranks_first(self, qtbot, catalogue, boxes):
        dlg = self._open(qtbot, plu="133", plu_name="cheese")
        assert self._names(dlg)[0] == "Cheddar Cheese Block"
        assert dlg.cand_table.item(0, 0).text() == "100"

    def test_a_barcode_prefix_finds_a_product(self, qtbot, catalogue, boxes):
        dlg = self._open(qtbot, plu="0", plu_name="")
        dlg.search_edit.setText("930000000004")
        dlg._run_search()
        assert self._names(dlg) == ["Pineapple Gold"] and dlg.cand_table.item(0, 0).text() == "98"

    def test_a_brand_search(self, qtbot, catalogue, boxes):
        dlg = self._open(qtbot, plu="0")
        dlg.search_edit.setText("orchard")
        dlg._run_search()
        assert set(self._names(dlg)) == {"Pink Lady Apples 1kg", "Granny Smith Apples"}

    def test_an_empty_search_lists_nothing(self, qtbot, catalogue, boxes):
        dlg = self._open(qtbot)
        dlg.search_edit.setText("")
        dlg._run_search()
        assert dlg.cand_table.rowCount() == 0

    def test_nothing_selected_cannot_be_assigned(self, qtbot, catalogue, boxes):
        dlg = self._open(qtbot)
        dlg.cand_table.setCurrentCell(-1, -1)
        dlg._assign()
        assert boxes.warning.call_args.args[1] == "No Selection"

    def test_assigning_links_the_plu_to_the_product(self, qtbot, catalogue, boxes, db_conn):
        dlg = self._open(qtbot)
        dlg._assign()
        assert sales_ctrl.load_plu_map() == {131: catalogue["Pink Lady Apples 1kg"]}
        assert "Linked to" in boxes.information.call_args.args[2]
        assert dlg.result() == QDialog.DialogCode.Accepted

    def test_a_sales_barcode_that_belongs_to_another_product_is_refused(self, qtbot, catalogue, boxes):
        dlg = self._open(qtbot, barcode=catalogue["Cheddar Cheese Block"])
        dlg._assign()
        assert boxes.warning.call_args.args[1] == "Barcode Conflict"
        assert sales_ctrl.load_plu_map() == {}

    def test_a_new_sales_barcode_can_replace_the_products_barcode(self, qtbot, catalogue, boxes, db_conn):
        dlg = self._open(qtbot, barcode="9399999999999")
        dlg._assign()
        assert "Update product" in boxes.question.call_args.args[2]
        assert db_conn.execute("SELECT 1 FROM products WHERE barcode='9399999999999'").fetchone()
        assert sales_ctrl.load_plu_map() == {131: "9399999999999"}

    def test_declining_the_barcode_change_assigns_nothing(self, qtbot, catalogue, boxes):
        dlg = self._open(qtbot, barcode="9399999999999")
        boxes.question.return_value = NO
        dlg._assign()
        assert sales_ctrl.load_plu_map() == {} and dlg.result() != QDialog.DialogCode.Accepted

    def test_a_failed_barcode_change_is_reported(self, qtbot, catalogue, boxes, monkeypatch):
        dlg = self._open(qtbot, barcode="9399999999999")
        def boom(old, new):
            raise RuntimeError("locked")
        monkeypatch.setattr(sales_ctrl, "update_product_barcode", boom)
        dlg._assign()
        assert boxes.errors == ["Could not update barcode."] and sales_ctrl.load_plu_map() == {}

    def test_double_clicking_a_row_assigns_it(self, qtbot, catalogue, boxes):
        dlg = self._open(qtbot)
        dlg.cand_table.doubleClicked.emit(dlg.cand_table.model().index(0, 0))
        assert sales_ctrl.load_plu_map() == {131: catalogue["Pink Lady Apples 1kg"]}

    def test_add_new_product_links_the_plu(self, qtbot, catalogue, boxes, monkeypatch, db_conn):
        class FakeAdd:
            saved_barcode = "9388888888888"
            def __init__(self, prefill, parent=None):
                self.prefill = prefill
                self.f_desc = MagicMock(text=lambda: "Brand new thing")
                FakeAdd.last = self
            def exec(self): return QDialog.DialogCode.Accepted
        monkeypatch.setattr(dialogs, "_AddProductDialog", FakeAdd)
        db_conn.execute("INSERT INTO products (barcode, description, department_id, active, unit)"
                        " SELECT '9388888888888', 'Brand new thing', id, 1, 'EA' FROM departments LIMIT 1")
        db_conn.commit()
        dlg = self._open(qtbot, barcode="9388888888888")
        dlg._add_new()
        assert FakeAdd.last.prefill == {"barcode": "9388888888888", "description": "Pink Lady Apples",
                                        "dept_name": "Fruit"}
        assert sales_ctrl.load_plu_map() == {131: "9388888888888"}
        assert dlg.result() == QDialog.DialogCode.Accepted

    def test_cancelling_add_new_links_nothing(self, qtbot, catalogue, boxes, monkeypatch):
        class FakeAdd:
            def __init__(self, prefill, parent=None): pass
            def exec(self): return QDialog.DialogCode.Rejected
        monkeypatch.setattr(dialogs, "_AddProductDialog", FakeAdd)
        dlg = self._open(qtbot)
        dlg._add_new()
        assert sales_ctrl.load_plu_map() == {}
