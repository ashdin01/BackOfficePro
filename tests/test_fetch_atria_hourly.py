"""Tests for scripts/fetch_atria_hourly.py (Customer Movement hourly import).

Fixtures are synthetic MHTML built to the documented report layout; the real
October 2026 files can be dropped into tests/fixtures/CustomerMovement/ to
enable the reference-CSV comparison test.
"""
import csv
import datetime
from pathlib import Path

import pytest

import scripts.fetch_atria_hourly as H
import scripts.fetch_atria_sales as F


def make_mhtml(rows, total_c=None, total_s=None, closed=False):
    """rows: [(label, customers, sales, ipc, spc)]"""
    cells = ["HourlyMovement", "Report from 30/11/2026 to 30/11/2026",
             "Store : 1 - Little Red Apple", "Hour Of Day", "Customers /", "Hour"]
    for label, c, s, ipc, spc in rows:
        cells += [label, str(c), f"{s:,.2f}", f"{ipc:.2f}", f"{spc:,.2f}"]
    if not closed:
        tc = sum(r[1] for r in rows) if total_c is None else total_c
        ts = sum(r[2] for r in rows) if total_s is None else total_s
        cells += ["Hourly Average", "12", "$404.15", "Day Of Week", "Mon", "5",
                  "Total Sales", str(tc), f"${ts:,.2f}", "5.05", "33.68"]
    body = "".join(f"<td><span>{c}</span></td>" for c in cells)
    html = f"<html><head><style>x{{}}</style><script>var a=1;</script></head><body><table><tr>{body}</tr></table></body></html>"
    return (
        "MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary=\"BND\"\r\n\r\n"
        "--BND\r\nContent-Type: text/html; charset=utf-8\r\n\r\n" + html + "\r\n--BND--\r\n"
    ).encode()


ROWS = [("9AM - 10AM", 5, 121.21, 2.80, 24.24),
        ("12PM - 1PM", 20, 800.00, 5.00, 40.00),
        ("7PM - 8PM", 3, 60.50, 2.00, 20.17)]


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "OUTPUT_DIR", tmp_path / "ATRIA_Reports")
    monkeypatch.setattr(F, "LOG_DIR", tmp_path / "ATRIA_Reports" / "logs")
    monkeypatch.setattr(F, "setup_logging", lambda: None)
    monkeypatch.setattr(H, "HOURLY_DIR", tmp_path / "CustomerMovement")


class TestParse:
    def test_rows_and_totals(self):
        rows, tot = H.parse_customer_movement(make_mhtml(ROWS))
        assert [r["hour"] for r in rows] == [9, 12, 19]
        assert rows[0] == {"hour": 9, "customers": 5, "sales": 121.21,
                           "items_per_customer": 2.80, "sales_per_customer": 24.24}
        assert tot == {"customers": 28, "sales": 981.71}

    def test_thousands_separator(self):
        rows, _ = H.parse_customer_movement(make_mhtml([("4PM - 5PM", 27, 1026.36, 6.04, 38.01)]))
        assert rows[0]["sales"] == 1026.36

    @pytest.mark.parametrize("label,hour", [("12PM - 1PM", 12), ("12AM - 1AM", 0),
                                            ("7PM - 8PM", 19), ("8AM - 9AM", 8)])
    def test_hour_edges(self, label, hour):
        assert H.hour_from_label(label) == hour

    def test_total_mismatch_raises(self):
        with pytest.raises(ValueError):
            H.parse_customer_movement(make_mhtml(ROWS, total_c=29))
        with pytest.raises(ValueError):
            H.parse_customer_movement(make_mhtml(ROWS, total_s=990.00))

    def test_sales_within_tolerance(self):
        H.parse_customer_movement(make_mhtml(ROWS, total_s=981.72))

    def test_closed_day(self):
        rows, tot = H.parse_customer_movement(make_mhtml([], closed=True))
        assert rows == [] and tot == {"customers": 0, "sales": 0.0}


def _count(db_conn, table="sales_hourly"):
    return db_conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


class TestImport:
    def test_import_and_idempotent(self, db_conn):
        day = datetime.date(2026, 11, 30)
        rows, tot = H.parse_customer_movement(make_mhtml(ROWS))
        H.import_day(day, rows, tot)
        H.import_day(day, rows, tot)
        assert _count(db_conn) == 3
        log = db_conn.execute("SELECT * FROM atria_hourly_import_log").fetchone()
        assert (log["status"], log["row_count"], log["customers"]) == ("OK", 3, 28)

    def test_closed_day_logged_ok_no_rows(self, db_conn):
        rows, tot = H.parse_customer_movement(make_mhtml([], closed=True))
        H.import_day(datetime.date(2026, 12, 25), rows, tot)
        assert _count(db_conn) == 0
        assert db_conn.execute("SELECT status FROM atria_hourly_import_log").fetchone()[0] == "OK"

    def test_mismatch_logs_error_no_rows(self, db_conn):
        with pytest.raises(ValueError):
            H._import_raw(datetime.date(2026, 11, 30), make_mhtml(ROWS, total_c=99))
        assert _count(db_conn) == 0
        r = db_conn.execute("SELECT status, error_message FROM atria_hourly_import_log").fetchone()
        assert r["status"] == "ERROR" and "do not match" in r["error_message"]

    def test_error_replaces_previous_good_rows(self, db_conn):
        day = datetime.date(2026, 11, 30)
        H._import_raw(day, make_mhtml(ROWS))
        with pytest.raises(ValueError):
            H._import_raw(day, make_mhtml(ROWS, total_c=99))
        assert _count(db_conn) == 0

    def test_from_files_twice(self, db_conn, tmp_path):
        d = tmp_path / "files"; d.mkdir()
        for n in (1, 2):
            (d / f"CustomerMovement_2026-10-0{n}.mhtml").write_bytes(make_mhtml(ROWS))
        assert H.import_from_files(str(d)) == 0
        assert H.import_from_files(str(d)) == 0
        assert _count(db_conn) == 6


class TestSync:
    def test_skips_non_atria_store(self, monkeypatch):
        monkeypatch.setattr(F, "_active_store_is_atria_store", lambda: False)
        r = H.sync_missing_hourly_days()
        assert r["skipped_reason"] and not r["imported"]

    def test_missing_dates_retry_errors(self, db_conn):
        y = datetime.date.today() - datetime.timedelta(days=1)
        H.record_error(y, "boom")
        assert y in H._missing_hourly_dates(2)
        H.import_day(y, [], {"customers": 0, "sales": 0.0})
        assert y not in H._missing_hourly_dates(2)

    def test_per_day_failure_continues(self, db_conn, monkeypatch):
        monkeypatch.setattr(F, "_active_store_is_atria_store", lambda: True)
        monkeypatch.setattr(H, "_new_session", lambda: object())
        monkeypatch.setattr(F, "create_client", lambda s: "c")
        calls = []
        def fake_fetch(session, day, cid=None):
            calls.append(day)
            if len(calls) == 1:
                raise RuntimeError("down")
            return make_mhtml(ROWS)
        monkeypatch.setattr(H, "fetch_day", fake_fetch)
        r = H.sync_missing_hourly_days(days=2)
        assert len(r["failed"]) == 1 and len(r["imported"]) == 1

    def test_login_failure_never_raises(self, db_conn, monkeypatch):
        monkeypatch.setattr(F, "_active_store_is_atria_store", lambda: True)
        def boom(): raise RuntimeError("no creds")
        monkeypatch.setattr(H, "_new_session", boom)
        assert H.sync_missing_hourly_days()["skipped_reason"] == "no creds"


FIXTURES = Path(__file__).parent / "fixtures" / "CustomerMovement"

@pytest.mark.skipif(not (FIXTURES / "CustomerMovement_hourly_2026-10-01_to_2026-10-31.csv").exists(),
                    reason="real October 2026 fixtures not copied from shop PC")
def test_october_matches_reference_csv():
    ref = list(csv.DictReader(open(FIXTURES / "CustomerMovement_hourly_2026-10-01_to_2026-10-31.csv")))
    got = []
    for d in range(1, 32):
        day = datetime.date(2026, 10, d)
        rows, _ = H.parse_customer_movement((FIXTURES / f"CustomerMovement_{day}.mhtml").read_bytes())
        got += [(day.isoformat(), r) for r in rows]
    assert len(got) == len(ref)
    for (ds, r), c in zip(got, ref):
        assert ds == c["sale_date"] and r["hour"] == int(c["hour"])
        assert r["customers"] == int(c["customers"]) and abs(r["sales"] - float(c["sales"])) < 0.005


def _down(*a, **kw):
    raise RuntimeError("network down")


def _log_row(db_conn, day):
    return db_conn.execute("SELECT status, error_message FROM atria_hourly_import_log "
                           "WHERE sale_date=?", (day.isoformat(),)).fetchone()


class TestDownloadFailures:
    @pytest.fixture(autouse=True)
    def _offline(self, monkeypatch):
        monkeypatch.setattr(H, "_new_session", lambda: object())
        monkeypatch.setattr(F, "create_client", lambda s: "c")
        monkeypatch.setattr(H, "fetch_day", _down)
        monkeypatch.setattr(H, "BACKFILL_DELAY_SECONDS", 0)

    def test_backfill_logs_each_failed_day(self, db_conn):
        start, end = datetime.date(2026, 11, 1), datetime.date(2026, 11, 2)
        assert H.backfill(start, end) == 1
        for day in (start, end):
            assert tuple(_log_row(db_conn, day)) == ("ERROR", "network down")

    def test_forced_backfill_keeps_good_day(self, db_conn):
        day = datetime.date(2026, 11, 30)
        H._import_raw(day, make_mhtml(ROWS))
        assert H.backfill(day, day, force=True) == 1
        assert _count(db_conn) == 3 and _log_row(db_conn, day)["status"] == "OK"

    def test_forced_daily_run_keeps_good_day(self, db_conn):
        day = datetime.date.today() - datetime.timedelta(days=1)
        H._import_raw(day, make_mhtml(ROWS))
        assert H.main(["--force"]) == 1
        assert _count(db_conn) == 3 and _log_row(db_conn, day)["status"] == "OK"

    def test_daily_run_logs_failure(self, db_conn):
        day = datetime.date.today() - datetime.timedelta(days=1)
        assert H.main([]) == 1
        assert _log_row(db_conn, day)["status"] == "ERROR"

    def test_save_failure_keeps_good_day(self, db_conn, monkeypatch):
        day = datetime.date(2026, 11, 30)
        H._import_raw(day, make_mhtml(ROWS))
        monkeypatch.setattr(H, "import_day", _down)
        with pytest.raises(RuntimeError):
            H._import_raw(day, make_mhtml(ROWS))
        assert _count(db_conn) == 3 and _log_row(db_conn, day)["status"] == "OK"


# ── Controller + UI ───────────────────────────────────────────────────────────

class TestHourlyController:
    def _load(self, dates):
        for d in dates:
            H._import_raw(d, make_mhtml(ROWS))

    def test_weekday_average_counts_traded_days_only(self, db_conn):
        import controllers.hourly_sales_controller as C
        # Mondays 2026-10-05, 10-12; a closed Monday 10-19 must not dilute averages? it is
        # a closed (0 customer) day so it is not "traded".
        self._load([datetime.date(2026, 10, 5), datetime.date(2026, 10, 12)])
        H.import_day(datetime.date(2026, 10, 19), [], {"customers": 0, "sales": 0.0})
        res = C.weekday_hour_averages("2026-10-01", "2026-10-31")
        assert res["days"][0] == 2
        assert res["cells"][(0, 9)] == (5.0, 121.21)

    def test_missing_hour_counts_zero_on_traded_day(self, db_conn):
        import controllers.hourly_sales_controller as C
        H._import_raw(datetime.date(2026, 10, 5), make_mhtml(ROWS))
        H._import_raw(datetime.date(2026, 10, 12), make_mhtml(ROWS[:1]))
        res = C.weekday_hour_averages("2026-10-01", "2026-10-31", [0])
        assert res["cells"][(0, 12)][0] == 10.0   # 20 on one day, 0 (absent) on the other

    def test_weekday_filter(self, db_conn):
        import controllers.hourly_sales_controller as C
        self._load([datetime.date(2026, 10, 5), datetime.date(2026, 10, 6)])
        res = C.weekday_hour_averages("2026-10-01", "2026-10-31", [1])
        assert set(res["days"]) == {1}


def test_hourly_tab_renders(qtbot, db_conn):
    from views.reports.hourly_sales_tab import HourlySalesTab
    for d in (datetime.date(2026, 10, 5), datetime.date(2026, 10, 12)):
        H._import_raw(d, make_mhtml(ROWS))
    tab = HourlySalesTab(); qtbot.addWidget(tab)
    from PyQt6.QtCore import QDate
    tab.day_edit.setDate(QDate(2026, 10, 5))
    assert tab.day_table.rowCount() == 4        # 3 hours + total
    assert tab.day_table.item(3, 1).text() == "28"
    tab.r_from.setDate(QDate(2026, 10, 1)); tab.r_to.setDate(QDate(2026, 10, 31))
    tab.load_range()
    assert tab.heat.item(0, 9 - 6).text() == "5.0"
    assert "Last hourly import" in tab.status.text()


# ── RetailPOS source ──────────────────────────────────────────────────────────

def _pos_sale(db_conn, ref, date, sold_at, total, items=2):
    db_conn.execute(
        "INSERT INTO pos_sales (reference, sale_date, total, sold_at, item_count) VALUES (?,?,?,?,?)",
        (ref, date, total, sold_at, items))
    db_conn.commit()


class TestPosSource:
    def test_day_hours_groups_by_sold_at_hour(self, db_conn):
        import controllers.hourly_sales_controller as C
        _pos_sale(db_conn, "A", "2026-10-05", "2026-10-05 09:10:00", 10.0, 2)
        _pos_sale(db_conn, "B", "2026-10-05", "2026-10-05 09:50:00", 20.0, 4)
        _pos_sale(db_conn, "C", "2026-10-05", "2026-10-05 14:00:00", 5.0, 1)
        rows = C.day_hours("2026-10-05", C.SOURCE_POS)
        assert [r["hour"] for r in rows] == [9, 14]
        assert rows[0]["customers"] == 2 and rows[0]["sales_dollars"] == 30.0
        assert rows[0]["items_per_customer"] == 3.0 and rows[0]["sales_per_customer"] == 15.0

    def test_falls_back_to_received_at(self, db_conn):
        import controllers.hourly_sales_controller as C
        db_conn.execute("INSERT INTO pos_sales (reference, sale_date, total, received_at) "
                        "VALUES ('OLD','2026-10-05',8.0,'2026-10-05 11:30:00')")
        db_conn.commit()
        assert C.day_hours("2026-10-05", C.SOURCE_POS)[0]["hour"] == 11

    def test_weekday_averages_pos(self, db_conn):
        import controllers.hourly_sales_controller as C
        _pos_sale(db_conn, "A", "2026-10-05", "2026-10-05 09:10:00", 10.0)
        _pos_sale(db_conn, "B", "2026-10-12", "2026-10-12 09:10:00", 30.0)
        _pos_sale(db_conn, "C", "2026-10-12", "2026-10-12 09:20:00", 10.0)
        res = C.weekday_hour_averages("2026-10-01", "2026-10-31", source=C.SOURCE_POS)
        assert res["days"][0] == 2 and res["cells"][(0, 9)] == (1.5, 25.0)

    def test_sources_do_not_mix(self, db_conn):
        import controllers.hourly_sales_controller as C
        H._import_raw(datetime.date(2026, 10, 5), make_mhtml(ROWS))
        assert C.day_hours("2026-10-05", C.SOURCE_POS) == []


class TestPosSaleApi:
    def test_sold_at_stored(self, db_conn, product_barcode):
        import controllers.sales_report_controller as S
        S.record_pos_sale("R1", "2026-10-05", "op",
                          [{"barcode": product_barcode, "qty": 1, "line_total": 5.0}],
                          total=5.0, sold_at="2026-10-05 10:15:00")
        r = db_conn.execute("SELECT sold_at, item_count FROM pos_sales WHERE reference='R1'").fetchone()
        assert (r["sold_at"], r["item_count"]) == ("2026-10-05 10:15:00", 1)


# ── Compare dates ─────────────────────────────────────────────────────────────

TUESDAYS = ["2026-10-06", "2026-10-13"]


def _load_tuesdays():
    H._import_raw(datetime.date(2026, 10, 6), make_mhtml(ROWS))
    H._import_raw(datetime.date(2026, 10, 13), make_mhtml(ROWS[:1]))
    H._import_raw(datetime.date(2026, 10, 14), make_mhtml(ROWS))   # a Wednesday


class TestCompareDates:
    def test_traded_dates_filters_weekday(self, db_conn):
        import controllers.hourly_sales_controller as C
        _load_tuesdays()
        assert C.traded_dates("2026-10-01", "2026-10-31", [1]) == TUESDAYS

    def test_sales_totals_change_and_average(self, db_conn):
        import controllers.hourly_sales_controller as C
        _load_tuesdays()
        d = C.compare_dates(TUESDAYS, C.METRIC_SALES)
        assert d["hours"][0] == 9 and d["hours"][-1] == 19
        assert d["rows"][0]["total"] == pytest.approx(981.71)
        assert d["rows"][0]["change"] is None
        assert d["rows"][1]["change"] == pytest.approx((121.21 - 981.71) / 981.71 * 100)
        assert d["average"]["values"][3] == pytest.approx(400.0)   # noon: 800 and none

    def test_per_customer_is_weighted(self, db_conn):
        import controllers.hourly_sales_controller as C
        _load_tuesdays()
        d = C.compare_dates(TUESDAYS, C.METRIC_PER_CUSTOMER)
        assert d["average"]["total"] == pytest.approx((981.71 + 121.21) / 33)

    def test_nothing_selected(self, db_conn):
        import controllers.hourly_sales_controller as C
        for metric in C.METRICS:
            assert C.comparison_grid([], metric) == ([], [])
            assert C.comparison_csv([], metric) == ([], [])

    def test_combined_grid_hours_down_dates_across(self, db_conn):
        import controllers.hourly_sales_controller as C
        _load_tuesdays()
        headers, rows = C.comparison_grid(TUESDAYS)
        assert headers == ["Hour", "Tue 06/10/2026", "Tue 13/10/2026", "Average (2 dates)"]
        assert rows[0] == ["9AM - 10AM", "5 (17.86%) / $121.21 (12.35%)",
                           "5 (100.00%) / $121.21 (100.00%)",
                           "5.0 (30.30%) / $121.21 (21.98%)"]
        noon = rows[3]
        assert noon[0] == "12PM - 1PM" and noon[2] == ""
        assert rows[-2] == ["Day total", "28 / $981.71", "5 / $121.21", "16.5 / $551.46"]
        assert rows[-1] == ["Sales change", "-", "-87.7%", ""]

    def test_combined_csv_one_measure_per_row(self, db_conn):
        import controllers.hourly_sales_controller as C
        _load_tuesdays()
        headers, rows = C.comparison_csv(TUESDAYS)
        assert headers[:3] == ["Hour", "Measure", "Tue 06/10/2026"]
        assert [r[1] for r in rows[:4]] == ["Customers", "Customer %", "Sales $", "Sales %"]
        assert rows[2][2:] == [121.21, 121.21, 121.21]
        assert rows[-1][1:4] == ["Sales change %", "", -87.65]


def test_compare_view_and_exports(qtbot, db_conn, tmp_path, monkeypatch):
    from PyQt6.QtCore import QDate, Qt
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    import views.reports.hourly_sales_tab as V
    _load_tuesdays()
    tab = V.HourlySalesTab(); qtbot.addWidget(tab)
    tab.c_from.setDate(QDate(2026, 10, 1)); tab.c_to.setDate(QDate(2026, 10, 31))
    assert tab.c_dates.count() == 2 and tab.c_table.rowCount() == 13   # 11 hours + total + change

    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    monkeypatch.setattr(V, "open_with_default_app", lambda p: None)
    for kind, export in (("csv", tab.export_csv), ("pdf", tab.export_pdf)):
        out = tmp_path / f"o.{kind}"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, o=out: (str(o), ""))
        export()
        assert out.stat().st_size > 0
    rows = list(csv.reader(open(tmp_path / "o.csv", encoding="utf-8-sig")))
    assert rows[1][2] == "Tue 06/10/2026" and rows[4][:3] == ["9AM - 10AM", "Sales $", "121.21"]
    assert (tmp_path / "o.pdf").read_bytes().startswith(b"%PDF")
    assert tab.c_metric.currentText() == "Combined"
    assert tab.c_table.verticalHeaderItem(0).text() == "9AM - 10AM"

    for i in range(tab.c_metric.count()):          # every measure displays and exports
        tab.c_metric.setCurrentIndex(i)
        for kind, export in (("csv", tab.export_csv), ("pdf", tab.export_pdf)):
            out = tmp_path / f"m{i}.{kind}"
            monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, o=out: (str(o), ""))
            export()
            assert out.stat().st_size > 0

    tab.c_dates.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert tab.c_table.columnCount() == 2          # one date + average
