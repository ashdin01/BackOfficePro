"""Refunds from RetailPOSPro made without a receipt."""
import pytest

import controllers.product_controller as product_ctrl
import controllers.sales_report_controller as ctrl

BC, DAY = "0200069", "2026-12-16"


@pytest.fixture
def melon(db_conn):
    dept = db_conn.execute("SELECT id FROM departments LIMIT 1").fetchone()["id"]
    db_conn.execute(
        "INSERT INTO products (barcode, description, department_id, plu) VALUES (?,?,?,?)",
        (BC, "Half Cantaloupe", dept, "69"))
    db_conn.execute("INSERT INTO stock_on_hand (barcode, quantity) VALUES (?, 10)", (BC,))
    db_conn.commit()
    return BC


def _refund(ref="RFD-1", restock=True, method="CASH", reason="Poor quality",
            barcode=BC, qty=1, lines=None):
    if lines is None:
        lines = [{"barcode": barcode, "qty": qty, "line_total": 3.95,
                  "description": "Half Cantaloupe"}]
    return ctrl.record_pos_open_refund(ref, DAY, "sam", method, reason, restock, lines,
                                       subtotal=3.95, gst_amount=0, total=3.95)


def _soh(conn, bc=BC):
    return conn.execute("SELECT quantity FROM stock_on_hand WHERE barcode=?", (bc,)).fetchone()[0]


def _moves(conn, ref="RFD-1"):
    return [(r["movement_type"], r["quantity"]) for r in conn.execute(
        "SELECT * FROM stock_movements WHERE reference=? ORDER BY id", (ref,))]


def test_back_on_the_shelf_adds_stock(melon, db_conn):
    assert _refund() is True
    assert _soh(db_conn) == 11
    assert _moves(db_conn) == [("RETURN", 1)]


def test_thrown_out_leaves_stock_and_records_wastage(melon, db_conn):
    assert _refund(restock=False) is True
    assert _soh(db_conn) == 10
    assert _moves(db_conn) == [("RETURN", 1), ("WASTAGE", -1)]


@pytest.mark.parametrize("restock", [True, False])
def test_sales_are_reduced_either_way(melon, db_conn, restock):
    _refund(restock=restock)
    row = db_conn.execute("SELECT * FROM sales_daily WHERE sale_date=? AND plu='69'", (DAY,)).fetchone()
    assert (row["quantity"], row["sales_dollars"]) == (-1, -3.95)


def test_retry_is_not_counted_twice(melon, db_conn):
    assert _refund() is True
    assert _refund() is False
    assert _soh(db_conn) == 11


def test_selling_unit_resolves_to_master(melon, db_conn):
    db_conn.execute(
        "INSERT INTO product_selling_units (master_barcode, barcode, unit_qty, label)"
        " VALUES (?, 'HALF', 0.5, 'Half')", (BC,))
    db_conn.commit()
    _refund(barcode="HALF")
    assert _soh(db_conn) == 10.5


@pytest.mark.parametrize("kwargs", [
    {"method": "ACCOUNT"}, {"reason": ""}, {"lines": []}, {"qty": 0},
])
def test_invalid_is_rejected_and_nothing_recorded(melon, db_conn, kwargs):
    with pytest.raises(ValueError):
        _refund(**kwargs)
    assert db_conn.execute("SELECT COUNT(*) FROM pos_open_refunds").fetchone()[0] == 0


def test_bad_date(melon):
    with pytest.raises(ValueError):
        ctrl.record_pos_open_refund("R", "nope", "sam", "CASH", "Other", True,
                                    [{"barcode": BC, "qty": 1, "line_total": 1}])


def test_receipt_can_be_looked_up(melon):
    _refund(method="EFTPOS", restock=False)
    txn = product_ctrl.get_transaction("RFD-1")
    assert txn["transaction_type"] == "REFUND"
    assert (txn["payment_method"], txn["reason"], txn["restocked"]) == ("EFTPOS", "Poor quality", 0)
    assert len(txn["items"]) == 1


class TestEndpoint:
    @pytest.fixture
    def post(self, monkeypatch):
        import api_server
        monkeypatch.setattr(api_server, "_sale_rate_ok", lambda ip: True)

        def _post(**over):
            body = {"reference": "RFD-API", "refund_date": DAY, "operator": "sam",
                    "payment_method": "CASH", "reason": "Damaged", "restock": True,
                    "lines": [{"barcode": BC, "qty": 1, "line_total": 3.95}]}
            body.update(over)
            with api_server.app.test_request_context(
                    "/api/v1/pos/open-refund", method="POST", json=body):
                resp, status = api_server.record_pos_open_refund()
                return status, resp.get_json()
        return _post

    def test_ok_then_duplicate(self, melon, post):
        assert post() == (200, {"ok": True, "reference": "RFD-API", "duplicate": False})
        assert post()[1]["duplicate"] is True

    @pytest.mark.parametrize("over,status", [
        ({"reference": ""}, 400), ({"restock": "yes"}, 400), ({"refund_date": "x"}, 400),
        ({"reason": ""}, 409), ({"payment_method": "IOU"}, 409),
    ])
    def test_rejections(self, melon, post, over, status):
        assert post(**over)[0] == status

    def test_rate_limited(self, post, monkeypatch):
        import api_server
        monkeypatch.setattr(api_server, "_sale_rate_ok", lambda ip: False)
        assert post()[0] == 429

    @pytest.mark.parametrize("error,status", [
        ("database is locked", 503), ("disk I/O error", 500),
    ])
    def test_database_errors(self, post, monkeypatch, error, status):
        import sqlite3
        def boom(*a, **k):
            raise sqlite3.OperationalError(error)
        monkeypatch.setattr(ctrl, "record_pos_open_refund", boom)
        assert post()[0] == status

    def test_unexpected_error(self, post, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("nope")
        monkeypatch.setattr(ctrl, "record_pos_open_refund", boom)
        assert post()[0] == 500
