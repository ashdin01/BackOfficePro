"""The small edit popups used all over Product Detail (views/widgets/text_popup.py)."""
import pytest
from unittest.mock import MagicMock
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QLabel, QLineEdit, QMessageBox, QPushButton,
)

import views.widgets.text_popup as popup


def _button(dlg, start):
    return next(b for b in dlg.findChildren(QPushButton) if b.text().startswith(start))


def _drive(monkeypatch, act):
    """Replace QDialog.exec with `act(dlg)`; whatever it clicks decides the result."""
    seen = {}

    def fake_exec(dlg):
        seen["dlg"] = dlg
        act(dlg)
        return QDialog.DialogCode.Accepted if dlg.result() == QDialog.DialogCode.Accepted \
            else QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    return seen


@pytest.fixture()
def box(monkeypatch):
    mock = MagicMock(spec=QMessageBox)
    monkeypatch.setattr(popup, "QMessageBox", mock)
    return mock


class TestTextPopup:
    def test_returns_the_trimmed_text(self, qtbot, monkeypatch):
        def act(dlg):
            dlg.findChild(QLineEdit).setText("  New name  ")
            _button(dlg, "Save").click()
        _drive(monkeypatch, act)
        assert popup.text_popup("Edit", "Description", "Old") == "New name"

    def test_starts_with_the_current_value(self, qtbot, monkeypatch):
        seen = _drive(monkeypatch, lambda dlg: _button(dlg, "Cancel").click())
        popup.text_popup("Edit", "Description", "Old")
        assert seen["dlg"].findChild(QLineEdit).text() == "Old"

    def test_cancel_returns_nothing(self, qtbot, monkeypatch):
        def act(dlg):
            dlg.findChild(QLineEdit).setText("changed")
            _button(dlg, "Cancel").click()
        _drive(monkeypatch, act)
        assert popup.text_popup("Edit", "Description", "Old") is None

    def test_a_blank_value_is_refused(self, qtbot, monkeypatch, box):
        def act(dlg):
            dlg.findChild(QLineEdit).setText("   ")
            _button(dlg, "Save").click()
            assert dlg.result() != QDialog.DialogCode.Accepted      # still open
            _button(dlg, "Cancel").click()
        _drive(monkeypatch, act)
        assert popup.text_popup("Edit", "Description", "Old") is None
        assert "cannot be empty" in box.warning.call_args.args[2]


class TestOptionalTextPopup:
    def test_blank_is_allowed(self, qtbot, monkeypatch):
        def act(dlg):
            dlg.findChild(QLineEdit).setText("")
            _button(dlg, "Save").click()
        _drive(monkeypatch, act)
        assert popup.text_popup_optional("Edit", "Brand", "Old") == ""

    def test_none_current_value_is_shown_as_empty(self, qtbot, monkeypatch):
        seen = _drive(monkeypatch, lambda dlg: _button(dlg, "Cancel").click())
        assert popup.text_popup_optional("Edit", "Brand", None) is None
        assert seen["dlg"].findChild(QLineEdit).text() == ""

    def test_returns_the_trimmed_text(self, qtbot, monkeypatch):
        def act(dlg):
            dlg.findChild(QLineEdit).setText(" Fords ")
            _button(dlg, "Save").click()
        _drive(monkeypatch, act)
        assert popup.text_popup_optional("Edit", "Brand", "") == "Fords"


class TestPricePopup:
    def test_returns_the_price_with_four_decimals(self, qtbot, monkeypatch):
        def act(dlg):
            dlg.findChild(QDoubleSpinBox).setValue(2.4567)
            _button(dlg, "Save").click()
        seen = _drive(monkeypatch, act)
        assert popup.price_popup("Cost", "Cost Price", 1.0) == pytest.approx(2.4567)
        assert seen["dlg"].findChild(QDoubleSpinBox).decimals() == 4

    def test_cancel(self, qtbot, monkeypatch):
        _drive(monkeypatch, lambda dlg: _button(dlg, "Cancel").click())
        assert popup.price_popup("Cost", "Cost Price", 1.0) is None

    def test_the_preview_follows_the_value(self, qtbot, monkeypatch):
        shown = []

        def act(dlg):
            label = dlg.findChild(QLabel, "price_preview")
            shown.append(label.text())
            dlg.findChild(QDoubleSpinBox).setValue(7)
            shown.append(label.text())
            _button(dlg, "Cancel").click()
        _drive(monkeypatch, act)
        popup.price_popup("Sell", "Sell", 3, preview=lambda v: f"value={v:g}")
        assert shown == ["value=3", "value=7"]


class TestNumberPopup:
    def test_whole_numbers_only(self, qtbot, monkeypatch):
        def act(dlg):
            spin = dlg.findChild(QDoubleSpinBox)
            assert spin.decimals() == 0
            spin.setValue(12.7)
            _button(dlg, "Save").click()
        _drive(monkeypatch, act)
        assert popup.number_popup("Reorder", "Reorder point", 5) == 13

    def test_cancel(self, qtbot, monkeypatch):
        _drive(monkeypatch, lambda dlg: _button(dlg, "Cancel").click())
        assert popup.number_popup("Reorder", "Reorder point", 5) is None


class TestChoicePopup:
    def test_preselects_the_current_option_and_returns_the_pick(self, qtbot, monkeypatch):
        picked = []

        def act(dlg):
            combo = dlg.findChild(QComboBox)
            picked.append(combo.currentText())
            combo.setCurrentText("GST (10%)")
            _button(dlg, "Save").click()
        _drive(monkeypatch, act)
        assert popup.choice_popup("Tax", "Tax rate", ["GST Free (0%)", "GST (10%)"], "GST Free (0%)") == "GST (10%)"
        assert picked == ["GST Free (0%)"]

    def test_an_unknown_current_value_falls_back_to_the_first_option(self, qtbot, monkeypatch):
        seen = {}

        def act(dlg):
            seen["text"] = dlg.findChild(QComboBox).currentText()
            _button(dlg, "Cancel").click()
        _drive(monkeypatch, act)
        assert popup.choice_popup("Tax", "Tax rate", ["A", "B"], "Z") is None
        assert seen["text"] == "A"
