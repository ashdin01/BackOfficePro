"""Timestamps are stored in UTC; "today" and anything shown must be local."""
import time
from datetime import date, datetime, timedelta, timezone

import pytest

import models.product_batches as batches_model
import models.purchase_order as po_model
import models.report as report_model
import models.user as user_model
from utils.dates import local_timestamp

pytestmark = pytest.mark.skipif(not hasattr(time, "tzset"),
                                reason="cannot switch timezone on this platform")


@pytest.fixture(autouse=True)
def other_day_zone(monkeypatch):
    """A zone whose calendar date differs from UTC's right now."""
    ahead = datetime.now(timezone.utc).hour >= 12
    monkeypatch.setenv("TZ", "Etc/GMT-14" if ahead else "Etc/GMT+12")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _iso(days):
    return (date.today() + timedelta(days=days)).isoformat()


def test_local_timestamp_converts_utc():
    utc = datetime.now(timezone.utc).replace(microsecond=0)
    shown = local_timestamp(utc.strftime("%Y-%m-%d %H:%M:%S"))
    assert shown == utc.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    assert shown[:10] != utc.date().isoformat()


@pytest.mark.parametrize("value, shown", [
    (None, ""), ("", ""), ("2026-03-04", "2026-03-04"), ("junk", "junk")])
def test_local_timestamp_leaves_other_values(value, shown):
    assert local_timestamp(value) == shown


def test_expiry_window(test_db, product_barcode):
    batches_model.add_batch(product_barcode, _iso(5), 1)
    batches_model.add_batch(product_barcode, _iso(6), 2)
    assert [b["qty_received"] for b in batches_model.get_expiring_batches(days=5)] == [1]


def test_movement_date_filter_uses_local_day(test_db, product_barcode, db_conn):
    db_conn.execute("INSERT INTO stock_movements (barcode, movement_type, quantity)"
                    " VALUES (?, 'ADJUSTMENT_IN', 1)", (product_barcode,))
    db_conn.commit()
    rows = report_model.get_stock_movements(date_from=_iso(0), date_to=_iso(0))
    assert len(rows) == 1


def test_upcoming_deliveries_window(test_db, supplier_id):
    po_model.create(supplier_id, delivery_date=_iso(3))
    po_model.create(supplier_id, delivery_date=_iso(4))
    assert [p["delivery_date"] for p in po_model.get_upcoming_deliveries(days=3)] == [_iso(3)]


def test_rsa_expiry_window(test_db, db_conn):
    db_conn.execute("UPDATE users SET active=1, rsa_expiry_date=?", (_iso(4),))
    db_conn.commit()
    assert user_model.get_expiring_rsa_certs(days=3) == []
    assert user_model.get_expiring_rsa_certs(days=4)


@pytest.mark.parametrize("hours, deleted", [(23, 0), (25, 1)])
def test_cancelled_po_cleanup_waits_24_hours(test_db, supplier_id, db_conn, hours, deleted):
    po_id = po_model.create(supplier_id)
    db_conn.execute(
        "UPDATE purchase_orders SET status='CANCELLED', updated_at=datetime('now', ?)"
        " WHERE id=?", (f"-{hours} hours", po_id))
    db_conn.commit()
    assert po_model.cleanup_old_pos() == deleted
