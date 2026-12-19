"""System health checks, the home-screen panel and the daily-email section."""
import sqlite3
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

import controllers.backup_controller as bc
import controllers.health_controller as hc
import models.settings as settings_model
from controllers import daily_report_controller as dr

NOW = datetime(2026, 12, 19, 14, 0)          # a Friday afternoon


@pytest.fixture
def quiet(monkeypatch):
    """Everything healthy and nothing configured, so a test sets only what it studies."""
    monkeypatch.setattr(bc, "get_last_backup_time", lambda: NOW - timedelta(hours=2))
    monkeypatch.setattr(hc.shutil, "disk_usage", lambda p: MagicMock(free=200e9))
    monkeypatch.setattr(hc.socket, "create_connection", MagicMock())


def _one(checks, key):
    return next((c for c in checks if c.key == key), None)


def _run(**kw):
    return hc.run_checks(NOW, **kw)


# ── backups ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("age, status", [
    (timedelta(hours=2), hc.OK), (timedelta(hours=30), hc.WARN), (timedelta(days=4), hc.BAD)])
def test_backup_on_this_pc_by_age(test_db, quiet, monkeypatch, age, status):
    monkeypatch.setattr(bc, "get_last_backup_time", lambda: NOW - age)
    assert _one(_run(), "backup").status == status


def test_no_backup_at_all_is_bad(test_db, quiet, monkeypatch):
    monkeypatch.setattr(bc, "get_last_backup_time", lambda: None)
    c = _one(_run(), "backup")
    assert c.status == hc.BAD and "No backup" in c.detail


def test_unset_usb_is_not_a_problem_but_unset_offsite_is(test_db, quiet):
    checks = _run()
    assert _one(checks, "backup_local").status == hc.OFF
    off = _one(checks, "backup_offsite")
    assert off.status == hc.WARN and "fire or theft" in off.detail


@pytest.fixture
def usb(test_db, quiet):
    settings_model.set_setting("backup_local_path", "/media/usb")


def _stamp(days=0.0, hours=0.0):
    return (NOW - timedelta(days=days, hours=hours)).isoformat(timespec="seconds")


@pytest.mark.parametrize("age, status", [
    (dict(hours=5), hc.OK), (dict(days=4), hc.WARN), (dict(days=9), hc.BAD)])
def test_usb_copy_by_age(usb, age, status):
    settings_model.set_setting("backup_local_last_ok", _stamp(**age))
    assert _one(_run(), "backup_local").status == status


def test_usb_set_up_but_never_copied(usb):
    c = _one(_run(), "backup_local")
    assert c.status == hc.WARN and "no successful copy" in c.detail


def test_a_failed_copy_is_reported_with_the_reason(usb):
    settings_model.set_setting("backup_local_last_ok", _stamp(hours=30))
    settings_model.set_setting("backup_local_last_error",
                               f"{_stamp(hours=1)}|Backup folder not found:\nE:\\\n\nPlugged in?")
    c = _one(_run(), "backup_local")
    assert c.status == hc.WARN and "failed 1 hours ago" in c.detail and "not found: E:\\ Plugged in?" in c.detail


def test_a_failure_with_nothing_good_for_a_week_is_bad(usb):
    settings_model.set_setting("backup_local_last_ok", _stamp(days=10))
    settings_model.set_setting("backup_local_last_error", f"{_stamp(hours=1)}|disk full")
    assert _one(_run(), "backup_local").status == hc.BAD


def test_a_later_success_clears_an_old_failure(usb):
    settings_model.set_setting("backup_local_last_error", f"{_stamp(days=2)}|disk full")
    settings_model.set_setting("backup_local_last_ok", _stamp(hours=1))
    assert _one(_run(), "backup_local").status == hc.OK


def test_offsite_thresholds_are_tighter_than_usb(test_db, quiet):
    settings_model.set_setting("backup_offsite_path", "/onedrive")
    settings_model.set_setting("backup_offsite_last_ok", _stamp(days=3))
    assert _one(_run(), "backup_offsite").status == hc.WARN


def test_record_backup_stores_success_and_failure(test_db):
    hc.record_backup("offsite", False, "no OneDrive", NOW)
    assert settings_model.get_setting("backup_offsite_last_error").endswith("|no OneDrive")
    hc.record_backup("offsite", True, now=NOW)
    assert settings_model.get_setting("backup_offsite_last_ok") == NOW.isoformat(timespec="seconds")
    assert settings_model.get_setting("backup_offsite_last_error") == ""


def test_real_folder_backups_leave_a_record(test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(bc, "get_backup_offsite_path", lambda: str(tmp_path))
    monkeypatch.setattr(bc, "_copy_to_folder", lambda folder, hint: (True, "saved"))
    assert bc.backup_to_offsite_path() == (True, "saved")
    assert settings_model.get_setting("backup_offsite_last_ok")
    monkeypatch.setattr(bc, "_copy_to_folder", lambda folder, hint: (False, "unplugged"))
    bc.backup_to_offsite_path()
    assert settings_model.get_setting("backup_offsite_last_error").endswith("|unplugged")


def test_an_unset_folder_is_not_recorded_as_a_failure(test_db, monkeypatch):
    monkeypatch.setattr(bc, "get_backup_local_path", lambda: "")
    assert bc.backup_to_local_path() == (False, "No backup folder configured.")
    assert settings_model.get_setting("backup_local_last_error") == ""


def test_a_recording_problem_never_breaks_the_backup(test_db, tmp_path, monkeypatch):
    monkeypatch.setattr(bc, "get_backup_local_path", lambda: str(tmp_path))
    monkeypatch.setattr(bc, "_copy_to_folder", lambda folder, hint: (True, "saved"))
    monkeypatch.setattr(hc, "record_backup", MagicMock(side_effect=sqlite3.OperationalError("locked")))
    assert bc.backup_to_local_path() == (True, "saved")


# ── sales import and tills ────────────────────────────────────────────────────

def _log(db_conn, day, status="OK", error=None):
    db_conn.execute("INSERT INTO atria_import_log (sale_date, status, error_message) VALUES (?,?,?)",
                    (day, status, error))
    db_conn.commit()


def test_a_store_that_does_not_use_atria_has_no_import_check(test_db, quiet):
    assert _one(_run(), "sales_import") is None


@pytest.mark.parametrize("last_day, status", [
    ("2026-12-18", hc.OK), ("2026-12-17", hc.WARN), ("2026-12-16", hc.BAD), ("2026-12-10", hc.BAD)])
def test_import_lag(test_db, db_conn, quiet, last_day, status):
    _log(db_conn, last_day)
    assert _one(_run(), "sales_import").status == status


def test_early_morning_does_not_expect_yesterday_yet(test_db, db_conn, quiet):
    _log(db_conn, "2026-12-17")
    early = hc.run_checks(datetime(2026, 12, 19, 6, 45))
    assert _one(early, "sales_import").status == hc.OK


def test_a_recent_failed_import_is_bad_with_the_reason(test_db, db_conn, quiet):
    _log(db_conn, "2026-12-18", "ERROR", "login rejected\nby ATRIA")
    c = _one(_run(), "sales_import")
    assert c.status == hc.BAD and "login rejected by ATRIA" in c.detail


def test_import_detail_is_in_plain_words(test_db, db_conn, quiet):
    _log(db_conn, "2026-12-16")
    assert "up to Wed 16 Dec, 2 days behind" in _one(_run(), "sales_import").detail


def test_no_till_has_reported_means_no_till_check(test_db, quiet):
    assert _one(_run(), "tills") is None


@pytest.mark.parametrize("age, status", [(timedelta(hours=3), hc.OK), (timedelta(days=5), hc.WARN),
                                         (timedelta(days=200), hc.WARN)])
def test_till_activity(test_db, db_conn, quiet, age, status):
    db_conn.execute("INSERT INTO pos_sales (reference, sale_date, received_at) VALUES ('R1','2026-12-01',?)",
                    ((NOW - age).strftime("%Y-%m-%d %H:%M:%S"),))
    db_conn.commit()
    assert _one(_run(), "tills").status == status


# ── connection, report, disk ──────────────────────────────────────────────────

def test_api_running_and_not(test_db, quiet, monkeypatch):
    assert _one(_run(), "api").status == hc.OK
    monkeypatch.setattr(hc.socket, "create_connection", MagicMock(side_effect=ConnectionRefusedError))
    c = _one(_run(), "api")
    assert c.status == hc.BAD and "Restart BackOfficePro" in c.detail


def test_the_headless_run_skips_the_live_checks(test_db, quiet):
    assert _one(_run(include_live=False), "api") is None


def test_daily_email_checks(test_db, quiet):
    assert _one(_run(), "daily_report") is None                           # switched off
    settings_model.set_setting(dr.ENABLED_KEY, "1")
    assert "nothing sent yet" in _one(_run(), "daily_report").detail
    settings_model.set_setting(dr.SENT_KEY, "2026-12-18")
    assert _one(_run(), "daily_report").status == hc.OK
    settings_model.set_setting(dr.SENT_KEY, "2026-12-10")
    assert _one(_run(), "daily_report").status == hc.WARN


@pytest.mark.parametrize("free_gb, status", [(100, hc.OK), (3, hc.WARN), (0.4, hc.BAD)])
def test_disk_space(test_db, quiet, monkeypatch, free_gb, status):
    monkeypatch.setattr(hc.shutil, "disk_usage", lambda p: MagicMock(free=free_gb * 1e9))
    assert _one(_run(), "disk").status == status


# ── putting it together ───────────────────────────────────────────────────────

def test_a_check_that_breaks_is_reported_not_hidden(test_db, quiet, monkeypatch):
    monkeypatch.setattr(hc, "_check_disk", MagicMock(side_effect=OSError("drive gone")))
    c = [c for c in _run() if "Could not check" in c.detail]
    assert len(c) == 1 and c[0].status == hc.WARN and "drive gone" in c[0].detail


def test_problems_are_listed_worst_first_and_summarised(test_db, quiet, monkeypatch):
    monkeypatch.setattr(bc, "get_last_backup_time", lambda: None)
    checks = _run()
    assert [c.status for c in hc.problems(checks)] == [hc.BAD, hc.WARN]   # backup, then offsite
    assert hc.overall(checks) == hc.BAD


def test_all_well(test_db, quiet):
    settings_model.set_setting("backup_offsite_path", "/onedrive")
    settings_model.set_setting("backup_offsite_last_ok", _stamp(hours=3))
    checks = _run()
    assert hc.problems(checks) == [] and hc.overall(checks) == hc.OK


@pytest.mark.parametrize("then, text", [
    (NOW - timedelta(seconds=30), "just now"), (NOW - timedelta(minutes=20), "20 minutes ago"),
    (NOW - timedelta(hours=5), "5 hours ago"), (NOW - timedelta(days=1), "1 day ago"),
    (NOW - timedelta(days=3), "3 days ago")])
def test_ages_read_naturally(then, text):
    assert hc._ago(then, NOW) == text


# ── the daily email ───────────────────────────────────────────────────────────

def test_email_says_all_is_well_when_it_is():
    assert "everything is working" in dr._health_section([hc.Check("a", "A", hc.OK, "fine")])


def test_email_lists_problems_and_escapes_them():
    out = dr._health_section([hc.Check("a", "Offsite <b>", hc.WARN, "Not set up & old")])
    assert "1 thing needs attention" in out and "Offsite &lt;b&gt;" in out and "Not set up &amp; old" in out


def test_email_pluralises_problems():
    out = dr._health_section([hc.Check("a", "A", hc.WARN, "x"), hc.Check("b", "B", hc.BAD, "y")])
    assert "2 things need attention" in out


def test_no_section_when_the_checks_could_not_run():
    assert dr._health_section(None) == ""


def test_the_section_leads_the_email_body():
    data = dict(date=NOW.date(), inc=1.0, gst=0.1, ex=0.9, margin=None, costed_pct=0, customers=None,
                avg_spend=None, last_week_inc=None, month_to_date=1.0)
    body = dr.email_body(data, [hc.Check("a", "A", hc.BAD, "broken")])
    assert body.index("needs attention") < body.index("Daily sales for")


def _sent_report(monkeypatch, checks_fn):
    import utils.email_graph as eg
    import utils.daily_report_pdf as pdf
    sent = []
    monkeypatch.setattr(dr, "build", lambda d: dict(date=d, inc=1.0, gst=0.1, ex=0.9, margin=None,
                        costed_pct=0, customers=None, avg_spend=None, last_week_inc=None, month_to_date=1.0))
    monkeypatch.setattr(pdf, "render", lambda data, s, path: path)
    monkeypatch.setattr(eg, "send_email", lambda *a, **k: sent.append(a[2]))
    monkeypatch.setattr(hc, "run_checks", checks_fn)
    dr.send_report(NOW.date(), "me@example.com")
    return sent


def test_the_sent_report_carries_the_system_checks(test_db, monkeypatch):
    seen = {}
    body = _sent_report(monkeypatch, lambda include_live: seen.update(live=include_live) or
                        [hc.Check("a", "Offsite backup", hc.WARN, "Not set up")])[0]
    assert "Offsite backup" in body and seen == {"live": False}


def test_a_failing_health_check_does_not_stop_the_report(test_db, monkeypatch):
    def boom(include_live):
        raise RuntimeError("x")
    body = _sent_report(monkeypatch, boom)[0]
    assert "Daily sales for" in body and "System checks" not in body


# ── the panel ─────────────────────────────────────────────────────────────────

from views.widgets.health_panel import HealthPanel          # noqa: E402

GOOD = [hc.Check("backup", "Backup on this PC", hc.OK, "2 hours ago")]
MIXED = [hc.Check("backup", "Backup on this PC", hc.OK, "fine"),
         hc.Check("backup_offsite", "Offsite backup", hc.WARN, "Not set up"),
         hc.Check("api", "Till connection", hc.BAD, "Not running")]


@pytest.fixture
def panel(qtbot):
    p = HealthPanel()
    qtbot.addWidget(p)
    p.show()
    return p


def _row_texts(p):
    return [p.rows.itemAt(i).widget().text() for i in range(p.rows.count())]


def test_all_well_is_one_green_line(panel):
    panel.show_checks(GOOD)
    assert "Everything is working" in panel.summary.text() and _row_texts(panel) == []


def test_problems_are_spelled_out_worst_first(panel):
    panel.show_checks(MIXED)
    assert "2 things need attention" in panel.summary.text()
    rows = _row_texts(panel)
    assert len(rows) == 2 and "Till connection" in rows[0] and "Offsite backup" in rows[1]


def test_show_all_and_back(panel):
    panel.show_checks(MIXED)
    panel.toggle.click()
    assert len(_row_texts(panel)) == 3 and panel.toggle.text() == "Show problems only"
    panel.toggle.click()
    assert len(_row_texts(panel)) == 2


def test_one_problem_reads_properly(panel):
    panel.show_checks(MIXED[:2])
    assert "1 thing needs attention" in panel.summary.text()


def test_refresh_runs_the_checks_off_screen_and_shows_them(qtbot, panel, monkeypatch):
    monkeypatch.setattr(hc, "run_checks", lambda: MIXED)
    panel.refresh()
    qtbot.waitUntil(lambda: "attention" in panel.summary.text())
    assert not panel._running


def test_a_second_refresh_waits_for_the_first(panel, monkeypatch):
    started = []
    monkeypatch.setattr(hc, "run_checks", lambda: started.append(1) or GOOD)
    panel._running = True
    panel.refresh()
    assert started == []


def test_a_crashing_check_run_is_shown(qtbot, panel, monkeypatch):
    def boom():
        raise RuntimeError("x")
    monkeypatch.setattr(hc, "run_checks", boom)
    panel.refresh()
    qtbot.waitUntil(lambda: "attention" in panel.summary.text())
    assert "Could not run" in _row_texts(panel)[0]


def test_the_home_screen_has_the_panel_and_keeps_it_fresh(qtbot, test_db, monkeypatch):
    from views.home_screen import HomeScreen
    monkeypatch.setattr(hc, "run_checks", lambda: GOOD)
    home = HomeScreen()
    qtbot.addWidget(home)
    home.show()
    qtbot.waitUntil(lambda: "Everything is working" in home._health.summary.text())
