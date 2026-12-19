"""The Updates screen and the sidebar update banner."""
from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QMessageBox

import views.settings.settings_updates as su
import views.update_banner as ub
from utils import updater

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
NEW = updater.Release("2.51.0", "Installer and updater", "2026-12-19", "u", "n", "s", 1)


@pytest.fixture
def world(monkeypatch):
    """Everything the screen touches outside itself, recorded."""
    w = MagicMock()
    w.calls = []
    w.release, w.check_error, w.plan = None, None, None
    w.can_update = True

    def check(version):
        if w.check_error:
            raise w.check_error
        return w.release
    monkeypatch.setattr(updater, "check_for_update", check)
    monkeypatch.setattr(updater, "can_self_update", lambda: w.can_update)
    monkeypatch.setattr(updater, "rollback_plan", lambda: w.plan)
    for name, result in [("prepare_update", {}), ("download_installer", "/tmp/Setup.exe"),
                         ("find_release", NEW), ("restore_databases", None),
                         ("clear_state", None), ("launch_installer", "/tmp/run.cmd")]:
        monkeypatch.setattr(updater, name, lambda *a, _n=name, _r=result, **k: (w.calls.append(_n), _r)[1])
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.question.return_value = box.warning.return_value = YES
    monkeypatch.setattr(su, "QMessageBox", box)
    w.box = box
    w.errors = []
    monkeypatch.setattr(su, "show_error", lambda parent, text, exc=None, **k: w.errors.append((text, str(exc))))
    app = MagicMock()
    monkeypatch.setattr(su.QApplication, "instance", staticmethod(lambda: app))
    w.app = app
    return w


def _screen(qtbot, world):
    screen = su.UpdatesScreen()
    qtbot.addWidget(screen)
    screen.show()
    qtbot.waitUntil(lambda: not screen._busy)
    return screen


def _wait_idle(qtbot, screen):
    qtbot.waitUntil(lambda: not screen._busy, timeout=5000)


class TestChecking:
    def test_up_to_date(self, qtbot, world):
        s = _screen(qtbot, world)
        assert "latest version" in s.status.text() and not s.btn_update.isEnabled()

    def test_update_found(self, qtbot, world):
        world.release = NEW
        s = _screen(qtbot, world)
        assert "2.51.0 is available" in s.status.text()
        assert "Installer and updater" in s.notes.toPlainText() and s.btn_update.isEnabled()

    def test_no_internet_is_explained(self, qtbot, world):
        world.check_error = updater.UpdateError("Could not reach GitHub")
        s = _screen(qtbot, world)
        assert "Could not reach GitHub" in s.status.text() and not s.btn_update.isEnabled()

    def test_check_again(self, qtbot, world):
        s = _screen(qtbot, world)
        world.release = NEW
        s.btn_check.click()
        _wait_idle(qtbot, s)
        qtbot.waitUntil(lambda: s.btn_update.isEnabled())

    def test_source_copy_can_check_but_not_install(self, qtbot, world):
        world.release, world.can_update = NEW, False
        s = _screen(qtbot, world)
        assert not s.btn_update.isEnabled() and "installed Windows app" in s.note.text()


class TestUpdating:
    def _go(self, qtbot, world):
        world.release = NEW
        s = _screen(qtbot, world)
        s.btn_update.click()
        return s

    def test_backs_up_downloads_installs_then_quits_in_that_order(self, qtbot, world):
        self._go(qtbot, world)
        qtbot.waitUntil(lambda: world.app.quit.called)
        assert world.calls == ["prepare_update", "download_installer", "launch_installer"]

    def test_saying_no_does_nothing(self, qtbot, world):
        world.box.question.return_value = NO
        s = self._go(qtbot, world)
        assert world.calls == [] and s.btn_update.isEnabled()

    def test_a_failed_backup_stops_everything(self, qtbot, world, monkeypatch):
        def boom(*a):
            raise updater.UpdateError("disk full")
        monkeypatch.setattr(updater, "prepare_update", boom)
        s = self._go(qtbot, world)
        qtbot.waitUntil(lambda: bool(world.errors))
        assert "launch_installer" not in world.calls and not world.app.quit.called
        assert "Nothing has been changed" in s.status.text() and s.btn_check.isEnabled()

    def test_a_failed_download_stops_before_installing(self, qtbot, world, monkeypatch):
        def boom(*a):
            raise updater.UpdateError("damaged")
        monkeypatch.setattr(updater, "download_installer", boom)
        self._go(qtbot, world)
        qtbot.waitUntil(lambda: bool(world.errors))
        assert "launch_installer" not in world.calls and not world.app.quit.called
        assert world.errors[0][1] == "damaged"


class TestGoingBack:
    def _plan(self, restores=(), problem=""):
        return updater.RollbackPlan("2.50.0", "2026-12-19T09:00:00", list(restores), problem)

    def test_hidden_with_nothing_to_go_back_to(self, qtbot, world):
        assert _screen(qtbot, world).btn_back.isHidden()

    def test_hidden_in_a_source_copy(self, qtbot, world):
        world.plan, world.can_update = self._plan(), False
        assert _screen(qtbot, world).btn_back.isHidden()

    def test_says_nothing_is_lost_when_data_was_not_changed(self, qtbot, world):
        world.plan = self._plan()
        s = _screen(qtbot, world)
        assert s.btn_back.text() == "Go back to 2.50.0" and "nothing is lost" in s.back_box.text()

    def test_warns_when_data_would_be_put_back(self, qtbot, world):
        world.plan = self._plan([{"name": "Apple", "db": "b.db", "backup": "x"}])
        s = _screen(qtbot, world)
        text = s.back_box.text()
        assert "Apple" in text and "would be lost" in text

    def test_downloads_first_then_restores_then_installs(self, qtbot, world):
        world.plan = self._plan([{"name": "Apple", "db": "b.db", "backup": "x"}])
        s = _screen(qtbot, world)
        s.btn_back.click()
        qtbot.waitUntil(lambda: world.app.quit.called)
        assert world.calls == ["find_release", "download_installer", "restore_databases",
                               "clear_state", "launch_installer"]
        assert "will be lost" in world.box.warning.call_args.args[2]

    def test_declining_changes_nothing(self, qtbot, world):
        world.plan = self._plan()
        world.box.warning.return_value = NO
        s = _screen(qtbot, world)
        s.btn_back.click()
        assert world.calls == []

    def test_a_missing_backup_blocks_going_back(self, qtbot, world):
        world.plan = self._plan([{"name": "Apple", "db": "b.db", "backup": "x"}], problem="backup missing")
        s = _screen(qtbot, world)
        s.btn_back.click()
        assert world.box.critical.call_args.args[2] == "backup missing" and world.calls == []

    def test_a_failed_download_leaves_the_data_alone(self, qtbot, world, monkeypatch):
        world.plan = self._plan([{"name": "Apple", "db": "b.db", "backup": "x"}])

        def boom(*a):
            raise updater.UpdateError("no internet")
        monkeypatch.setattr(updater, "download_installer", boom)
        s = _screen(qtbot, world)
        s.btn_back.click()
        qtbot.waitUntil(lambda: bool(world.errors))
        assert "restore_databases" not in world.calls and not world.app.quit.called


class TestBanner:
    @pytest.fixture
    def banner(self, qtbot, monkeypatch):
        b = ub.UpdateBanner()
        qtbot.addWidget(b)
        return b

    def test_hidden_until_there_is_news(self, banner):
        assert banner.isHidden()

    def test_appears_with_the_version(self, qtbot, banner, monkeypatch):
        monkeypatch.setattr(updater, "check_for_update", lambda v: NEW)
        banner.check()
        qtbot.waitUntil(lambda: not banner.isHidden())
        assert "2.51.0" in banner.text()

    @pytest.mark.parametrize("result", [None, updater.UpdateError("offline")])
    def test_stays_hidden_when_current_or_offline(self, qtbot, banner, monkeypatch, result):
        def check(v):
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setattr(updater, "check_for_update", check)
        banner.check()
        qtbot.waitUntil(lambda: not banner._checking)
        assert banner.isHidden()

    def test_a_second_check_waits_for_the_first(self, banner, monkeypatch):
        banner._checking = True
        called = []
        monkeypatch.setattr(updater, "check_for_update", lambda v: called.append(1))
        banner.check()
        assert called == []

    def test_dev_copies_do_not_check(self, banner, monkeypatch):
        monkeypatch.setattr(updater, "can_self_update", lambda: False)
        singles = []
        monkeypatch.setattr(ub.QTimer, "singleShot", lambda *a: singles.append(a))
        banner.start()
        assert singles == [] and not banner._timer.isActive()

    def test_installed_app_checks_soon_then_regularly(self, banner, monkeypatch):
        monkeypatch.setattr(updater, "can_self_update", lambda: True)
        singles = []
        monkeypatch.setattr(ub.QTimer, "singleShot", lambda *a: singles.append(a[0]))
        banner.start()
        assert singles == [ub.FIRST_CHECK_MS] and banner._timer.isActive()


def test_dates_are_shown_in_plain_form_and_bad_ones_pass_through():
    assert su._when("2026-12-19T09:05:00") == "19/12/2026 at 09:05"
    assert su._when("garbage") == "garbage"
