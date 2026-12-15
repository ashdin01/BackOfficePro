"""Per-product sales over time, and sale dates in movement history."""
from datetime import date

import pytest

import controllers.product_controller as product_ctrl
import controllers.sales_history_controller as ctrl
import models.sales_daily as sales_daily_model

TODAY = date(2026, 3, 18)  # a Wednesday


def _sale(db_conn, day, plu, qty=0, kg=0, dollars=0):
    db_conn.execute(
        "INSERT INTO sales_daily (sale_date, plu, quantity, weight_kg, sales_dollars)"
        " VALUES (?, ?, ?, ?, ?)", (day, plu, qty, kg, dollars))


@pytest.fixture
def mapped(test_db, product_barcode, db_conn):
    db_conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (101, ?)",
                    (product_barcode,))
    db_conn.commit()
    return product_barcode


def _history(barcode, group="week", days=None):
    return ctrl.get_history(barcode, group, days, today=TODAY)


def test_weeks_group_from_monday_and_flag_gaps(mapped, db_conn):
    _sale(db_conn, "2026-03-09", "101", 3, dollars=9)
    _sale(db_conn, "2026-03-15", "101", 4, dollars=12)
    _sale(db_conn, "2026-03-16", "101", 2, dollars=6)
    db_conn.commit()
    data = _history(mapped)
    assert [(p["start"].isoformat(), p["qty"], p["current"], p["missing_days"])
            for p in data["periods"]] == [
        ("2026-03-09", 7, False, 5), ("2026-03-16", 2, True, 1)]
    assert (data["total"], data["dollars"]) == (9, 27)
    assert data["weekly_average"] == pytest.approx(9 / 3 * 7)


@pytest.mark.parametrize("group, periods", [("day", 10), ("month", 1)])
def test_other_groupings(mapped, db_conn, group, periods):
    _sale(db_conn, "2026-03-09", "101", 3)
    db_conn.commit()
    assert len(_history(mapped, group)["periods"]) == periods


def test_pack_sales_count_as_single_units(mapped, db_conn):
    db_conn.execute("INSERT INTO product_selling_units (master_barcode, barcode, label, unit_qty)"
                    " VALUES (?, 'SIXPACK', '6 pack', 6)", (mapped,))
    db_conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (202, 'SIXPACK')")
    _sale(db_conn, "2026-03-10", "101", 1)
    _sale(db_conn, "2026-03-10", "202", 2)
    db_conn.commit()
    assert _history(mapped)["total"] == 13
    assert _history("SIXPACK")["total"] == 2


def test_weighed_product_is_in_kg(mapped, db_conn):
    db_conn.execute("UPDATE products SET variable_weight=1 WHERE barcode=?", (mapped,))
    _sale(db_conn, "2026-03-10", "101", 4, kg=1.25)
    db_conn.commit()
    data = _history(mapped)
    assert (data["unit"], data["total"]) == ("kg", 1.25)


def test_sales_filed_under_the_barcode_count(mapped, db_conn):
    """RetailPOS files a product with no PLU field under its barcode."""
    _sale(db_conn, "2026-03-10", mapped, 5)
    db_conn.commit()
    assert _history(mapped)["total"] == 5


def test_a_plu_mapped_elsewhere_is_not_counted(mapped, db_conn):
    db_conn.execute("UPDATE products SET sku='303' WHERE barcode=?", (mapped,))
    db_conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (303, 'OTHER')")
    _sale(db_conn, "2026-03-10", "303", 5)
    db_conn.commit()
    assert _history(mapped)["total"] == 0


def test_range_limits_periods(mapped, db_conn):
    _sale(db_conn, "2025-01-06", "101", 9)
    _sale(db_conn, "2026-03-10", "101", 1)
    db_conn.commit()
    assert _history(mapped, days=91)["total"] == 1
    assert _history(mapped)["total"] == 10


def test_unmapped_product_says_so(test_db, product_barcode):
    data = _history(product_barcode)
    assert not data["has_key"] and data["periods"] == []
    assert sales_daily_model.get_imported_dates() == []


def test_movement_history_dates_imported_sales_by_sale_day(test_db, product_barcode, db_conn):
    for kind, ref, when in [
            ("SALE", "SALE-2026-03-02-PLU101-Q3", "2026-03-20 02:00:00"),
            ("RECEIPT", "PO-1", "2026-03-10 02:00:00"),
            ("SALE", "R-POS-1", "2026-03-12 02:00:00")]:
        db_conn.execute(
            "INSERT INTO stock_movements (barcode, movement_type, quantity, reference, created_at)"
            " VALUES (?, ?, 1, ?, ?)", (product_barcode, kind, ref, when))
    db_conn.commit()
    rows = product_ctrl.get_movement_history(product_barcode)
    assert [r["reference"] for r in rows] == ["R-POS-1", "PO-1", "SALE-2026-03-02-PLU101-Q3"]
    assert rows[-1]["created_at"] == "2026-03-02"


def test_dialog_has_both_tabs(qtbot, mapped, db_conn):
    from views.products.sales_history_tab import SalesHistoryTab
    _sale(db_conn, date.today().isoformat(), "101", 2, dollars=5)
    db_conn.commit()
    tab = SalesHistoryTab(mapped)
    qtbot.addWidget(tab)
    tab.resize(800, 500)
    tab.grab()  # paints the chart
    assert tab.table.item(0, 1).text() == "2"
    assert "Total 2 units" in tab.summary.text()


@pytest.mark.parametrize("weighed, header, average", [(False, "Average per unit", "$2.50"),
                                                      (True, "Average per kg", "$4.00")])
def test_average_price_column(qtbot, mapped, db_conn, weighed, header, average):
    from views.products.sales_history_tab import SalesHistoryTab
    db_conn.execute("UPDATE products SET variable_weight=? WHERE barcode=?", (int(weighed), mapped))
    db_conn.execute("INSERT INTO sales_daily (sale_date, plu, quantity, weight_kg, sales_dollars)"
                    " VALUES (?, '101', 2, 1.25, 5)", (date.today().isoformat(),))
    db_conn.commit()
    tab = SalesHistoryTab(mapped)
    qtbot.addWidget(tab)
    assert tab.table.horizontalHeaderItem(3).text() == header
    assert tab.table.item(0, 3).text() == average
