"""The test cleanup in conftest must stop timers that belong to no window.

The shop-music engine is a single object for the whole process. If its timer is
left running after the test that created it, it fires some 30 seconds later during
an unrelated test, reads settings from whatever database is current, and fails
that test with "no such table: settings". These two tests must run in this order.
"""
import pytest

pytest.importorskip("PyQt6.QtMultimedia", exc_type=ImportError)

import views.widgets.music_player as player_mod


from tests.test_music_player import FakeAudio, FakeDevices, FakePlayer


def test_a_something_starts_the_music_engine(qtbot, test_db, monkeypatch):
    monkeypatch.setattr(player_mod, "QAudioOutput", FakeAudio)
    monkeypatch.setattr(player_mod, "QMediaPlayer", FakePlayer)
    monkeypatch.setattr(player_mod, "QMediaDevices", FakeDevices)
    # Set directly, not with monkeypatch: like the real app, the engine outlives the test.
    player_mod._engine = player_mod.MusicEngine()
    assert player_mod._engine._timer.isActive()


def test_b_its_timer_does_not_outlive_that_test():
    engine = player_mod._engine
    if engine is None:
        pytest.skip("the engine was not created by the test before this one")
    try:
        assert not engine._timer.isActive()
    finally:
        player_mod._engine = None          # leave nothing behind for other tests
