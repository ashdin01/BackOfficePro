"""Selling units smaller than one: a half pineapple is exactly half a whole one."""
from datetime import date

import pytest

import controllers.product_controller as product_ctrl
import controllers.sales_history_controller as history_ctrl
import controllers.sales_report_controller as sales_ctrl
import models.bundle as bundle_model
import models.report as report_model
import models.sales_daily as sales_daily_model
from utils.quantity import fmt_qty

HALF = "0200132"


@pytest.fixture
def half(test_db, product_barcode, db_conn):
    """The test product as the whole, plus an existing half product linked by PLU."""
    db_conn.execute(
        "INSERT INTO products (barcode, description, sell_price, department_id)"
        " SELECT ?, 'Half', 4.0, department_id FROM products WHERE barcode=?",
        (HALF, product_barcode))
    db_conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (132, ?)", (HALF,))
    db_conn.commit()
    product_ctrl.add_selling_unit(product_barcode, None, "132", "Half", 0.5, 4.0)
    return product_barcode


def _soh(db_conn, barcode):
    return db_conn.execute(
        "SELECT quantity FROM stock_on_hand WHERE barcode=?", (barcode,)).fetchone()[0]


def test_plu_alone_links_the_existing_product(half):
    assert product_ctrl.get_selling_unit_master(HALF)["unit_qty"] == 0.5


def test_a_product_cannot_be_its_own_selling_unit(test_db, product_barcode):
    with pytest.raises(ValueError):
        product_ctrl.add_selling_unit(product_barcode, product_barcode, None, "x", 0.5, 1)


def test_imported_half_sales_take_exactly_half(half, db_conn):
    from scripts.import_sales import _resolve_barcode
    assert _resolve_barcode(db_conn, "132") == (half, 0.5)


def test_till_half_sale_and_refund(half, db_conn):
    db_conn.execute("INSERT OR REPLACE INTO stock_on_hand (barcode, quantity) VALUES (?, 8)",
                    (half,))
    db_conn.commit()
    sales_ctrl.record_pos_sale(
        "R-1", "2026-05-01", "a",
        [{"barcode": HALF, "qty": 1, "line_total": 4.0, "description": "Half"}])
    assert _soh(db_conn, half) == 7.5
    assert history_ctrl.get_history(half, "day", None)["total"] == 0.5
    sales_ctrl.record_pos_refund(
        "R-2", "R-1", "2026-05-01", "a",
        [{"barcode": HALF, "qty": 1, "line_total": 4.0, "description": "Half"}])
    assert _soh(db_conn, half) == 8
    assert history_ctrl.get_history(half, "day", None)["total"] == 0


def test_half_still_counts_as_one_item_in_a_bundle(half):
    assert bundle_model.resolve_barcode_unit_qty(HALF) == 1


@pytest.mark.parametrize("value, signed, text", [
    (7.5, False, "7.5"), (12.0, False, "12"), (-0.5, True, "-0.5"),
    (0.25, True, "+0.25"), (-0.0, False, "0")])
def test_fractions_are_shown_not_rounded(value, signed, text):
    assert fmt_qty(value, signed) == text


def test_selling_unit_dialog_accepts_a_quarter_and_fills_from_plu(
        qtbot, half, monkeypatch):
    from PyQt6.QtWidgets import QDialog, QLineEdit
    from views.products.product_edit import ProductEdit
    from views.widgets.qty_spin import QtySpinBox
    view = ProductEdit(half)
    qtbot.addWidget(view)
    seen = {}

    def fake_exec(dlg):
        edits = [e for e in dlg.findChildren(QLineEdit) if e.parent() is dlg]
        plu = next(e for e in edits if e.placeholderText().startswith("e.g. 134"))
        plu.setText("132")
        plu.editingFinished.emit()
        qty = dlg.findChild(QtySpinBox)
        qty.setValue(0.25)
        seen["qty"] = qty.value()
        seen["texts"] = [e.text() for e in edits]
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    view._selling_units_panel._add_selling_unit_popup()
    assert seen["qty"] == 0.25
    assert HALF in seen["texts"] and "Half" in seen["texts"]


def _cost(db_conn, barcode, cost, sell=None):
    db_conn.execute("UPDATE products SET cost_price=?, tax_rate=0 WHERE barcode=?", (cost, barcode))
    db_conn.commit()


def test_markup_and_margin():
    from utils.calculations import gross_profit_pct, markup_pct
    assert gross_profit_pct(11.0, 5.0, 10.0) == pytest.approx(50.0)
    assert markup_pct(11.0, 5.0, 10.0) == pytest.approx(100.0)
    assert markup_pct(11.0, 0.0, 10.0) is None and markup_pct(0, 5.0, 0) is None


def test_packaging_is_added_to_the_cost_of_a_sale(half, db_conn):
    _cost(db_conn, half, 4.0)
    su = product_ctrl.get_selling_units(half)[0]
    product_ctrl.update_selling_unit(su["id"], "Half", 0.5, "132", HALF, 4.0, 0.35, "Tub and lid")
    costing = product_ctrl.get_selling_unit_costing(HALF)
    assert costing["cost_price"] == pytest.approx(2.35)
    assert costing["cost_note"] == "Tub and lid"
    assert product_ctrl.get_product_by_barcode(half)["cost_price"] == 4.0  # untouched


def test_screens_show_margin_markup_and_note(qtbot, half, db_conn, monkeypatch):
    from PyQt6.QtWidgets import QDialog, QLabel
    from views.products.product_edit import ProductEdit
    _cost(db_conn, half, 4.0)
    su = product_ctrl.get_selling_units(half)[0]
    product_ctrl.update_selling_unit(su["id"], "Half", 0.5, "132", HALF, 4.0, 0.5, "Tub <500ml>")

    whole = ProductEdit(half)
    qtbot.addWidget(whole)
    table = whole._selling_units_panel.table
    assert [table.item(0, c).text() for c in (5, 6, 7)] == ["$2.50", "37.5%", "60.0%"]

    seen = {}

    def fake_exec(dlg):
        seen["cost"] = dlg.findChild(QLabel, "su_cost").text()
        seen["margin"] = dlg.findChild(QLabel, "su_margin").text()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    whole._selling_units_panel._edit_selling_unit_popup(su["id"])
    assert seen["cost"].startswith("$2.50 ex GST")
    assert "Margin 37.5%" in seen["margin"] and "Mark-up 60.0%" in seen["margin"]

    part = ProductEdit(HALF)
    qtbot.addWidget(part)
    text = part.lbl_gp.text()
    assert "37.5%" in text and "Mark-up" not in text and "Margin" not in text
    assert "Cost $" not in text and "Tub" not in text   # no cost note on Product Detail


def test_price_popup_previews_as_you_type(qtbot, test_db, monkeypatch):
    from PyQt6.QtWidgets import QDialog, QDoubleSpinBox, QLabel
    from views.widgets.margin_text import margin_html
    from views.widgets.text_popup import price_popup
    seen = []

    def fake_exec(dlg):
        label = dlg.findChild(QLabel, "price_preview")
        dlg.findChild(QDoubleSpinBox).setValue(8)
        seen.append(label.text())
        return 0

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    price_popup("t", "Sell", 4, preview=lambda v: margin_html(v, 4, 0))
    assert "Mark-up 100.0%" in seen[0]


def _priced_half(db_conn, half, packaging=0.5, price=5.0):
    """Whole costs $4; the half sells for `price` with `packaging` on top."""
    _cost(db_conn, half, 4.0)
    su = product_ctrl.get_selling_units(half)[0]
    product_ctrl.update_selling_unit(su["id"], "Half", 0.5, "132", HALF, price, packaging, "Tub")


def test_order_screen_sales_include_halves(half, db_conn):
    db_conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (131, ?)", (half,))
    for plu, qty in (("131", 2), ("132", 3)):
        db_conn.execute("INSERT INTO sales_daily (sale_date, plu, quantity)"
                        " VALUES ('2026-05-04', ?, ?)", (plu, qty))
    db_conn.commit()
    args = ("2026-05-01", "2026-05-31")
    assert sales_daily_model.get_sales_for_barcodes_range([half, HALF, "none"], *args) == {
        half: 3.5, HALF: 3, "none": None}
    assert sales_daily_model.get_sales_for_barcode_range(half, *args) == 3.5


def test_whole_with_only_part_plus_still_has_sales(half, db_conn):
    db_conn.execute("INSERT INTO sales_daily (sale_date, plu, quantity)"
                    " VALUES ('2026-05-04', '132', 1)")
    db_conn.commit()
    assert sales_daily_model.get_sales_for_barcode_range(half, "2026-05-01", "2026-05-31") == 0.5


def test_supplier_report_counts_halves_once(half, supplier_id, db_conn):
    db_conn.execute("UPDATE products SET supplier_id=?", (supplier_id,))
    db_conn.execute("INSERT INTO sales_daily (sale_date, plu, quantity) VALUES (?, '132', 3)",
                    (date.today().isoformat(),))
    db_conn.commit()
    rows, totals = report_model.get_supplier_sales(supplier_id)
    assert [r["barcode"] for r in rows] == [half]
    assert rows[0]["qty"][0] == 1.5 and totals[0] == 1.5


def test_gp_report_costs_a_half_from_the_whole(half, db_conn):
    _priced_half(db_conn, half)
    rows = {r["barcode"]: r for r in report_model.get_gp_data()}
    assert (rows[HALF]["cost_price"], rows[HALF]["sell_price"], rows[HALF]["gp_pct"]) == (2.5, 5.0, 50.0)
    assert HALF in {r["barcode"] for r in report_model.get_gp_data(gp_filter="healthy")}
    assert sum(r["product_count"] for r in report_model.get_gp_summary()) == len(rows)


def test_gp_tiers_allow_for_gst(test_db, product_barcode, db_conn):
    """$8 cost ex GST is $8.80 inc: 12% margin at $10, not 20%."""
    db_conn.execute("UPDATE products SET cost_price=8, sell_price=10, tax_rate=10"
                    " WHERE barcode=?", (product_barcode,))
    db_conn.commit()
    assert [r["barcode"] for r in report_model.get_gp_data(gp_filter="low")] == [product_barcode]
    assert report_model.get_gp_summary()[0]["low_gp"] == 1


def test_product_list_and_detail_use_the_selling_unit_costing(qtbot, half, db_conn):
    from views.products.product_edit import ProductEdit
    from views.products.product_list import ProductList
    _priced_half(db_conn, half)
    db_conn.execute("UPDATE products SET sell_price=4 WHERE barcode=?", (HALF,))  # drifted
    db_conn.commit()
    view = ProductList()
    qtbot.addWidget(view)
    view.load()
    row = next(r for r in range(view.table.rowCount()) if view.table.item(r, 0).text() == HALF)
    assert [view.table.item(row, c).text() for c in (8, 9, 10)] == ["$5.00", "$2.50", "50.0%"]
    part = ProductEdit(HALF)
    qtbot.addWidget(part)
    assert "50.0%" in part.lbl_gp.text() and "Mark-up" not in part.lbl_gp.text()


def _prices(db_conn):
    return (db_conn.execute("SELECT sell_price FROM products WHERE barcode=?", (HALF,)).fetchone()[0],
            product_ctrl.get_selling_units(HALF_MASTER[0])[0]["sell_price"])


HALF_MASTER = [None]


def test_saving_the_selling_unit_sets_the_parts_own_price(half, db_conn):
    HALF_MASTER[0] = half
    su = product_ctrl.get_selling_units(half)[0]
    product_ctrl.update_selling_unit(su["id"], "Half", 0.5, "132", HALF, 3.5)
    assert _prices(db_conn) == (3.5, 3.5)
    logged = db_conn.execute("SELECT new_value FROM audit_log WHERE entity_key=? AND field='sell_price'"
                             " ORDER BY id DESC", (HALF,)).fetchone()
    assert logged and float(logged[0]) == 3.5


def test_adding_a_selling_unit_sets_the_parts_own_price(test_db, product_barcode, db_conn):
    db_conn.execute("INSERT INTO products (barcode, description, sell_price, department_id)"
                    " SELECT ?, 'Pieces', 0, department_id FROM products WHERE barcode=?",
                    (HALF, product_barcode))
    db_conn.commit()
    product_ctrl.add_selling_unit(product_barcode, HALF, None, "Pieces", 0.5, 5.5)
    assert db_conn.execute("SELECT sell_price FROM products WHERE barcode=?",
                           (HALF,)).fetchone()[0] == 5.5


def test_changing_the_parts_price_on_its_own_page_updates_the_selling_unit(
        qtbot, half, db_conn):
    from views.products.product_edit import ProductEdit
    HALF_MASTER[0] = half
    view = ProductEdit(HALF)
    qtbot.addWidget(view)
    view._sell_price = 4.25
    view._save()
    assert _prices(db_conn) == (4.25, 4.25)


def test_part_page_allows_price_edits_but_not_cost(qtbot, half, db_conn, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    import views.products.product_edit as pe
    _cost(db_conn, half, 4.0)
    view = pe.ProductEdit(HALF)
    qtbot.addWidget(view)
    assert view.lbl_cost.text() == "$2.0000"          # worked out: half of $4.00
    monkeypatch.setattr(pe, "price_popup", lambda *a, **k: 6.0)
    view._edit_sell()
    assert view._sell_price == 6.0
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[1]))
    view._edit_cost()
    assert shown == ["Cost Price"]


def test_panel_flags_a_price_that_has_drifted(qtbot, half, db_conn):
    from views.products.product_edit import ProductEdit
    su = product_ctrl.get_selling_units(half)[0]
    product_ctrl.update_selling_unit(su["id"], "Half", 0.5, "132", HALF, 3.5)
    db_conn.execute("UPDATE products SET sell_price=9 WHERE barcode=?", (HALF,))
    db_conn.commit()
    view = ProductEdit(half)
    qtbot.addWidget(view)
    assert "$9.00" in view._selling_units_panel.table.item(0, 4).toolTip()
