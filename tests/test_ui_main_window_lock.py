"""MainWindow locking: the Lock button and the 30-minute inactivity lock."""
import pytest
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QPushButton, QWidget

from views.login_screen import LoginScreen
from views.main_window import MainWindow

pytestmark = pytest.mark.audio      # building the main window loads the music panel

ADMIN = {"id": 1, "username": "admin", "role": "ADMIN", "full_name": "Admin"}
OTHER = {"id": 2, "username": "sam", "role": "STAFF", "full_name": "Sam"}


@pytest.fixture()
def window(qtbot, test_db):
    win = MainWindow(current_user=ADMIN)
    qtbot.addWidget(win)
    win.show()
    QApplication.processEvents()
    yield win
    win._idle_lock.stop()
    login = getattr(win, "_login_win", None)
    if login is not None:
        login.close()


def _logins():
    return [w for w in QApplication.topLevelWidgets() if isinstance(w, LoginScreen) and w.isVisible()]


def _go_idle(win):
    """Let the 30 minutes pass without waiting for them."""
    win._idle_lock._mono_at -= 31 * 60
    win._idle_lock._wall_at -= 31 * 60
    win._idle_lock.check()


def _sign_in(win, user):
    win._login_win._on_login(user)
    QApplication.processEvents()


class TestInactivityLock:
    def test_watches_for_thirty_minutes_from_the_start(self, window):
        assert window._idle_lock.timeout_seconds == 30 * 60
        assert window._idle_lock._watching

    def test_goes_to_the_login_screen_after_thirty_minutes_idle(self, window):
        _go_idle(window)
        assert not window.isVisible()
        assert len(_logins()) == 1

    def test_stays_open_for_someone_who_is_still_working(self, window):
        window._idle_lock._mono_at -= 29 * 60
        window._idle_lock._wall_at -= 29 * 60
        window._idle_lock.check()
        assert window.isVisible() and _logins() == []

    def test_signing_back_in_shows_the_app_and_restarts_the_watch(self, window):
        _go_idle(window)
        assert not window._idle_lock._watching        # no second lock while locked
        _sign_in(window, ADMIN)
        assert window.isVisible() and _logins() == []
        assert window._idle_lock._watching
        assert window._idle_lock.seconds_idle() < 5

    def test_locks_again_after_another_idle_spell(self, window):
        _go_idle(window)
        _sign_in(window, ADMIN)
        _go_idle(window)
        assert not window.isVisible() and len(_logins()) == 1

    def test_the_lock_is_logged(self, window, caplog):
        import logging
        with caplog.at_level(logging.INFO):
            _go_idle(window)
        assert any("locked (inactivity)" in r.getMessage() for r in caplog.records)


class TestLockHidesEverything:
    def test_the_lock_button_locks(self, window):
        next(b for b in window.findChildren(QPushButton) if "Lock" in b.text()).click()
        assert not window.isVisible() and len(_logins()) == 1
        assert window._idle_lock._watching is False

    def test_other_open_windows_are_hidden_while_locked(self, qtbot, window):
        other = QWidget()
        qtbot.addWidget(other)
        other.show()
        _go_idle(window)
        assert not other.isVisible()

    def test_the_same_person_gets_their_windows_back(self, qtbot, window):
        other = QWidget()
        qtbot.addWidget(other)
        other.show()
        _go_idle(window)
        _sign_in(window, ADMIN)
        assert other.isVisible()

    def test_someone_else_signing_in_does_not_see_them(self, qtbot, window):
        other = QWidget()
        qtbot.addWidget(other)
        other.show()
        _go_idle(window)
        _sign_in(window, OTHER)
        assert not other.isVisible()
        assert window.current_user["username"] == "sam"

    def test_an_open_dialog_does_not_block_the_login_screen(self, qtbot, window):
        dialog = QDialog(window)
        dialog.setModal(True)
        QTimer.singleShot(50, lambda: _go_idle(window))
        dialog.exec()                                   # returns only because the lock dismissed it
        assert not dialog.isVisible()
        assert len(_logins()) == 1

    def test_an_open_message_box_is_dismissed_too(self, qtbot, window):
        box = QMessageBox(window)
        box.setWindowModality(box.windowModality().ApplicationModal)
        QTimer.singleShot(50, lambda: _go_idle(window))
        box.exec()
        assert not box.isVisible() and len(_logins()) == 1


def test_using_the_app_keeps_it_unlocked(qtbot, window):
    window._idle_lock._mono_at -= 29 * 60
    window._idle_lock._wall_at -= 29 * 60
    qtbot.mouseClick(window, Qt.MouseButton.LeftButton)
    window._idle_lock._mono_at -= 29 * 60
    window._idle_lock._wall_at -= 29 * 60
    window._idle_lock.check()
    assert window.isVisible()
