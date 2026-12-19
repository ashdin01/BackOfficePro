"""Qt silently ignores a stylesheet it cannot parse, leaving a plain grey widget.
Easy to cause: in an f-string "{{" means "{", but in the next plain string it means
two braces. Build each screen and fail on any such warning."""
from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import QtMsgType, qInstallMessageHandler

from utils import updater


@pytest.fixture
def qt_warnings():
    seen = []
    previous = qInstallMessageHandler(lambda kind, ctx, msg: seen.append(msg))
    yield seen
    qInstallMessageHandler(previous)


def _build(name, monkeypatch):
    if name == "atria":
        from views.settings.settings_atria import AtriaScreen
        return AtriaScreen()
    if name == "updates":
        monkeypatch.setattr(updater, "check_for_update", lambda v: None)
        monkeypatch.setattr(updater, "rollback_plan", lambda: None)
        from views.settings.settings_updates import UpdatesScreen
        return UpdatesScreen()
    if name == "banner":
        from views.update_banner import UpdateBanner
        return UpdateBanner()
    if name == "health":
        from views.widgets.health_panel import HealthPanel
        return HealthPanel()
    if name == "backup":
        from views.settings.settings_backup import BackupScreen
        return BackupScreen()
    if name == "hub":
        from views.settings.settings_hub import SettingsHub
        return SettingsHub()


@pytest.mark.parametrize("name", ["atria", "updates", "banner", "health", "backup", "hub"])
def test_stylesheets_parse(qtbot, test_db, monkeypatch, qt_warnings, name):
    widget = _build(name, monkeypatch)
    qtbot.addWidget(widget)
    widget.show()
    if name == "health":
        from controllers import health_controller as hc
        widget.show_checks([hc.Check("a", "A", hc.BAD, "x")])
    if name == "banner":
        widget._results.put(updater.Release("9.9.9", "", "", "u", "n", "s", 1))
        widget._drain()
    bad = [m for m in qt_warnings if "stylesheet" in m.lower()]
    assert bad == []
