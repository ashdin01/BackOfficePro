"""Seasonal Min/Max: when a season applies, and that ordering uses it."""
from datetime import date

import pytest

import controllers.season_controller as season_ctrl
import controllers.po_reorder_controller as reorder_ctrl
import models.dashboard as dashboard_model
import models.product as product_model
import models.product_merge as merge_model
import models.report as report_model
import models.season as season_model
import models.stock_on_hand as stock_model
from database.migrations import apply_migrations
from database.schema import SEASON_NOW_VIEW


@pytest.fixture
def shop(test_db):
    apply_migrations()
    from database.connection import db_conn
    with db_conn() as conn:
        conn.execute("INSERT INTO departments (code, name) VALUES ('GRO', 'Grocery')")
        dept = conn.execute("SELECT id FROM departments WHERE code='GRO'").fetchone()[0]
        conn.execute("INSERT INTO suppliers (code, name) VALUES ('PUD', 'Pud')")
        sup = conn.execute("SELECT id FROM suppliers WHERE code='PUD'").fetchone()[0]
        for barcode in ("111", "222"):
            conn.execute(
                "INSERT INTO products (barcode, description, department_id, supplier_id,"
                " reorder_point, reorder_max) VALUES (?,?,?,?,2,2)",
                (barcode, f"Pudding {barcode}", dept, sup))
            conn.execute("INSERT INTO stock_on_hand (barcode, quantity) VALUES (?, 3)", (barcode,))
        conn.commit()
    return sup


def _season(levels, *, start="01-01", end="12-31", active=True, season_id=None):
    return season_ctrl.save(season_id, "Xmas", start_md=start, end_md=end,
                            active=active, levels=levels)


def test_season_levels_drive_every_reader(shop):
    assert reorder_ctrl.get_reorder_recommendations(shop) == []
    _season([("111", 10, 12)])
    [rec] = reorder_ctrl.get_reorder_recommendations(shop)
    assert (rec["barcode"], rec["reorder_point"], rec["reorder_max"]) == ("111", 10, 12)
    [row] = report_model.get_reorder_items()
    assert (row["reorder_point"], row["suggested_qty"]) == (10, 9)
    assert dashboard_model.get_stats()["low_stock_count"] == 1
    assert [r["barcode"] for r in stock_model.get_below_reorder()] == ["111"]
    line = reorder_ctrl.lookup_product_for_po("111", None, None, False)
    assert (line["reorder_point"], line["suggested_qty"]) == (10, 9)
    # the product itself keeps its normal levels
    assert product_model.get_by_barcode("111")["reorder_max"] == 2


def test_switched_off_and_deleted_seasons_do_nothing(shop):
    season = _season([("111", 10, 12)], active=False)
    assert season_model.get_current(["111"]) == {}
    _season([("111", 10, 12)], season_id=season)
    assert season_model.get_current(["111"])["111"]["max_qty"] == 12
    season_ctrl.delete(season)
    assert season_model.get_current(["111"]) == {}


@pytest.mark.parametrize("start, end, day, running", [
    ("11-15", "12-13", "11-14", False),
    ("11-15", "12-13", "11-15", True),
    ("11-15", "12-13", "12-13", True),
    ("11-15", "12-13", "12-14", False),
    ("12-20", "01-05", "12-31", True),
    ("12-20", "01-05", "01-05", True),
    ("12-20", "01-05", "06-01", False),
])
def test_dates_including_new_year(shop, start, end, day, running):
    _season([("111", 10, 12)], start=start, end=end)
    from database.connection import db_conn
    with db_conn() as conn:
        conn.execute("DROP VIEW season_now")
        conn.execute(SEASON_NOW_VIEW.format(today=f"'{day}'"))
        conn.commit()
    assert bool(season_model.get_current(["111"])) is running
    season = season_ctrl.get_all(date(2028, int(day[:2]), int(day[3:])))[0]
    assert (season["status"] == "Running now") is running


def test_overlapping_seasons_take_the_higher_levels(shop):
    _season([("111", 10, 12)])
    _season([("111", 4, 20)])
    current = season_model.get_current(["111"])["111"]
    assert (current["min_qty"], current["max_qty"]) == (10, 20)


def test_max_below_min_is_refused(shop):
    with pytest.raises(ValueError):
        _season([("111", 5, 4)])


def test_levels_follow_a_barcode_change_and_a_merge(shop):
    season = _season([("111", 10, 12)])
    product_model.rename_barcode("111", "333")
    assert [i["barcode"] for i in season_model.get_items(season)] == ["333"]
    merge_model.merge("333", "222", user="test")
    assert [i["barcode"] for i in season_model.get_items(season)] == ["222"]
