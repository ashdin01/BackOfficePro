"""Daily sales report: the figures, the one-page PDF, sending once, and the settings screen."""
import re
import sys
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from unittest.mock import MagicMock
from PyQt6.QtWidgets import QApplication, QMessageBox

import controllers.daily_report_controller as ctrl
import controllers.settings_controller as settings_ctrl
import models.daily_report as model
import utils.email_graph as graph

DAY = date(2026, 10, 24)          # a Saturday
TODAY = DAY + timedelta(days=1)


def _product(conn, dept_id, barcode, plu, name, cost, tax, unit="EA", weighed=0):
    conn.execute(
        "INSERT INTO products (barcode, description, department_id, cost_price, tax_rate, unit,"
        " variable_weight, active) VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
        (barcode, name, dept_id, cost, tax, unit, weighed))
    conn.execute("INSERT INTO plu_barcode_map (plu, barcode) VALUES (?, ?)", (plu, barcode))


def _sale(conn, plu, dollars, qty=0, kg=0, day=DAY, name=""):
    conn.execute("INSERT INTO sales_daily (sale_date, plu, plu_name, quantity, weight_kg, sales_dollars)"
                 " VALUES (?, ?, ?, ?, ?, ?)", (day.isoformat(), str(plu), name, qty, kg, dollars))


@pytest.fixture()
def shop(db_conn, dept_id):
    """A day with a GST item, a weighed item, a half pineapple, an uncosted item and an unmatched PLU."""
    _product(db_conn, dept_id, "A", 1, "Cider", cost=6.0, tax=10)                    # 2 sold for $22 inc
    _product(db_conn, dept_id, "B", 2, "Cheese", cost=10.0, tax=0, unit="kg", weighed=1)   # 3 kg for $60
    _product(db_conn, dept_id, "C", 3, "Pineapple whole", cost=4.0, tax=0)
    _product(db_conn, dept_id, "D", 4, "Pineapple half", cost=0, tax=0)              # 4 halves for $16
    _product(db_conn, dept_id, "E", 5, "Loose apples", cost=0, tax=0)                # $12, no cost
    db_conn.execute("INSERT INTO product_selling_units (master_barcode, barcode, label, unit_qty, sell_price,"
                    " packaging_cost) VALUES ('C', 'D', 'Half', 0.5, 4, 0.25)")
    _sale(db_conn, 1, 22.0, qty=2)
    _sale(db_conn, 2, 60.0, qty=5, kg=3)
    _sale(db_conn, 4, 16.0, qty=4)
    _sale(db_conn, 5, 12.0, qty=3)
    _sale(db_conn, 999, 10.0, qty=1, name="Mystery key")
    _sale(db_conn, 1, 100.0, qty=9, day=DAY - timedelta(days=7))
    _sale(db_conn, 1, 30.0, qty=3, day=date(2026, 10, 1))
    for hour, customers in ((9, 10), (10, 15)):
        db_conn.execute("INSERT INTO sales_hourly (sale_date, hour, customers, sales_dollars) VALUES (?,?,?,60)",
                        (DAY.isoformat(), hour, customers))
    db_conn.execute("INSERT INTO sales_hourly (sale_date, hour, customers, sales_dollars) VALUES (?,9,20,100)",
                    ((DAY - timedelta(days=7)).isoformat(),))
    db_conn.commit()


def _imported(conn, status="OK", error=None):
    conn.execute("INSERT OR REPLACE INTO atria_import_log (sale_date, row_count, status, error_message)"
                 " VALUES (?, 5, ?, ?)", (DAY.isoformat(), status, error))
    conn.commit()


# ── Figures ──────────────────────────────────────────────────────────────────

class TestFigures:
    def test_sales_and_gst(self, shop):
        data = ctrl.build(DAY)
        assert data["inc"] == pytest.approx(120.0)
        assert data["gst"] == pytest.approx(2.0)                # only the cider has GST
        assert data["ex"] == pytest.approx(118.0)

    def test_margin_covers_only_sales_with_a_cost(self, shop):
        data = ctrl.build(DAY)
        costed_ex = 20 + 60 + 16
        cost = 2 * 6 + 3 * 10 + 4 * (4 * 0.5 + 0.25)            # units, kilograms, halves + packaging
        assert data["margin"] == pytest.approx((costed_ex - cost) / costed_ex * 100)
        assert data["costed_pct"] == pytest.approx(costed_ex / 118 * 100)

    def test_uncosted_best_sellers_are_listed(self, shop):
        assert [r["name"] for r in ctrl.build(DAY)["no_cost"]] == ["Loose apples", "Mystery key"]

    def test_departments_include_unmatched_sales(self, shop):
        depts = {r["name"]: r["inc"] for r in ctrl.build(DAY)["departments"]}
        assert depts["Unmatched"] == pytest.approx(10.0) and sum(depts.values()) == pytest.approx(120.0)

    def test_top_products_are_ranked_by_sales(self, shop):
        assert [r["name"] for r in ctrl.build(DAY)["top_products"]][:3] == ["Cheese", "Cider", "Pineapple half"]

    def test_customers_and_comparisons(self, shop):
        data = ctrl.build(DAY)
        assert (data["customers"], data["last_week_customers"]) == (25, 20)
        assert data["avg_spend"] == pytest.approx(120 / 25)
        assert data["last_week_inc"] == pytest.approx(100.0)
        assert data["month_to_date"] == pytest.approx(120 + 100 + 30)

    def test_a_day_with_nothing_on_file(self, test_db):
        data = ctrl.build(DAY)
        assert data["inc"] == 0 and data["margin"] is None and data["customers"] is None
        assert data["avg_spend"] is None and data["last_week_inc"] is None and data["month_to_date"] == 0

    def test_a_main_product_with_no_cost_leaves_its_parts_uncosted(self, shop, db_conn):
        db_conn.execute("UPDATE products SET cost_price=0 WHERE barcode='C'")
        db_conn.commit()
        assert "Pineapple half" in [r["name"] for r in ctrl.build(DAY)["no_cost"]]

    @pytest.mark.parametrize("now, before, expected", [(120, 100, 20.0), (80, 100, -20.0), (80, None, None), (80, 0, None)])
    def test_change_pct(self, now, before, expected):
        assert ctrl.change_pct(now, before) == expected


# ── PDF and email content ────────────────────────────────────────────────────

def _pages(path):
    with open(path, "rb") as f:
        return len(re.findall(rb"/Type\s*/Page(?!s)", f.read()))


class TestPdf:
    def test_one_landscape_page(self, shop, tmp_path):
        path = ctrl.generate_pdf(DAY, str(tmp_path / "r.pdf"))
        assert _pages(path) == 1
        with open(path, "rb") as f:
            box = re.search(rb"/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)", f.read())
        assert float(box.group(1)) > float(box.group(2))

    def test_still_one_page_on_a_very_busy_day(self, db_conn, tmp_path):
        for i in range(60):
            db_conn.execute("INSERT INTO departments (code, name) VALUES (?, ?)", (f"X{i}", f"Department {i}"))
            dept = db_conn.execute("SELECT id FROM departments WHERE code=?", (f"X{i}",)).fetchone()[0]
            _product(db_conn, dept, f"BC{i}", 5000 + i, f"A product with a very long description number {i}" * 2,
                     cost=(1.0 if i % 2 else 0), tax=10)
            _sale(db_conn, 5000 + i, 10.0 + i, qty=i + 0.5)
        db_conn.commit()
        assert _pages(ctrl.generate_pdf(DAY, str(tmp_path / "busy.pdf"))) == 1

    def test_an_empty_day_still_renders(self, test_db, tmp_path):
        assert _pages(ctrl.generate_pdf(DAY, str(tmp_path / "empty.pdf"))) == 1

    def test_default_location(self, shop):
        path = ctrl.generate_pdf(DAY)
        assert path.endswith("Daily_Sales_2026-10-24.pdf")

    def test_special_characters_in_names(self, shop, db_conn, tmp_path):
        db_conn.execute("UPDATE products SET description='Fish & chips <large>' WHERE barcode='A'")
        db_conn.execute("UPDATE departments SET name='Fruit & Veg'")
        db_conn.commit()
        assert _pages(ctrl.generate_pdf(DAY, str(tmp_path / "amp.pdf"))) == 1


class TestEmailBody:
    def test_headline_figures(self, shop):
        body = ctrl.email_body(ctrl.build(DAY))
        for text in ("$120.00", "$2.00", "$118.00", "25", "$4.80", "+20.0%", "of sales that have a cost"):
            assert text in body

    def test_missing_figures(self, test_db):
        body = ctrl.email_body(ctrl.build(DAY))
        assert "n/a" in body and "not available" in body and "Average spend" not in body

    def test_send_report_attaches_the_pdf(self, shop, monkeypatch):
        sent = {}
        def fake(to, subject, body, attachment_path=None, body_type="Text", **kw):
            sent.update(to=to, subject=subject, body_type=body_type, pages=_pages(attachment_path))
        monkeypatch.setattr(graph, "send_email", fake)
        settings_ctrl.set_setting("store_name", "Little Red Apple")
        ctrl.send_report(DAY, "boss@shop.example")
        assert sent == {"to": "boss@shop.example", "subject": "Little Red Apple — daily sales, Sat 24 Oct: $120.00",
                        "body_type": "HTML", "pages": 1}


# ── Sending once ─────────────────────────────────────────────────────────────

@pytest.fixture()
def outbox(monkeypatch, test_db):
    sent = []
    monkeypatch.setattr(graph, "send_email", lambda to, subject, body, **kw: sent.append((to, subject, body)))
    settings_ctrl.set_setting(ctrl.ENABLED_KEY, "1")
    settings_ctrl.set_setting(ctrl.EMAIL_KEY, "boss@shop.example")
    return sent


class TestSendIfDue:
    def test_sends_yesterdays_report(self, shop, db_conn, outbox):
        _imported(db_conn)
        assert ctrl.send_if_due(TODAY) == "sent"
        assert len(outbox) == 1 and "daily sales, Sat 24 Oct" in outbox[0][1]

    def test_only_once(self, shop, db_conn, outbox):
        _imported(db_conn)
        ctrl.send_if_due(TODAY)
        assert ctrl.send_if_due(TODAY) == "already_sent"
        assert ctrl.send_if_due(TODAY, report_problems=True) == "already_sent"
        assert len(outbox) == 1

    def test_a_failed_send_is_retried_next_time(self, shop, db_conn, outbox, monkeypatch):
        _imported(db_conn)
        def offline(*a, **k):
            raise RuntimeError("no internet")
        with monkeypatch.context() as m:
            m.setattr(graph, "send_email", offline)
            assert ctrl.send_if_due(TODAY) == "send_failed"
        assert ctrl.send_if_due(TODAY) == "sent"

    def test_switched_off(self, shop, db_conn, outbox):
        _imported(db_conn)
        settings_ctrl.set_setting(ctrl.ENABLED_KEY, "0")
        assert ctrl.send_if_due(TODAY) == "off" and outbox == []

    def test_no_address(self, shop, db_conn, outbox):
        settings_ctrl.set_setting(ctrl.EMAIL_KEY, "")
        assert ctrl.send_if_due(TODAY) == "no_address"

    def test_closed_day_sends_nothing(self, db_conn, outbox):
        _imported(db_conn)
        assert ctrl.send_if_due(TODAY, report_problems=True) == "no_sales" and outbox == []

    def test_the_app_waits_quietly_for_the_import(self, shop, outbox):
        assert ctrl.send_if_due(TODAY) == "waiting" and outbox == []

    def test_the_scheduled_run_reports_a_missing_import_once(self, shop, outbox):
        assert ctrl.send_if_due(TODAY, report_problems=True) == "problem_reported"
        assert ctrl.send_if_due(TODAY, report_problems=True) == "problem_reported"
        assert len(outbox) == 1
        assert outbox[0][1] == "No sales imported for Sat 24 Oct" and "has not run" in outbox[0][2]

    def test_the_reason_for_a_failed_import_is_given(self, shop, db_conn, outbox):
        _imported(db_conn, status="ERROR", error="ATRIA <login> rejected")
        ctrl.send_if_due(TODAY, report_problems=True)
        assert "ATRIA &lt;login&gt; rejected" in outbox[0][2]

    def test_the_report_still_goes_out_if_the_import_succeeds_later(self, shop, db_conn, outbox):
        ctrl.send_if_due(TODAY, report_problems=True)
        _imported(db_conn)
        assert ctrl.send_if_due(TODAY) == "sent" and len(outbox) == 2

    def test_a_notice_that_could_not_be_sent_is_retried(self, shop, outbox, monkeypatch):
        def offline(*a, **k):
            raise RuntimeError("no internet")
        with monkeypatch.context() as m:
            m.setattr(graph, "send_email", offline)
            assert ctrl.send_if_due(TODAY, report_problems=True) == "send_failed"
        assert ctrl.send_if_due(TODAY, report_problems=True) == "problem_reported" and len(outbox) == 1


class TestClaim:
    def test_only_the_first_claim_for_a_day_wins(self, test_db):
        assert model.claim("k", "2026-10-24") is True
        assert model.claim("k", "2026-10-24") is False
        assert model.claim("k", "2026-10-25") is True

    def test_release_only_undoes_its_own_day(self, test_db):
        model.claim("k", "2026-10-25")
        model.release("k", "2026-10-24")
        assert model.claim("k", "2026-10-25") is False


class TestScheduledRun:
    @pytest.fixture()
    def calls(self, monkeypatch, outbox):
        import scripts.fetch_atria_hourly as hourly
        import scripts.fetch_atria_sales as atria
        seen = []
        monkeypatch.setattr(atria, "_active_store_is_atria_store", lambda: True)
        monkeypatch.setattr(atria, "sync_missing_days", lambda days: seen.append("sync"))
        monkeypatch.setattr(atria, "main", lambda: seen.append("retry"))
        monkeypatch.setattr(hourly, "sync_missing_hourly_days", lambda days: seen.append("hourly"))
        monkeypatch.setattr(ctrl, "send_if_due", lambda **kw: seen.append(f"send {kw}") or "sent")
        return seen

    def test_catches_up_then_sends(self, calls):
        assert ctrl.run_scheduled() == "sent"
        assert calls == ["sync", "hourly", "send {'report_problems': True}"]

    def test_a_failed_6am_import_gets_one_more_try(self, calls, db_conn):
        db_conn.execute("INSERT INTO atria_import_log (sale_date, status) VALUES (?, 'ERROR')",
                        ((date.today() - timedelta(days=1)).isoformat(),))
        db_conn.commit()
        ctrl.run_scheduled()
        assert calls[0] == "retry"

    def test_email_switched_off_still_imports(self, calls, monkeypatch, outbox):
        monkeypatch.setattr(ctrl, "send_if_due", lambda **kw: "off")
        settings_ctrl.set_setting(ctrl.ENABLED_KEY, "0")
        assert ctrl.run_scheduled() == "off"
        assert calls == ["sync", "hourly"] and outbox == []

    def test_another_stores_database_is_left_alone(self, calls, monkeypatch):
        import scripts.fetch_atria_sales as atria
        monkeypatch.setattr(atria, "_active_store_is_atria_store", lambda: False)
        assert ctrl.run_scheduled() == "off" and calls == []

    def test_a_catch_up_problem_does_not_stop_the_email(self, calls, monkeypatch):
        import scripts.fetch_atria_sales as atria
        def boom(days):
            raise RuntimeError("ATRIA unreachable")
        monkeypatch.setattr(atria, "sync_missing_days", boom)
        assert ctrl.run_scheduled() == "sent"


# ── Settings screen ──────────────────────────────────────────────────────────

class TestSettingsScreen:
    @pytest.fixture()
    def screen(self, qtbot, test_db, monkeypatch):
        import views.settings.settings_daily_report as mod
        box = MagicMock(spec=QMessageBox)
        monkeypatch.setattr(mod, "QMessageBox", box)
        errors = []
        monkeypatch.setattr(mod, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
        widget = mod.DailyReportScreen()
        qtbot.addWidget(widget)
        widget.show()
        QApplication.processEvents()
        widget.mod, widget.box, widget.errors = mod, box, errors
        return widget

    def test_off_and_empty_to_begin_with(self, screen):
        assert not screen.enabled.isChecked() and screen.email.text() == "" and screen.last_sent.text() == "Never"

    def test_save(self, screen):
        screen.enabled.setChecked(True)
        screen.email.setText(" boss@shop.example ")
        screen._save()
        assert ctrl.is_enabled() and settings_ctrl.get_setting(ctrl.EMAIL_KEY) == "boss@shop.example"
        assert not screen.isVisible()

    @pytest.mark.parametrize("text", ["", "not-an-address"])
    def test_cannot_switch_on_without_a_usable_address(self, screen, text):
        screen.enabled.setChecked(True)
        screen.email.setText(text)
        screen._save()
        screen.box.warning.assert_called_once()
        assert not ctrl.is_enabled() and screen.isVisible()

    def test_preview_opens_the_latest_day(self, screen, shop, monkeypatch):
        opened = []
        monkeypatch.setattr(screen.mod.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
        screen._preview()
        assert opened and opened[0].endswith("Daily_Sales_2026-10-24.pdf")

    def test_preview_with_no_sales(self, screen):
        screen._preview()
        screen.box.information.assert_called_once()

    def test_preview_failure(self, screen, monkeypatch):
        monkeypatch.setattr(ctrl, "latest_sale_date", lambda: DAY)
        def boom(day):
            raise RuntimeError("disk full")
        monkeypatch.setattr(ctrl, "generate_pdf", boom)
        screen._preview()
        assert screen.errors == ["Could not create the report."]

    def test_send_test(self, screen, monkeypatch):
        sent = []
        monkeypatch.setattr(ctrl, "latest_sale_date", lambda: DAY)
        monkeypatch.setattr(ctrl, "send_report", lambda day, to: sent.append((day, to)))
        screen.email.setText("boss@shop.example")
        screen._send_test()
        assert sent == [(DAY, "boss@shop.example")]
        assert settings_ctrl.get_setting(ctrl.SENT_KEY, "") == ""        # a test does not count as sent

    def test_send_test_failure(self, screen, monkeypatch):
        monkeypatch.setattr(ctrl, "latest_sale_date", lambda: DAY)
        def boom(day, to):
            raise RuntimeError("credentials")
        monkeypatch.setattr(ctrl, "send_report", boom)
        screen.email.setText("boss@shop.example")
        screen._send_test()
        assert screen.errors == ["Could not send the test report."]

    @pytest.mark.parametrize("text", ["", "nope"])
    def test_send_test_needs_an_address(self, screen, text):
        screen.email.setText(text)
        screen._send_test()
        screen.box.warning.assert_called_once()

    def test_send_test_with_no_sales(self, screen):
        screen.email.setText("boss@shop.example")
        screen._send_test()
        screen.box.information.assert_called_once()

    def test_schedule_is_only_offered_on_the_installed_windows_app(self, screen, monkeypatch):
        assert not screen.schedule_btn.isEnabled()
        monkeypatch.setattr(screen.mod.sys, "platform", "win32")
        monkeypatch.setattr(screen.mod.sys, "frozen", True, raising=False)
        assert screen.mod._can_schedule()

    def test_schedule_creates_the_windows_task(self, screen, monkeypatch):
        ran = []
        monkeypatch.setattr(screen.mod.subprocess, "run",
                            lambda cmd, **kw: ran.append(cmd) or SimpleNamespace(returncode=0, stdout="", stderr=""))
        screen._schedule()
        cmd = ran[0]
        assert cmd[:2] == ["schtasks", "/Create"] and cmd[cmd.index("/ST") + 1] == "06:30"
        assert cmd[cmd.index("/TR") + 1] == f'"{sys.executable}" --daily-report'
        assert screen.box.information.call_args.args[1] == "Scheduled"

    def test_schedule_refused_by_windows(self, screen, monkeypatch):
        monkeypatch.setattr(screen.mod.subprocess, "run",
                            lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="", stderr="Access is denied."))
        screen._schedule()
        assert "Access is denied." in screen.box.warning.call_args.args[2]

    def test_schedule_cannot_run(self, screen, monkeypatch):
        def boom(cmd, **kw):
            raise FileNotFoundError("schtasks")
        monkeypatch.setattr(screen.mod.subprocess, "run", boom)
        screen._schedule()
        assert screen.errors == ["Could not create the scheduled task."]
