"""IdleLock (utils/idle_lock.py): notices when nobody has used the app."""
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLineEdit

from config.constants import IDLE_LOCK_MINUTES
from utils.idle_lock import IdleLock


class Clock:
    """A clock the test moves by hand; `now` drives both the monotonic and wall readings."""
    def __init__(self):
        self.mono = 1000.0
        self.wall = 5_000_000.0

    def advance(self, seconds, wall_only=False):
        self.wall += seconds
        if not wall_only:
            self.mono += seconds


@pytest.fixture()
def clock():
    return Clock()


@pytest.fixture()
def lock(qtbot, clock):
    watcher = IdleLock(30 * 60, monotonic=lambda: clock.mono, wall=lambda: clock.wall)
    watcher.fired = []
    watcher.idle.connect(lambda: watcher.fired.append(1))
    watcher.start()
    yield watcher
    watcher.stop()


def test_default_is_thirty_minutes():
    assert IDLE_LOCK_MINUTES == 30


def test_nothing_happens_before_the_timeout(lock, clock):
    clock.advance(30 * 60 - 1)
    lock.check()
    assert lock.fired == []


def test_locks_once_the_timeout_is_reached(lock, clock):
    clock.advance(30 * 60)
    lock.check()
    assert lock.fired == [1]


def test_signals_only_once_per_idle_spell(lock, clock):
    clock.advance(40 * 60)
    lock.check()
    lock.check()
    assert lock.fired == [1]


def test_restarting_counts_from_that_moment(lock, clock):
    clock.advance(40 * 60)
    lock.check()
    lock.start()                       # signed back in
    clock.advance(29 * 60)
    lock.check()
    assert lock.fired == [1]
    clock.advance(60)
    lock.check()
    assert lock.fired == [1, 1]


class TestActivity:
    @pytest.mark.parametrize("act", ["click", "key", "move"])
    def test_use_resets_the_clock(self, qtbot, lock, clock, act):
        box = QLineEdit()
        qtbot.addWidget(box)
        box.show()
        clock.advance(29 * 60)
        if act == "click":
            qtbot.mouseClick(box, Qt.MouseButton.LeftButton)
        elif act == "key":
            qtbot.keyClick(box, Qt.Key.Key_A)
        else:
            qtbot.mouseMove(box)
        clock.advance(29 * 60)         # 58 minutes since the start, 29 since the last use
        lock.check()
        assert lock.fired == []
        clock.advance(60)
        lock.check()
        assert lock.fired == [1]

    def test_activity_in_any_window_counts(self, qtbot, lock, clock):
        other = QLineEdit()
        qtbot.addWidget(other)
        other.show()
        clock.advance(25 * 60)
        qtbot.keyClick(other, Qt.Key.Key_B)
        clock.advance(25 * 60)
        lock.check()
        assert lock.fired == []

    def test_events_are_never_swallowed(self, qtbot, lock):
        box = QLineEdit()
        qtbot.addWidget(box)
        box.show()
        qtbot.keyClicks(box, "abc")
        assert box.text() == "abc"


class TestClocks:
    def test_a_sleeping_computer_still_locks_on_wake(self, lock, clock):
        """Some monotonic clocks pause during sleep; the wall clock does not."""
        clock.advance(2 * 3600, wall_only=True)
        lock.check()
        assert lock.fired == [1]

    def test_the_wall_clock_going_backwards_does_not_lock_early(self, lock, clock):
        clock.wall -= 3600
        clock.advance(10 * 60)
        lock.check()
        assert lock.fired == []


class TestSwitchedOff:
    def test_zero_minutes_never_locks(self, qtbot, clock):
        off = IdleLock(0, monotonic=lambda: clock.mono, wall=lambda: clock.wall)
        fired = []
        off.idle.connect(lambda: fired.append(1))
        off.start()
        clock.advance(24 * 3600)
        off.check()
        assert fired == [] and not off.enabled
        off.stop()

    def test_stopped_lock_never_fires(self, lock, clock):
        lock.stop()
        clock.advance(3600)
        lock.check()
        assert lock.fired == []

    def test_timer_polls_while_watching_only(self, lock):
        assert lock._timer.isActive()
        lock.stop()
        assert not lock._timer.isActive()
