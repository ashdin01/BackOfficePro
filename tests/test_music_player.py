"""The shop music engine and sidebar panel, with a stand-in for the audio system."""
import pytest

pytest.importorskip("PyQt6.QtMultimedia", exc_type=ImportError)

from PyQt6.QtCore import QObject, QUrl, pyqtSignal
from PyQt6.QtMultimedia import QMediaPlayer

import controllers.music_controller as music_ctrl
import views.widgets.music_player as player_mod


class FakeAudio:
    def __init__(self):
        self.volume, self.device = None, None
    def setVolume(self, v): self.volume = v
    def setDevice(self, d): self.device = d


class FakeDevice:
    def __init__(self, name, ident):
        self._name, self._id = name, ident
    def description(self): return self._name
    def id(self): return self._id


class FakePlayer(QObject):
    MediaStatus = QMediaPlayer.MediaStatus
    PlaybackState = QMediaPlayer.PlaybackState
    mediaStatusChanged = pyqtSignal(object)
    errorOccurred = pyqtSignal(object, str)

    def __init__(self):
        super().__init__()
        self.calls, self._source, self.state = [], QUrl(), QMediaPlayer.PlaybackState.StoppedState
    def setAudioOutput(self, audio): self.audio = audio
    def setSource(self, url): self._source = url; self.calls.append(("source", url.toLocalFile()))
    def source(self): return self._source
    def play(self): self.state = QMediaPlayer.PlaybackState.PlayingState; self.calls.append(("play",))
    def pause(self): self.state = QMediaPlayer.PlaybackState.PausedState; self.calls.append(("pause",))
    def stop(self): self.state = QMediaPlayer.PlaybackState.StoppedState; self.calls.append(("stop",))
    def playbackState(self): return self.state


class FakeDevices:
    outputs = [FakeDevice("Speakers", b"\x01\x02"), FakeDevice("HDMI", b"\x0a\x0b")]
    @staticmethod
    def audioOutputs(): return list(FakeDevices.outputs)
    @staticmethod
    def defaultAudioOutput(): return "DEFAULT"


@pytest.fixture(autouse=True)
def fake_audio(monkeypatch):
    monkeypatch.setattr(player_mod, "QAudioOutput", FakeAudio)
    monkeypatch.setattr(player_mod, "QMediaPlayer", FakePlayer)
    monkeypatch.setattr(player_mod, "QMediaDevices", FakeDevices)
    monkeypatch.setattr(player_mod, "_engine", None)


@pytest.fixture()
def folder(tmp_path):
    for name in ("b.mp3", "a.mp3", "c.flac", "notes.txt"):
        (tmp_path / name).write_text("x")
    return tmp_path


def _all_day(folder_path, name="All day"):
    music_ctrl.save_slots([{"name": name, "start": "00:00", "end": "23:59", "folder": str(folder_path)}])


def _engine(qtbot, enabled=True):
    music_ctrl.set_enabled(enabled)
    engine = player_mod.MusicEngine()
    engine._timer.stop()
    return engine


def _played(engine):
    return [c[1] for c in engine._player.calls if c[0] == "source"]


class TestDevices:
    def test_output_devices_are_listed_with_ids_as_hex(self):
        assert player_mod.output_devices() == [("Speakers", "0102"), ("HDMI", "0a0b")]


class TestScheduling:
    def test_disabled_means_silence(self, qtbot, test_db, folder):
        _all_day(folder)
        engine = _engine(qtbot, enabled=False)
        assert _played(engine) == [] and engine.now_playing == "" and engine.slot_name == ""

    def test_plays_the_current_slots_folder(self, qtbot, test_db, folder):
        _all_day(folder)
        engine = _engine(qtbot)
        assert engine.slot_name == "All day" and engine.is_playing
        assert sorted(p.rsplit("/", 1)[-1] for p in engine._playlist) == ["a.mp3", "b.mp3", "c.flac"]
        assert engine.now_playing in ("a", "b", "c")

    def test_outside_every_slot_music_stops(self, qtbot, test_db, folder):
        music_ctrl.save_slots([{"name": "Never", "start": "03:00", "end": "03:01", "folder": str(folder)}])
        engine = _engine(qtbot)
        engine.tick()
        assert not engine.is_playing and engine.now_playing == ""

    def test_a_slot_with_no_tracks_plays_nothing(self, qtbot, test_db, tmp_path):
        _all_day(tmp_path / "empty")
        engine = _engine(qtbot)
        assert _played(engine) == [] and engine.now_playing == ""

    def test_ticking_in_the_same_slot_does_not_restart_the_track(self, qtbot, test_db, folder):
        _all_day(folder)
        engine = _engine(qtbot)
        before = list(engine._player.calls)
        engine.tick()
        assert engine._player.calls == before

    def test_a_new_slot_starts_a_new_playlist(self, qtbot, test_db, folder, tmp_path_factory):
        _all_day(folder, "First")
        engine = _engine(qtbot)
        other = tmp_path_factory.mktemp("other")
        (other / "z.mp3").write_text("x")
        _all_day(other, "Second")
        engine.tick()
        assert engine.slot_name == "Second" and engine.now_playing == "z"

    def test_a_paused_listener_is_not_interrupted_by_a_new_slot(self, qtbot, test_db, folder):
        _all_day(folder, "First")
        engine = _engine(qtbot)
        engine.user_paused = True
        _all_day(folder, "Second")
        engine._player.calls.clear()
        engine.tick()
        assert _played(engine) == [] and engine.slot_name == "Second"

    def test_changes_are_announced(self, qtbot, test_db, folder):
        _all_day(folder)
        engine = _engine(qtbot)
        with qtbot.waitSignal(engine.changed, timeout=1000):
            engine.tick()


class TestPlayback:
    @pytest.fixture()
    def engine(self, qtbot, test_db, folder):
        _all_day(folder)
        return _engine(qtbot)

    def test_next_moves_through_the_playlist_then_reshuffles(self, engine):
        first = engine.now_playing
        engine.next()
        assert engine.now_playing != first and engine._idx == 1
        engine.next()
        engine.next()                              # past the end: a fresh shuffle starts again
        assert engine._idx == 0

    def test_next_with_an_emptied_folder_stops_advancing(self, engine, folder):
        for f in folder.iterdir():
            f.unlink()
        engine._idx = len(engine._playlist) - 1
        engine.next()
        assert engine._playlist == []

    def test_next_with_nothing_loaded_does_nothing(self, qtbot, test_db):
        engine = _engine(qtbot, enabled=False)
        engine.next()
        assert _played(engine) == []

    def test_pausing_and_resuming(self, engine):
        engine.toggle_pause()
        assert engine.user_paused and ("pause",) in engine._player.calls
        engine._player.calls.clear()
        engine.toggle_pause()
        assert not engine.user_paused and engine._player.calls == [("play",)]

    def test_resuming_with_no_track_loaded_starts_one(self, engine):
        engine._player._source = QUrl()
        engine.user_paused = True
        engine._player.calls.clear()
        engine.toggle_pause()
        assert _played(engine) != []

    def test_pause_does_nothing_when_disabled_or_empty(self, qtbot, test_db):
        engine = _engine(qtbot, enabled=False)
        engine.toggle_pause()
        assert not engine.user_paused

    def test_a_finished_track_moves_on(self, engine):
        first = engine.now_playing
        engine._player.mediaStatusChanged.emit(QMediaPlayer.MediaStatus.EndOfMedia)
        assert engine.now_playing != first and engine._failures == 0

    def test_other_player_states_are_ignored(self, engine):
        first = engine.now_playing
        engine._player.mediaStatusChanged.emit(QMediaPlayer.MediaStatus.LoadingMedia)
        assert engine.now_playing == first

    def test_an_unplayable_track_is_skipped(self, engine):
        first = engine.now_playing
        engine._player.errorOccurred.emit(None, "bad codec")
        assert engine.now_playing != first and engine._failures == 1

    def test_if_every_track_fails_it_stops_rather_than_spinning(self, engine):
        for _ in range(len(engine._playlist)):
            engine._player.errorOccurred.emit(None, "bad codec")
        assert engine._playlist == [] and engine.now_playing == ""


class TestSettings:
    def test_reload_applies_volume_and_the_chosen_device(self, qtbot, test_db, folder):
        music_ctrl.set_volume(30)
        music_ctrl.set_output("0a0b")
        engine = _engine(qtbot, enabled=False)
        assert engine._audio.volume == pytest.approx(0.30)
        assert engine._audio.device.description() == "HDMI"

    def test_no_chosen_device_means_the_system_default(self, qtbot, test_db):
        music_ctrl.set_output("")
        assert _engine(qtbot, enabled=False)._audio.device == "DEFAULT"

    def test_an_unplugged_device_is_ignored(self, qtbot, test_db):
        music_ctrl.set_output("ffff")
        assert _engine(qtbot, enabled=False)._audio.device is None

    def test_set_volume_saves_and_applies(self, qtbot, test_db):
        engine = _engine(qtbot, enabled=False)
        engine.set_volume(80)
        assert music_ctrl.get_volume() == 80 and engine._audio.volume == pytest.approx(0.8)

    def test_get_engine_is_created_once(self, qtbot, test_db):
        music_ctrl.set_enabled(False)
        assert player_mod.get_engine() is player_mod.get_engine()


class TestPanel:
    @pytest.fixture()
    def panel(self, qtbot, test_db, folder):
        _all_day(folder)
        music_ctrl.set_enabled(True)
        widget = player_mod.MusicPanel()
        qtbot.addWidget(widget)
        widget.show()
        widget._engine._timer.stop()
        return widget

    def test_shows_the_slot_and_track(self, panel):
        assert panel.slot_lbl.text() == "♪ All day"
        assert panel.track_lbl.text() == panel._engine.now_playing

    def test_hidden_when_music_is_off(self, panel):
        music_ctrl.set_enabled(False)
        panel.refresh()
        assert not panel.isVisible()

    def test_no_slot_message(self, panel):
        panel._engine._stop("")
        assert panel.slot_lbl.text() == "♪ no slot now" and panel.track_lbl.text() == "—"

    def test_the_pause_button_shows_the_state(self, panel):
        assert panel.pause_btn.text() == "⏸"
        panel.pause_btn.click()
        assert panel.pause_btn.text() == "▶" and panel._engine.user_paused

    def test_next_button_advances(self, panel):
        first = panel.track_lbl.text()
        panel.next_btn.click()
        assert panel.track_lbl.text() != first

    def test_the_volume_slider_sets_the_volume(self, panel):
        panel.vol.setValue(65)
        assert music_ctrl.get_volume() == 65

    def test_the_slider_follows_a_volume_set_elsewhere(self, panel):
        music_ctrl.set_volume(20)
        panel.refresh()
        assert panel.vol.value() == 20
