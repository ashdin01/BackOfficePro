"""Settings hub, tax rate and API key screens, and the PO "Add Charge" dialog."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtWidgets import QApplication, QDialog, QLineEdit, QMessageBox, QPushButton

import controllers.settings_controller as settings_ctrl


def _show(qtbot, widget):
    qtbot.addWidget(widget)
    widget.show()
    QApplication.processEvents()
    return widget


def _boxes(monkeypatch, module):
    box = MagicMock(spec=QMessageBox)
    box.StandardButton = QMessageBox.StandardButton
    box.question.return_value = QMessageBox.StandardButton.Yes
    monkeypatch.setattr(module, "QMessageBox", box)
    return box


class TestSettingsHub:
    def test_one_card_per_settings_screen(self, qtbot, test_db):
        import views.settings.settings_hub as hub
        screen = _show(qtbot, hub.SettingsHub())
        cards = [b for b in screen.findChildren(QPushButton)]
        assert len(cards) == len(hub._CARDS) == 13

    @pytest.mark.parametrize("key", [c[3] for c in __import__("views.settings.settings_hub",
                                                              fromlist=["_CARDS"])._CARDS])
    def test_every_card_points_at_a_screen_that_exists(self, key, monkeypatch):
        """Opening a card imports the module and class named for it; both must be real."""
        import importlib
        import views.settings.settings_hub as hub
        looked_up = {}
        real_import = importlib.import_module

        def spy(path):
            module = real_import(path)
            looked_up["module"] = module
            return module

        class Stub:
            def __init__(self): pass
            def show(self): pass
            def raise_(self): pass

        monkeypatch.setattr(importlib, "import_module", spy)
        wins = []
        # Run the real lookup, but swap the class it finds for a stub so no window opens.
        monkeypatch.setattr(real_import("views.settings." + {
            "StoreDetailsScreen": "settings_store", "UsersScreen": "settings_users",
            "PurchaseOrdersScreen": "settings_purchase_orders", "BackupScreen": "settings_backup",
            "WeatherScreen": "settings_weather",
            "ApiAccessScreen": "settings_api", "TaxRatesScreen": "settings_tax",
            "DailyReportScreen": "settings_daily_report",
            "LabelPrintingScreen": "settings_labels", "ScaleLabelsScreen": "settings_scale_labels",
            "MusicScreen": "settings_music", "UpdatesScreen": "settings_updates",
            "AtriaScreen": "settings_atria"}[key]), key, Stub)
        hub._open_settings_screen(key, wins)
        assert len(wins) == 1 and isinstance(wins[0], Stub)
        assert hasattr(looked_up["module"], key)

    def test_a_card_opens_its_screen_and_keeps_the_window(self, qtbot, test_db, monkeypatch):
        import views.settings.settings_hub as hub
        import views.settings.settings_tax as tax
        made = MagicMock()
        monkeypatch.setattr(tax, "TaxRatesScreen", made)
        wins = []
        hub._open_settings_screen("TaxRatesScreen", wins)
        made.assert_called_once()
        made.return_value.show.assert_called_once()
        assert wins == [made.return_value]

    def test_a_card_click_calls_the_opener(self, qtbot, test_db, monkeypatch):
        import views.settings.settings_hub as hub
        opened = []
        monkeypatch.setattr(hub, "_open_settings_screen", lambda key, wins: opened.append(key))
        screen = _show(qtbot, hub.SettingsHub())
        for card in screen.findChildren(QPushButton):
            card.click()
        assert opened == [key for *_rest, key in hub._CARDS]


class TestTaxRates:
    @pytest.fixture()
    def screen(self, qtbot, test_db, monkeypatch):
        import views.settings.settings_tax as mod
        widget = _show(qtbot, mod.TaxRatesScreen())
        widget.box = _boxes(monkeypatch, mod)
        return widget

    def test_defaults_to_ten_percent(self, screen):
        assert screen._gst_rate.value() == 10.0

    def test_saves_the_rate_and_closes(self, screen):
        screen._gst_rate.setValue(12.5)
        screen._save()
        assert settings_ctrl.get_setting("gst_rate") == "12.5"
        screen.box.information.assert_called_once()
        assert not screen.isVisible()

    def test_loads_the_saved_rate(self, qtbot, screen):
        import views.settings.settings_tax as mod
        settings_ctrl.set_setting("gst_rate", "15.0")
        assert _show(qtbot, mod.TaxRatesScreen())._gst_rate.value() == 15.0

    def test_a_garbled_saved_rate_falls_back_to_ten(self, qtbot, screen):
        import views.settings.settings_tax as mod
        settings_ctrl.set_setting("gst_rate", "ten")
        assert _show(qtbot, mod.TaxRatesScreen())._gst_rate.value() == 10.0


class TestApiKeyScreen:
    @pytest.fixture()
    def keys(self, monkeypatch):
        import views.settings.settings_api as mod
        state = {"key": "old-key", "stored": []}
        monkeypatch.setattr(mod, "resolve_api_key", lambda: state["key"])
        monkeypatch.setattr(mod, "store_api_key", lambda k: (state.update(key=k), state["stored"].append(k)))
        return state

    @pytest.fixture()
    def screen(self, qtbot, test_db, keys, monkeypatch):
        import views.settings.settings_api as mod
        widget = _show(qtbot, mod.ApiAccessScreen())
        widget.box = _boxes(monkeypatch, mod)
        return widget

    def test_shows_the_current_key_hidden_until_asked(self, screen):
        assert screen._api_key_edit.text() == "old-key"
        assert screen._api_key_edit.echoMode() == QLineEdit.EchoMode.Password
        next(b for b in screen.findChildren(QPushButton) if b.text() == "Show").click()
        assert screen._api_key_edit.echoMode() == QLineEdit.EchoMode.Normal

    def test_copy_puts_the_key_on_the_clipboard(self, screen):
        next(b for b in screen.findChildren(QPushButton) if b.text() == "Copy").click()
        assert QApplication.clipboard().text() == "old-key"

    def test_regenerating_makes_a_new_64_character_key(self, screen, keys):
        screen._regenerate_api_key()
        assert len(keys["key"]) == 64 and keys["key"] != "old-key"
        assert screen._api_key_edit.text() == keys["key"] and keys["stored"] == [keys["key"]]
        assert "no restart needed" in screen.box.information.call_args.args[2]

    def test_declining_keeps_the_old_key(self, screen, keys):
        screen.box.question.return_value = QMessageBox.StandardButton.No
        screen._regenerate_api_key()
        assert keys["key"] == "old-key" and keys["stored"] == []

    def test_each_regeneration_is_different(self, screen, keys):
        screen._regenerate_api_key()
        first = keys["key"]
        screen._regenerate_api_key()
        assert keys["key"] != first


class TestAddChargeDialog:
    @pytest.fixture()
    def dialog(self, qtbot, monkeypatch):
        import views.purchase_orders.add_charge_dialog as mod
        dlg = mod.AddChargeDialog()
        qtbot.addWidget(dlg)
        dlg.box = _boxes(monkeypatch, mod)
        return dlg

    def _type(self, dialog, code):
        dialog.type_combo.setCurrentIndex(dialog.type_combo.findData(code))

    def test_description_follows_the_type_until_edited(self, dialog):
        first = dialog.desc_edit.text()
        self._type(dialog, "ROUNDING")
        assert dialog.desc_edit.text() != first or dialog.type_combo.currentText() == first
        dialog.desc_edit.setText("Pallet freight")
        dialog.desc_edit.setModified(True)
        self._type(dialog, "OTHER")
        assert dialog.desc_edit.text() == "Pallet freight"

    def test_a_positive_charge_is_accepted(self, dialog):
        self._type(dialog, "FREIGHT")
        dialog.amount_spin.setValue(22.0)
        dialog._on_add()
        assert dialog.result() == QDialog.DialogCode.Accepted
        assert dialog.data() == {"charge_type": "FREIGHT", "description": dialog.type_combo.currentText(),
                                 "tax_rate": 10.0, "amount_inc_tax": 22.0}

    def test_zero_is_refused(self, dialog):
        dialog._on_add()
        assert dialog.box.warning.call_args.args[2] == "Enter a non-zero amount."
        assert dialog.result() != QDialog.DialogCode.Accepted

    def test_only_rounding_can_go_negative(self, dialog):
        self._type(dialog, "FREIGHT")
        assert dialog.amount_spin.minimum() == 0
        self._type(dialog, "ROUNDING")
        assert dialog.amount_spin.minimum() < 0
        dialog.amount_spin.setValue(-0.05)
        dialog._on_add()
        assert dialog.result() == QDialog.DialogCode.Accepted
        assert dialog.data()["amount_inc_tax"] == -0.05

    def test_rounding_defaults_to_gst_free(self, dialog):
        self._type(dialog, "ROUNDING")
        assert dialog.tax_combo.currentData() == 0.0

    def test_a_negative_amount_cannot_survive_switching_back(self, dialog):
        self._type(dialog, "ROUNDING")
        dialog.amount_spin.setValue(-0.05)
        self._type(dialog, "FREIGHT")
        dialog._on_add()
        assert dialog.result() != QDialog.DialogCode.Accepted

    def test_a_blank_description_falls_back_to_the_type_name(self, dialog):
        self._type(dialog, "FUEL_LEVY")
        dialog.desc_edit.setText("   ")
        dialog.amount_spin.setValue(5)
        assert dialog.data()["description"] == dialog.type_combo.currentText()
