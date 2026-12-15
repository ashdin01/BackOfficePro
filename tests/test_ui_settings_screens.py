"""Store details, backup, purchase-order email and music settings screens."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

import controllers.music_controller as music_ctrl
import controllers.settings_controller as settings_ctrl


def _show(qtbot, widget):
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _boxes(monkeypatch, module):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    monkeypatch.setattr(module, "QMessageBox", box)
    errors = []
    monkeypatch.setattr(module, "show_error", lambda parent, text, exc=None, **k: errors.append(text), raising=False)
    box.errors = errors
    return box


# ── Store details ────────────────────────────────────────────────────────────

class TestStoreDetails:
    @pytest.fixture()
    def screen(self, qtbot, test_db, monkeypatch):
        import views.settings.settings_store as mod
        widget = _show(qtbot, mod.StoreDetailsScreen())
        widget.box = _boxes(monkeypatch, mod)
        return widget

    def _fill(self, screen, **values):
        for key, text in values.items():
            screen._fields[key].setText(text)

    def test_saves_every_field(self, screen):
        self._fill(screen, store_name="Harcourt Apples", store_abn="51 824 753 556",
                   store_phone="03 5439 1234", email_accounts="accounts@harcourt.example")
        screen._save()
        saved = settings_ctrl.get_all_settings()
        assert saved["store_name"] == "Harcourt Apples"
        assert saved["email_accounts"] == "accounts@harcourt.example"
        assert saved["store_abn"].replace(" ", "") == "51824753556"
        screen.box.information.assert_called_once()
        assert not screen.isVisible()

    def test_the_abn_is_tidied_in_the_box(self, screen):
        self._fill(screen, store_name="X", store_abn="51824753556")
        screen._save()
        assert screen._fields["store_abn"].text().count(" ") >= 2

    def test_a_store_name_is_required(self, screen):
        self._fill(screen, store_name="  ")
        screen._save()
        assert "Store Name is required" in screen.box.warning.call_args.args[2]
        assert screen.isVisible()

    @pytest.mark.parametrize("field, value, label", [
        ("store_abn", "123", "ABN"), ("store_phone", "abc", "Phone"),
        ("email_contact", "not-an-email", "Contact Email")])
    def test_bad_values_are_refused_with_the_field_named(self, screen, field, value, label):
        self._fill(screen, store_name="X", **{field: value})
        screen._save()
        assert label in screen.box.warning.call_args.args[2]
        assert settings_ctrl.get_all_settings().get("store_name") != "X"

    def test_all_problems_are_listed_together(self, screen):
        self._fill(screen, store_name="", store_abn="1", email_accounts="bad")
        screen._save()
        message = screen.box.warning.call_args.args[2]
        assert "Store Name" in message and "ABN" in message and "Accounts Email" in message

    def test_loads_what_was_saved(self, qtbot, screen):
        import views.settings.settings_store as mod
        settings_ctrl.set_setting("store_name", "Fords Fresh")
        again = _show(qtbot, mod.StoreDetailsScreen())
        assert again._fields["store_name"].text() == "Fords Fresh"


# ── Backup ───────────────────────────────────────────────────────────────────

class TestBackupSettings:
    @pytest.fixture()
    def screen(self, qtbot, test_db, monkeypatch):
        import views.settings.settings_backup as mod
        widget = _show(qtbot, mod.BackupScreen())
        widget.box = _boxes(monkeypatch, mod)
        return widget

    def test_save(self, screen):
        screen._fields["backup_email"].setText(" owner@shop.example ")
        screen._fields["backup_local_path"].setText("/media/usb")
        screen._save()
        saved = settings_ctrl.get_all_settings()
        assert saved["backup_email"] == "owner@shop.example" and saved["backup_local_path"] == "/media/usb"
        assert not screen.isVisible()

    def test_a_bad_email_is_refused(self, screen):
        screen._fields["backup_email"].setText("nope")
        screen._save()
        assert "Backup Email" in screen.box.warning.call_args.args[2]
        assert screen.isVisible()

    def test_browse_fills_the_folder(self, screen, monkeypatch):
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "/mnt/backups")
        screen._browse_backup_folder()
        assert screen._fields["backup_local_path"].text() == "/mnt/backups"
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "")
        screen._browse_backup_folder()
        assert screen._fields["backup_local_path"].text() == "/mnt/backups"

    def test_backup_now_needs_a_folder(self, screen):
        screen._backup_to_folder_now()
        assert screen.box.warning.call_args.args[1] == "No Folder Selected"

    @pytest.mark.parametrize("ok, shown", [(True, "information"), (False, "critical")])
    def test_backup_now_reports_the_result(self, screen, monkeypatch, ok, shown):
        import controllers.backup_controller as backup_ctrl
        monkeypatch.setattr(backup_ctrl, "backup_to_local_path", lambda: (ok, "message here"))
        screen._fields["backup_local_path"].setText("/media/usb")
        screen._backup_to_folder_now()
        assert getattr(screen.box, shown).call_args.args[2] == "message here"
        assert settings_ctrl.get_setting("backup_local_path") == "/media/usb"

    def test_backup_now_failure_is_reported(self, screen, monkeypatch):
        import controllers.backup_controller as backup_ctrl
        def boom():
            raise OSError("drive removed")
        monkeypatch.setattr(backup_ctrl, "backup_to_local_path", boom)
        screen._fields["backup_local_path"].setText("/media/usb")
        screen._backup_to_folder_now()
        assert screen.box.errors == ["Could not back up to folder."]

    def test_test_email_needs_an_address(self, screen):
        screen._test_backup_email()
        assert screen.box.warning.call_args.args[1] == "No Email Address"

    def test_test_email_sends_a_backup(self, screen, monkeypatch):
        import controllers.backup_controller as backup_ctrl
        import utils.email_graph as graph
        sent = []
        monkeypatch.setattr(backup_ctrl, "silent_auto_backup", lambda: "/tmp/backup.db")
        monkeypatch.setattr(graph, "send_backup", lambda path, to: sent.append((path, to)))
        screen._fields["backup_email"].setText("owner@shop.example")
        screen._test_backup_email()
        assert sent == [("/tmp/backup.db", "owner@shop.example")]
        assert screen.box.information.call_args.args[1] == "Test Backup Email Sent"

    def test_test_email_when_no_backup_could_be_made(self, screen, monkeypatch):
        import controllers.backup_controller as backup_ctrl
        monkeypatch.setattr(backup_ctrl, "silent_auto_backup", lambda: None)
        screen._fields["backup_email"].setText("owner@shop.example")
        screen._test_backup_email()
        assert screen.box.critical.call_args.args[1] == "Backup Failed"

    @pytest.mark.parametrize("error, title", [
        (RuntimeError("no tenant id"), "Email Configuration Error"),
        (ImportError("msal"), "Missing Library")])
    def test_test_email_configuration_problems(self, screen, monkeypatch, error, title):
        import controllers.backup_controller as backup_ctrl
        import utils.email_graph as graph
        monkeypatch.setattr(backup_ctrl, "silent_auto_backup", lambda: "/tmp/b.db")
        def boom(path, to):
            raise error
        monkeypatch.setattr(graph, "send_backup", boom)
        screen._fields["backup_email"].setText("owner@shop.example")
        screen._test_backup_email()
        assert screen.box.critical.call_args.args[1] == title

    def test_test_email_unexpected_failure(self, screen, monkeypatch):
        import controllers.backup_controller as backup_ctrl
        import utils.email_graph as graph
        monkeypatch.setattr(backup_ctrl, "silent_auto_backup", lambda: "/tmp/b.db")
        def boom(path, to):
            raise ValueError("odd")
        monkeypatch.setattr(graph, "send_backup", boom)
        screen._fields["backup_email"].setText("owner@shop.example")
        screen._test_backup_email()
        assert screen.box.errors == ["Could not send test backup email."]


# ── Purchase order email (Microsoft Graph) ───────────────────────────────────

class TestPurchaseOrderSettings:
    @pytest.fixture()
    def vault(self, monkeypatch):
        import views.settings.settings_purchase_orders as mod
        store = {"works": True, "data": {}}
        monkeypatch.setattr(mod, "get_secret", lambda key: store["data"].get(key, ""))
        def put(key, value):
            if not store["works"]:
                return False
            store["data"][key] = value
            return True
        monkeypatch.setattr(mod, "set_secret", put)
        return store

    def _open(self, qtbot, monkeypatch):
        import views.settings.settings_purchase_orders as mod
        widget = _show(qtbot, mod.PurchaseOrdersScreen())
        widget.box = _boxes(monkeypatch, mod)
        return widget

    def test_a_legacy_secret_in_the_database_moves_to_the_keychain(self, qtbot, test_db, vault, monkeypatch):
        settings_ctrl.set_setting("graph_client_secret", "s3cret")
        screen = self._open(qtbot, monkeypatch)
        assert vault["data"]["graph_client_secret"] == "s3cret"
        assert settings_ctrl.get_setting("graph_client_secret") == ""
        assert screen._fields["graph_client_secret"].text() == "s3cret" and not screen._keyring_warn.isVisible()

    def test_without_a_keychain_the_secret_stays_and_a_warning_shows(self, qtbot, test_db, vault, monkeypatch):
        vault["works"] = False
        settings_ctrl.set_setting("graph_client_secret", "s3cret")
        screen = self._open(qtbot, monkeypatch)
        assert screen._keyring_warn.isVisible() and settings_ctrl.get_setting("graph_client_secret") == "s3cret"

    def test_save_puts_the_secret_in_the_keychain_only(self, qtbot, test_db, vault, monkeypatch):
        screen = self._open(qtbot, monkeypatch)
        screen._fields["graph_client_secret"].setText(" new-secret ")
        screen._fields["graph_from_address"].setText("orders@shop.example")
        screen._save()
        assert vault["data"]["graph_client_secret"] == "new-secret"
        assert settings_ctrl.get_setting("graph_client_secret") == ""
        assert settings_ctrl.get_setting("graph_from_address") == "orders@shop.example"
        assert not screen.isVisible()

    def test_save_falls_back_to_the_database_without_a_keychain(self, qtbot, test_db, vault, monkeypatch):
        screen = self._open(qtbot, monkeypatch)
        vault["works"] = False
        screen._fields["graph_client_secret"].setText("fallback")
        screen._save()
        assert settings_ctrl.get_setting("graph_client_secret") == "fallback"

    def test_a_bad_from_address_blocks_the_save(self, qtbot, test_db, vault, monkeypatch):
        screen = self._open(qtbot, monkeypatch)
        screen._fields["graph_from_address"].setText("nope")
        screen._fields["graph_client_secret"].setText("x")
        screen._save()
        assert "Graph From Address" in screen.box.warning.call_args.args[2]
        assert "graph_client_secret" not in vault["data"]

    @pytest.mark.parametrize("outcome, shown", [((True, "Connected"), "information"),
                                                ((False, "Bad tenant"), "critical")])
    def test_connection_test_reports_the_result(self, qtbot, test_db, vault, monkeypatch, outcome, shown):
        import utils.email_graph as graph
        monkeypatch.setattr(graph, "test_graph_connection", lambda: outcome)
        screen = self._open(qtbot, monkeypatch)
        screen._fields["graph_client_secret"].setText("typed")
        screen._test_graph()
        assert getattr(screen.box, shown).call_args.args[2] == outcome[1]
        assert vault["data"]["graph_client_secret"] == "typed"

    def test_connection_test_failure_is_reported(self, qtbot, test_db, vault, monkeypatch):
        import utils.email_graph as graph
        def boom():
            raise RuntimeError("offline")
        monkeypatch.setattr(graph, "test_graph_connection", boom)
        screen = self._open(qtbot, monkeypatch)
        screen._test_graph()
        assert screen.box.errors == ["Could not test Microsoft Graph connection."]


# ── Music ────────────────────────────────────────────────────────────────────

@pytest.mark.audio
class TestMusicSettings:
    @pytest.fixture()
    def screen(self, qtbot, test_db, monkeypatch):
        import views.settings.settings_music as mod
        import views.widgets.music_player as player
        reloaded = []
        monkeypatch.setattr(player, "output_devices", lambda: [("Speakers", "dev-1"), ("HDMI", "dev-2")])
        monkeypatch.setattr(player, "get_engine", lambda: MagicMock(reload=lambda: reloaded.append(1)))
        widget = _show(qtbot, mod.MusicScreen())
        widget.table.setRowCount(0)              # start without the built-in example slots
        widget.box = _boxes(monkeypatch, mod)
        widget.reloaded = reloaded
        return widget

    def _slot(self, screen, name, start, end, folder):
        screen._add_row({"name": name, "start": start, "end": end, "folder": folder})

    def test_lists_the_audio_outputs(self, screen):
        assert [screen.device_cb.itemText(i) for i in range(3)] == ["System default", "Speakers", "HDMI"]

    def test_saves_slots_and_settings_and_reloads_the_player(self, screen, tmp_path):
        self._slot(screen, "Morning", "07:00", "12:00", str(tmp_path))
        screen.enabled_chk.setChecked(True)
        screen.device_cb.setCurrentIndex(screen.device_cb.findData("dev-2"))
        screen._save()
        assert music_ctrl.get_slots()[0]["name"] == "Morning"
        assert music_ctrl.is_enabled() and music_ctrl.get_output() == "dev-2"
        assert screen.reloaded == [1] and not screen.isVisible()

    def test_a_saved_setup_comes_back(self, qtbot, screen, tmp_path):
        import views.settings.settings_music as mod
        self._slot(screen, "Evening", "17:00", "22:00", str(tmp_path))
        screen.enabled_chk.setChecked(True)
        screen._save()
        again = _show(qtbot, mod.MusicScreen())
        assert again.enabled_chk.isChecked() and again.table.item(0, 0).text() == "Evening"
        assert again.table.rowCount() == 1

    def test_invalid_slots_are_refused(self, screen):
        self._slot(screen, "Bad", "25:00", "12:00", "/nowhere")
        before = music_ctrl.get_slots()
        screen._save()
        screen.box.warning.assert_called_once()
        assert music_ctrl.get_slots() == before

    def test_add_and_remove_rows(self, screen):
        self._slot(screen, "A", "07:00", "08:00", "")
        self._slot(screen, "B", "08:00", "09:00", "")
        screen.table.selectRow(0)
        screen._remove_row()
        assert [screen.table.item(r, 0).text() for r in range(screen.table.rowCount())] == ["B"]
        screen.table.setCurrentCell(-1, -1)
        screen._remove_row()
        assert screen.table.rowCount() == 1

    def test_browse_sets_the_folder_of_the_selected_slot(self, screen, monkeypatch):
        self._slot(screen, "A", "07:00", "08:00", "")
        screen.table.setCurrentCell(-1, -1)
        screen._browse()
        screen.box.information.assert_called_once()
        screen.table.selectRow(0)
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "/music/morning")
        screen._browse()
        assert screen.table.item(0, 3).text() == "/music/morning"

    def test_a_failure_while_saving_is_reported(self, screen, monkeypatch, tmp_path):
        self._slot(screen, "Morning", "07:00", "12:00", str(tmp_path))
        def boom(slots):
            raise RuntimeError("disk full")
        monkeypatch.setattr(music_ctrl, "save_slots", boom)
        screen._save()
        assert screen.box.errors == ["Could not save music settings."] and screen.isVisible()
