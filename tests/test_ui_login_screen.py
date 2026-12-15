"""LoginScreen and the first-run PIN dialog: PIN checks, lockout, store switching."""
from datetime import datetime, timedelta

import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QMessageBox

import controllers.user_controller as user_ctrl
import views.login_screen as login_mod


@pytest.fixture(autouse=True)
def _fresh_counters():
    """Failed-attempt counters live at module level (by design); start each test clean."""
    login_mod._failed_attempts.clear()
    login_mod._lockout_until.clear()
    yield
    login_mod._failed_attempts.clear()
    login_mod._lockout_until.clear()


@pytest.fixture()
def staff(test_db):
    """Admin (PIN 1234) and an active Sam (PIN 4321); Pat is inactive."""
    user_ctrl.set_pin("admin", "1234")
    user_ctrl.create("sam", "Sam Smith", "STAFF", "4321")
    user_ctrl.create("pat", "Pat Jones", "STAFF", "1111")
    pat = next(u for u in user_ctrl.get_all() if u["username"] == "pat")
    user_ctrl.set_active(pat["id"], 0)


def _screen(qtbot, **kwargs):
    entered = []
    widget = login_mod.LoginScreen(on_login=entered.append, **kwargs)
    widget.entered = entered
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _buttons(widget):
    return {widget._user_btn_area.itemAt(i).widget().text(): widget._user_btn_area.itemAt(i).widget()
            for i in range(widget._user_btn_area.count())}


def _pick(widget, name):
    _buttons(widget)[name].click()


def _try_pin(widget, pin):
    widget.pin_input.setText(pin)
    widget._attempt_login()


class TestUserList:
    def test_lists_active_users_only(self, qtbot, staff):
        assert set(_buttons(_screen(qtbot))) == {"Administrator", "Sam Smith"}

    def test_a_lone_user_is_already_selected(self, qtbot, test_db):
        widget = _screen(qtbot)
        assert widget._selected_user["username"] == "admin"

    def test_window_title(self, qtbot, staff):
        assert _screen(qtbot).windowTitle().endswith("Login")


class TestSignIn:
    def test_correct_pin_signs_in(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        _try_pin(widget, "4321")
        assert [u["username"] for u in widget.entered] == ["sam"]

    def test_pressing_enter_signs_in(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        widget.pin_input.setText("4321")
        qtbot.keyClick(widget.pin_input, Qt.Key.Key_Return)
        assert len(widget.entered) == 1

    def test_choose_a_name_first(self, qtbot, staff):
        widget = _screen(qtbot)
        _try_pin(widget, "1234")
        assert "select your name" in widget.status_lbl.text().lower() and widget.entered == []

    def test_a_pin_is_required(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        _try_pin(widget, "  ")
        assert "enter your PIN" in widget.status_lbl.text() and widget.entered == []

    def test_wrong_pin_is_refused_and_counted(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        _try_pin(widget, "9999")
        assert widget.entered == []
        assert widget.status_lbl.text() == "Incorrect PIN. 4 attempt(s) remaining."
        assert widget.pin_input.text() == ""

    def test_one_users_pin_does_not_open_another_account(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        _try_pin(widget, "1234")                    # the admin's PIN
        assert widget.entered == []

    def test_success_clears_earlier_failures(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        for _ in range(3):
            _try_pin(widget, "0000")
        _try_pin(widget, "4321")
        assert login_mod._failed_attempts.get("sam") is None
        assert len(widget.entered) == 1


class TestLockout:
    def _fail_five_times(self, widget):
        for _ in range(5):
            _try_pin(widget, "0000")

    def test_five_wrong_pins_lock_the_account(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        self._fail_five_times(widget)
        assert not widget.login_btn.isEnabled() and not widget.pin_input.isEnabled()
        assert widget.status_lbl.text().startswith("Too many attempts. Try again in")
        assert "sam" in login_mod._lockout_until

    def test_the_right_pin_is_ignored_while_locked(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        self._fail_five_times(widget)
        _try_pin(widget, "4321")
        assert widget.entered == []

    def test_lockout_survives_closing_and_reopening_the_screen(self, qtbot, staff):
        first = _screen(qtbot)
        _pick(first, "Sam Smith")
        self._fail_five_times(first)
        first.close()
        second = _screen(qtbot)
        _pick(second, "Sam Smith")
        assert not second.login_btn.isEnabled()
        _try_pin(second, "4321")
        assert second.entered == []

    def test_it_unlocks_when_the_time_is_up(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        self._fail_five_times(widget)
        login_mod._lockout_until["sam"] = datetime.now() - timedelta(seconds=1)
        widget._tick_countdown()
        assert widget.login_btn.isEnabled() and widget.pin_input.isEnabled()
        assert widget.status_lbl.text() == ""
        _try_pin(widget, "4321")
        assert len(widget.entered) == 1

    def test_the_countdown_shows_the_seconds_left(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        self._fail_five_times(widget)
        login_mod._lockout_until["sam"] = datetime.now() + timedelta(seconds=12)
        widget._tick_countdown()
        assert "12s" in widget.status_lbl.text() or "11s" in widget.status_lbl.text()

    def test_locking_one_person_does_not_lock_another(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        self._fail_five_times(widget)
        _pick(widget, "Administrator")
        assert widget.login_btn.isEnabled() and widget._countdown_username is None
        _try_pin(widget, "1234")
        assert [u["username"] for u in widget.entered] == ["admin"]

    def test_picking_a_locked_user_starts_the_countdown(self, qtbot, staff):
        widget = _screen(qtbot)
        _pick(widget, "Sam Smith")
        self._fail_five_times(widget)
        _pick(widget, "Administrator")
        _pick(widget, "Sam Smith")
        assert not widget.login_btn.isEnabled() and widget._countdown_username == "sam"

    def test_tick_with_no_lockout_record_unlocks(self, qtbot, staff):
        widget = _screen(qtbot)
        widget._countdown_username = "ghost"
        widget.login_btn.setEnabled(False)
        widget._tick_countdown()
        assert widget.login_btn.isEnabled()


class TestMergedSignIn:
    """The combined cross-store screen: username and PIN typed, no user list."""

    @pytest.fixture()
    def stores(self, monkeypatch, staff):
        users = {"sam": {"id": 2, "username": "sam", "full_name": "Sam Smith", "role": "STAFF",
                         "db_path": None, "store_name": None}}
        monkeypatch.setattr(user_ctrl, "find_user_for_login", lambda name: users.get(name))
        return users

    def test_signs_in_with_username_and_pin(self, qtbot, stores):
        widget = _screen(qtbot, merged=True)
        widget.username_input.setText("  SAM ")          # trimmed and case-insensitive
        _try_pin(widget, "4321")
        assert [u["username"] for u in widget.entered] == ["sam"]

    def test_both_fields_are_required(self, qtbot, stores):
        widget = _screen(qtbot, merged=True)
        _try_pin(widget, "4321")
        assert widget.status_lbl.text() == "Enter your username and PIN."

    def test_unknown_user_and_wrong_pin_look_the_same(self, qtbot, stores):
        widget = _screen(qtbot, merged=True)
        widget.username_input.setText("nobody")
        _try_pin(widget, "4321")
        unknown = widget.status_lbl.text()
        widget.username_input.setText("sam")
        _try_pin(widget, "0000")
        assert unknown.startswith("Invalid username or PIN.")
        assert widget.status_lbl.text().split(".")[0] == unknown.split(".")[0]
        assert widget.entered == []

    def test_unknown_usernames_are_locked_out_too(self, qtbot, stores):
        widget = _screen(qtbot, merged=True)
        widget.username_input.setText("nobody")
        for _ in range(5):
            _try_pin(widget, "0000")
        assert not widget.username_input.isEnabled() and not widget.login_btn.isEnabled()
        widget._unlock()
        assert widget.username_input.isEnabled()

    def test_the_users_store_is_selected_before_the_pin_is_checked(self, qtbot, stores, monkeypatch):
        import config.settings as cfg
        import database.connection as conn_mod
        monkeypatch.setattr(cfg, "DATABASE_PATH", "/original.db")
        monkeypatch.setattr(cfg, "ACTIVE_STORE_NAME", "Original")
        stores["sam"].update(db_path=conn_mod.DATABASE_PATH, store_name="Harcourt")
        widget = _screen(qtbot, merged=True)
        widget.username_input.setText("sam")
        _try_pin(widget, "4321")
        assert cfg.ACTIVE_STORE_NAME == "Harcourt" and cfg.DATABASE_PATH == conn_mod.DATABASE_PATH
        assert len(widget.entered) == 1

    def test_merged_screen_has_a_plain_title(self, qtbot, stores):
        assert _screen(qtbot, merged=True).windowTitle() == "BackOfficePro — Login"


class TestSetupPinDialog:
    @pytest.fixture()
    def dialog(self, qtbot, test_db, monkeypatch):
        box = MagicMock(spec=QMessageBox)
        monkeypatch.setattr(login_mod, "QMessageBox", box)
        dlg = login_mod._SetupPinDialog()
        qtbot.addWidget(dlg)
        dlg.box = box
        return dlg

    @pytest.mark.parametrize("pin", ["123", "12a4", "abcd", ""])
    def test_pin_must_be_four_digits(self, dialog, pin):
        dialog.pin1.setText(pin)
        dialog.pin2.setText(pin)
        dialog._save()
        dialog.box.warning.assert_called_once()
        assert dialog.result() != dialog.DialogCode.Accepted

    def test_the_two_entries_must_match(self, dialog):
        dialog.pin1.setText("1234")
        dialog.pin2.setText("1235")
        dialog._save()
        assert dialog.box.warning.call_args.args[1] == "Mismatch"
        assert dialog.pin2.text() == ""

    def test_saves_the_admin_pin_and_closes(self, dialog):
        dialog.pin1.setText("2468")
        dialog.pin2.setText("2468")
        dialog._save()
        assert dialog.result() == dialog.DialogCode.Accepted
        assert user_ctrl.verify_pin("admin", "2468")
        assert not user_ctrl.verify_pin("admin", "1234")
