"""The ATRIA login screen and the controller behind it."""
from unittest.mock import MagicMock

import pytest
import requests

import controllers.atria_credentials_controller as creds
import scripts.fetch_atria_sales as atria
from views.settings.settings_atria import AtriaScreen


class Keystore:
    """Stands in for Windows Credential Manager."""
    def __init__(self, data=None, refuse=False, forget=False):
        self.data, self.refuse, self.forget = dict(data or {}), refuse, forget

    def get(self, key):
        return "" if self.forget else self.data.get(key, "")

    def set(self, key, value):
        if self.refuse:
            return False
        self.data[key] = value
        return True


@pytest.fixture
def store(monkeypatch):
    def install(**kw):
        ks = Keystore(**kw)
        monkeypatch.setattr(creds, "get_secret", ks.get)
        monkeypatch.setattr(creds, "set_secret", ks.set)
        return ks
    monkeypatch.delenv("ATRIA_USERNAME", raising=False)
    monkeypatch.delenv("ATRIA_PASSWORD", raising=False)
    return install


SAVED = {creds.USER_KEY: "shop", creds.PASS_KEY: "pw1"}


# ── status ────────────────────────────────────────────────────────────────────

def test_status_nothing_saved(store):
    store()
    assert creds.status() == {"source": "none", "username": ""}


def test_status_saved(store):
    store(data=SAVED)
    assert creds.status() == {"source": "keystore", "username": "shop"}


def test_status_half_a_login(store):
    store(data={creds.USER_KEY: "shop"})
    assert creds.status()["source"] == "incomplete"


def test_status_environment_login(store, monkeypatch):
    store()
    monkeypatch.setenv("ATRIA_USERNAME", "envuser")
    monkeypatch.setenv("ATRIA_PASSWORD", "envpw")
    assert creds.status() == {"source": "environment", "username": "envuser"}


def test_the_keystore_wins_over_the_environment(store, monkeypatch):
    store(data=SAVED)
    monkeypatch.setenv("ATRIA_USERNAME", "envuser")
    monkeypatch.setenv("ATRIA_PASSWORD", "envpw")
    assert creds.status()["source"] == "keystore"


# ── saving ────────────────────────────────────────────────────────────────────

def test_save_stores_both(store):
    ks = store()
    ok, msg = creds.save("  shop ", "secret")
    assert ok and ks.data == {creds.USER_KEY: "shop", creds.PASS_KEY: "secret"}
    assert "6:30" in msg


def test_a_blank_password_keeps_the_saved_one(store):
    ks = store(data=SAVED)
    assert creds.save("newname", "")[0]
    assert ks.data == {creds.USER_KEY: "newname", creds.PASS_KEY: "pw1"}


@pytest.mark.parametrize("user, pw, saved, why", [
    ("", "x", {}, "username"), ("shop", "", {}, "password"), ("", "", SAVED, "username")])
def test_missing_pieces_are_refused(store, user, pw, saved, why):
    ks = store(data=saved)
    ok, msg = creds.save(user, pw)
    assert not ok and why in msg and ks.data == saved


def test_windows_refusing_to_store_saves_nothing_anywhere_else(store):
    ks = store(refuse=True)
    ok, msg = creds.save("shop", "secret")
    assert not ok and "nothing was saved" in msg and ks.data == {}


def test_a_login_that_cannot_be_read_back_is_not_reported_as_saved(store):
    store(forget=True)
    ok, msg = creds.save("shop", "secret")
    assert not ok and "would not give it back" in msg


def test_the_password_is_never_written_to_the_log(store, caplog):
    store()
    creds.save("shop", "hunter2-secret")
    assert "hunter2-secret" not in caplog.text


# ── testing the login ─────────────────────────────────────────────────────────

def test_login_accepted(store, monkeypatch):
    store()
    login = MagicMock()
    monkeypatch.setattr(atria, "login", login)
    assert creds.test_login("shop", "pw") == (True, "ATRIA accepted this login.")
    assert login.call_args.args[1:] == ("shop", "pw")


def test_a_blank_password_tries_the_saved_one(store, monkeypatch):
    store(data=SAVED)
    login = MagicMock()
    monkeypatch.setattr(atria, "login", login)
    creds.test_login("", "")
    assert login.call_args.args[1:] == ("shop", "pw1")


def test_nothing_to_try(store):
    store()
    ok, msg = creds.test_login("", "")
    assert not ok and "Enter" in msg


def test_rejected_login_is_explained(store, monkeypatch):
    store()
    monkeypatch.setattr(atria, "login", MagicMock(side_effect=RuntimeError("Login appears to have failed - still on the login page")))
    ok, msg = creds.test_login("shop", "bad")
    assert not ok and msg == "ATRIA did not accept that username and password."


def test_other_atria_problems_pass_through(store, monkeypatch):
    store()
    monkeypatch.setattr(atria, "login", MagicMock(side_effect=RuntimeError("login page HTML changed")))
    assert creds.test_login("shop", "pw") == (False, "login page HTML changed")


def test_no_internet_is_explained(store, monkeypatch):
    store()
    monkeypatch.setattr(atria, "login", MagicMock(side_effect=requests.ConnectionError("offline")))
    ok, msg = creds.test_login("shop", "pw")
    assert not ok and "Could not reach ATRIA" in msg and "offline" in msg


# ── the screen ────────────────────────────────────────────────────────────────

@pytest.fixture
def screen(qtbot, store):
    def make(**kw):
        store(**kw)
        s = AtriaScreen()
        qtbot.addWidget(s)
        s.show()
        return s
    return make


def test_screen_with_nothing_saved(screen):
    s = screen()
    assert "No login is saved" in s.status.text() and s.username.text() == ""


def test_screen_shows_the_saved_username_but_never_the_password(screen):
    s = screen(data=SAVED)
    assert "saved in Windows Credential Manager" in s.status.text()
    assert s.username.text() == "shop" and s.password.text() == "" and "blank" in s.hint.text()
    assert s.password.echoMode().name == "Password"


def test_saving_from_the_screen(screen):
    s = screen()
    s.username.setText("shop")
    s.password.setText("secret")
    s.btn_save.click()
    assert "Saved" in s.result.text() and "saved in Windows" in s.status.text() and s.password.text() == ""


def test_a_refused_save_is_shown_in_red_and_the_screen_stays_honest(screen):
    s = screen(refuse=True)
    s.username.setText("shop")
    s.password.setText("secret")
    s.btn_save.click()
    assert "nothing was saved" in s.result.text() and "No login is saved" in s.status.text()


def test_testing_runs_off_screen_and_shows_the_answer(qtbot, screen, monkeypatch):
    s = screen(data=SAVED)
    monkeypatch.setattr(atria, "login", MagicMock())
    s.btn_test.click()
    assert not s.btn_test.isEnabled()
    qtbot.waitUntil(lambda: s.btn_test.isEnabled())
    assert s.result.text() == "ATRIA accepted this login."


def test_a_crash_in_the_test_is_shown_not_lost(qtbot, screen, monkeypatch):
    s = screen()
    monkeypatch.setattr(creds, "test_login", MagicMock(side_effect=ValueError("boom")))
    s.btn_test.click()
    qtbot.waitUntil(lambda: s.btn_test.isEnabled())
    assert "could not run" in s.result.text() and "boom" in s.result.text()


def test_a_second_click_while_testing_does_nothing(screen, monkeypatch):
    s = screen()
    s._testing = True
    called = MagicMock()
    monkeypatch.setattr(creds, "test_login", called)
    s._test()
    called.assert_not_called()
