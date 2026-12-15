"""Users settings: the add/edit dialog, PIN reset, deactivating, sign-in options, last-admin guard."""
from datetime import date, timedelta

import pytest
from unittest.mock import MagicMock
from PyQt6.QtCore import QDate, Qt
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

import controllers.user_controller as user_ctrl
import views.settings.settings_users as mod

YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No


@pytest.fixture()
def boxes(monkeypatch):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.question.return_value = YES
    monkeypatch.setattr(mod, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(mod, "show_error", lambda parent, text, exc=None, **k: errors.append(text))
    box.errors = errors
    return box


def _user(username):
    return next(u for u in user_ctrl.get_all() if u["username"] == username)


@pytest.fixture()
def team(test_db):
    user_ctrl.set_pin("admin", "1234")
    user_ctrl.create("sam", "Sam Smith", "STAFF", "4321",
                     rsa_cert_number="RSA-9", rsa_expiry_date=(date.today() + timedelta(days=10)).isoformat())
    user_ctrl.create("old", "Old Timer", "STAFF", "1111",
                     rsa_cert_number="RSA-1", rsa_expiry_date=(date.today() - timedelta(days=5)).isoformat())
    user_ctrl.set_active(_user("old")["id"], 0)


@pytest.fixture()
def screen(qtbot, team, boxes):
    widget = mod.UsersScreen()
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _select(widget, username):
    for r in range(widget._users_table.rowCount()):
        if widget._users_table.item(r, 1).text() == username:
            widget._users_table.selectRow(r)
            return
    raise AssertionError(username)


def _row(widget, username):
    for r in range(widget._users_table.rowCount()):
        if widget._users_table.item(r, 1).text() == username:
            return [widget._users_table.item(r, c).text() for c in range(5)]
    raise AssertionError(username)


def _fake_dialog(monkeypatch, cls, accept=True, **result):
    """Stand in for a dialog class: exec() accepts and result_data holds what was 'entered'."""
    class Fake:
        result_data = result
        def __init__(self, *a, **k): pass
        def exec(self): return QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected
    monkeypatch.setattr(mod, cls, Fake)


class TestUserList:
    def test_lists_everyone_with_status_and_rsa_expiry(self, screen):
        assert _row(screen, "sam")[2:4] == ["STAFF", "Active"]
        assert _row(screen, "old")[3] == "Inactive"
        assert _row(screen, "sam")[4] == (date.today() + timedelta(days=10)).strftime("%d/%m/%Y")
        assert _row(screen, "admin")[4] == ""

    def test_rsa_expiry_is_coloured_by_urgency(self, screen):
        from config import styles
        def colour(username):
            r = next(i for i in range(screen._users_table.rowCount()) if screen._users_table.item(i, 1).text() == username)
            return screen._users_table.item(r, 4).foreground().color().name()
        assert colour("sam") == styles.CLR_WARNING.lower()          # due soon

    def test_buttons_follow_the_selection(self, screen):
        assert not screen._btn_edit.isEnabled() and not screen._btn_toggle.isEnabled()
        _select(screen, "sam")
        assert screen._btn_edit.isEnabled() and screen._btn_reset_pin.isEnabled()
        assert screen._btn_toggle.text() == "Deactivate"
        _select(screen, "old")
        assert screen._btn_toggle.text() == "Reactivate"


class TestAddAndEdit:
    def test_adding_a_user(self, screen, monkeypatch):
        _fake_dialog(monkeypatch, "_UserDialog", username="pat", full_name="Pat Jones", role="MANAGER",
                     pin="5678", rsa_cert_number=None, rsa_expiry_date=None)
        screen._add_user()
        assert _row(screen, "pat")[2] == "MANAGER" and user_ctrl.verify_pin("pat", "5678")

    def test_cancelling_adds_nothing(self, screen, monkeypatch):
        _fake_dialog(monkeypatch, "_UserDialog", accept=False)
        screen._add_user()
        assert screen._users_table.rowCount() == 3

    def test_a_failure_creating_a_user_is_reported(self, screen, boxes, monkeypatch):
        _fake_dialog(monkeypatch, "_UserDialog", username="sam", full_name="Dupe", role="STAFF",
                     pin="5678", rsa_cert_number=None, rsa_expiry_date=None)     # username already taken
        screen._add_user()
        assert boxes.errors == ["Could not create user."]

    def test_editing_a_user_and_resetting_their_pin_in_the_same_step(self, screen, monkeypatch):
        _select(screen, "sam")
        _fake_dialog(monkeypatch, "_UserDialog", username="sam", full_name="Samuel Smith", role="MANAGER",
                     pin="9999", rsa_cert_number=None, rsa_expiry_date=None)
        screen._edit_user()
        assert _row(screen, "sam")[:3] == ["Samuel Smith", "sam", "MANAGER"]
        assert user_ctrl.verify_pin("sam", "9999") and not user_ctrl.verify_pin("sam", "4321")

    def test_editing_without_a_new_pin_keeps_the_old_one(self, screen, monkeypatch):
        _select(screen, "sam")
        _fake_dialog(monkeypatch, "_UserDialog", username="sam", full_name="Sam S", role="STAFF",
                     pin=None, rsa_cert_number=None, rsa_expiry_date=None)
        screen._edit_user()
        assert user_ctrl.verify_pin("sam", "4321")

    def test_nothing_selected(self, screen, monkeypatch):
        _fake_dialog(monkeypatch, "_UserDialog", username="x", full_name="x", role="STAFF", pin=None,
                     rsa_cert_number=None, rsa_expiry_date=None)
        screen._users_table.setCurrentCell(-1, -1)
        screen._edit_user()
        screen._reset_pin()
        screen._toggle_active()
        assert screen._users_table.rowCount() == 3

    def test_a_failure_updating_is_reported(self, screen, boxes, monkeypatch):
        _select(screen, "sam")
        _fake_dialog(monkeypatch, "_UserDialog", username="admin", full_name="x", role="STAFF", pin=None,
                     rsa_cert_number=None, rsa_expiry_date=None)           # clashes with an existing username
        screen._edit_user()
        assert boxes.errors == ["Could not update user."]


class TestUserDialogValidation:
    @pytest.fixture()
    def dialog(self, qtbot, test_db, boxes):
        dlg = mod._UserDialog()
        qtbot.addWidget(dlg)
        dlg.show()
        return dlg

    def _fill(self, dlg, **values):
        dlg._full_name.setText(values.get("name", "Jane Smith"))
        dlg._username.setText(values.get("username", " JSmith "))
        dlg._role.setCurrentText(values.get("role", "STAFF"))
        dlg._pin.setText(values.get("pin", "1234"))
        dlg._pin2.setText(values.get("pin2", values.get("pin", "1234")))

    @pytest.mark.parametrize("field, value, message", [
        ("name", "  ", "Full Name"), ("username", "  ", "Username"),
        ("role", "— Select a role —", "select a role"),
        ("pin", "", "PIN is required"), ("pin", "12", "4–8 digits"), ("pin", "12ab", "4–8 digits"),
        ("pin2", "9999", "do not match")])
    def test_refusals(self, dialog, boxes, field, value, message):
        self._fill(dialog, **{field: value})
        dialog._validate()
        assert message.lower() in boxes.warning.call_args.args[2].lower()
        assert dialog.result() != QDialog.DialogCode.Accepted

    def test_a_valid_user(self, dialog):
        self._fill(dialog, role="MANAGER")
        dialog._validate()
        assert dialog.result_data == {"full_name": "Jane Smith", "username": "jsmith", "role": "MANAGER",
                                      "pin": "1234", "rsa_cert_number": None, "rsa_expiry_date": None}

    def test_rsa_needs_a_certificate_number(self, dialog, boxes):
        self._fill(dialog)
        dialog._has_rsa.setChecked(True)
        dialog._validate()
        assert "RSA certificate number" in boxes.warning.call_args.args[2]
        dialog._rsa_cert_number.setText("RSA-77")
        dialog._rsa_expiry.setDate(QDate(2030, 5, 1))
        dialog._validate()
        assert (dialog.result_data["rsa_cert_number"], dialog.result_data["rsa_expiry_date"]) == ("RSA-77", "2030-05-01")

    def test_the_rsa_fields_follow_the_checkbox(self, dialog):
        assert not dialog._rsa_cert_number.isEnabled()
        dialog._has_rsa.setChecked(True)
        assert dialog._rsa_cert_number.isEnabled() and dialog._rsa_expiry.isEnabled()

    def test_editing_shows_the_users_details_and_pin_is_optional(self, qtbot, team, boxes):
        dlg = mod._UserDialog(user=_user("sam"))
        qtbot.addWidget(dlg)
        assert dlg._full_name.text() == "Sam Smith" and dlg._role.currentText() == "STAFF"
        assert dlg._has_rsa.isChecked() and dlg._rsa_cert_number.text() == "RSA-9"
        dlg._validate()
        assert dlg.result_data["pin"] is None


class TestPinReset:
    def test_resets_the_pin(self, screen, boxes, monkeypatch):
        _select(screen, "sam")
        monkeypatch.setattr(mod._PinInputDialog, "get_pin", staticmethod(lambda prompt, parent=None: ("7777", True)))
        screen._reset_pin()
        assert user_ctrl.verify_pin("sam", "7777") and "PIN updated for Sam Smith" in boxes.information.call_args.args[2]

    def test_cancelled_reset_changes_nothing(self, screen, monkeypatch):
        _select(screen, "sam")
        monkeypatch.setattr(mod._PinInputDialog, "get_pin", staticmethod(lambda prompt, parent=None: (None, False)))
        screen._reset_pin()
        assert user_ctrl.verify_pin("sam", "4321")

    def test_a_failure_is_reported(self, screen, boxes, monkeypatch):
        _select(screen, "sam")
        monkeypatch.setattr(mod._PinInputDialog, "get_pin", staticmethod(lambda prompt, parent=None: ("7777", True)))
        def boom(uid, pin):
            raise RuntimeError("locked")
        monkeypatch.setattr(user_ctrl, "set_pin_by_id", boom)
        screen._reset_pin()
        assert boxes.errors == ["Could not update PIN."]

    @pytest.mark.parametrize("pin, pin2, message", [("12", "12", "4–8 digits"), ("1234", "4321", "do not match")])
    def test_the_pin_dialog_validates(self, qtbot, test_db, boxes, pin, pin2, message):
        dlg = mod._PinInputDialog("New PIN")
        qtbot.addWidget(dlg)
        dlg._pin.setText(pin)
        dlg._pin2.setText(pin2)
        dlg._validate()
        assert message in boxes.warning.call_args.args[2] and dlg.result() != QDialog.DialogCode.Accepted

    def test_the_pin_dialog_returns_a_valid_pin(self, qtbot, test_db, boxes, monkeypatch):
        def fake_exec(dlg):
            dlg._pin.setText("2468")
            dlg._pin2.setText("2468")
            dlg._validate()
            return dlg.result()
        monkeypatch.setattr(mod._PinInputDialog, "exec", fake_exec)
        assert mod._PinInputDialog.get_pin("New PIN") == ("2468", True)

    def test_a_cancelled_pin_dialog(self, qtbot, test_db, monkeypatch):
        monkeypatch.setattr(mod._PinInputDialog, "exec", lambda dlg: QDialog.DialogCode.Rejected)
        assert mod._PinInputDialog.get_pin("New PIN") == (None, False)


class TestDeactivate:
    def test_deactivating_asks_first(self, screen, boxes):
        _select(screen, "sam")
        screen._toggle_active()
        assert "no longer be able to log in" in boxes.question.call_args.args[2]
        assert _row(screen, "sam")[3] == "Inactive"

    def test_declining_keeps_them_active(self, screen, boxes):
        boxes.question.return_value = NO
        _select(screen, "sam")
        screen._toggle_active()
        assert _row(screen, "sam")[3] == "Active"

    def test_reactivating_needs_no_confirmation(self, screen, boxes):
        _select(screen, "old")
        screen._toggle_active()
        boxes.question.assert_not_called()
        assert _row(screen, "old")[3] == "Active"


class TestLastAdminGuard:
    def test_the_only_admin_cannot_be_deactivated(self, screen, boxes):
        _select(screen, "admin")
        screen._toggle_active()
        assert boxes.warning.call_args.args[1] == "Cannot Deactivate"
        assert "only active Admin" in boxes.warning.call_args.args[2]
        assert _row(screen, "admin")[3] == "Active"

    def test_the_only_admin_cannot_be_demoted(self, team):
        admin = _user("admin")
        with pytest.raises(ValueError, match="only active Admin"):
            user_ctrl.update(admin["id"], "admin", "Administrator", "STAFF")
        assert _user("admin")["role"] == "ADMIN"

    def test_with_a_second_admin_either_can_be_deactivated_or_demoted(self, team):
        user_ctrl.create("boss", "Second Admin", "ADMIN", "2222")
        user_ctrl.set_active(_user("admin")["id"], 0)                    # fine: boss remains
        assert _user("admin")["active"] == 0
        with pytest.raises(ValueError):
            user_ctrl.set_active(_user("boss")["id"], 0)                 # but not the last one

    def test_an_inactive_admin_does_not_count(self, team):
        user_ctrl.create("boss", "Second Admin", "ADMIN", "2222")
        user_ctrl.set_active(_user("boss")["id"], 0)
        with pytest.raises(ValueError):
            user_ctrl.set_active(_user("admin")["id"], 0)

    def test_ordinary_edits_to_an_admin_still_work(self, team):
        admin = _user("admin")
        user_ctrl.update(admin["id"], "admin", "Shop Owner", "ADMIN")
        assert _user("admin")["full_name"] == "Shop Owner"


class TestSignInOptions:
    def test_saving_stores_the_choice_when_available(self, screen, boxes, monkeypatch):
        import config.app_config as app_config
        saved = []
        monkeypatch.setattr(app_config, "set_merged_login", lambda on: saved.append(on))
        screen._merged_login_check.setEnabled(True)
        screen._merged_login_check.setChecked(True)
        screen._save()
        assert saved == [True] and boxes.information.called and not screen.isVisible()

    def test_a_disabled_option_is_not_saved(self, screen, boxes, monkeypatch):
        import config.app_config as app_config
        saved = []
        monkeypatch.setattr(app_config, "set_merged_login", lambda on: saved.append(on))
        screen._merged_login_check.setEnabled(False)
        screen._save()
        assert saved == []

    def test_username_clashes_between_stores_are_flagged(self, screen, monkeypatch):
        monkeypatch.setattr(user_ctrl, "find_username_conflicts", lambda: ["sam", "pat"])
        screen._load_signin()
        assert screen._signin_conflict_warn.isVisible() or screen._signin_conflict_warn.text()
        assert "sam, pat" in screen._signin_conflict_warn.text()
        assert not screen._merged_login_check.isEnabled() and not screen._merged_login_check.isChecked()

    def test_no_clashes_reads_the_saved_setting(self, screen, monkeypatch):
        import config.app_config as app_config
        monkeypatch.setattr(user_ctrl, "find_username_conflicts", lambda: [])
        monkeypatch.setattr(app_config, "get_merged_login", lambda: True)
        monkeypatch.setattr(mod.app_settings, "STORES", [{"db": "a"}, {"db": "b"}])
        screen._load_signin()
        assert screen._merged_login_check.isChecked() and screen._merged_login_check.isEnabled()
