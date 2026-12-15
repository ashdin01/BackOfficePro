"""Detects that nobody has used the app for a while, so it can lock itself."""
import time

from PyQt6.QtCore import QEvent, QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication

# Anything a person does: moving or clicking the mouse, typing, scrolling, touching.
_ACTIVITY = frozenset({
    QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
    QEvent.Type.KeyPress, QEvent.Type.Wheel, QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate,
})


class IdleLock(QObject):
    """Emits `idle` once when there has been no activity anywhere in the app for
    `timeout_seconds`. Call start() to watch and stop() to pause (while locked).

    Time is measured on both the monotonic and the wall clock and the larger gap
    wins, so a laptop that slept (monotonic clocks may pause) still locks on wake.
    """
    idle = pyqtSignal()

    def __init__(self, timeout_seconds, parent=None, check_every_ms=15_000,
                 monotonic=time.monotonic, wall=time.time):
        super().__init__(parent)
        self.timeout_seconds = timeout_seconds
        self._monotonic, self._wall = monotonic, wall
        self._touch()
        self._watching = False
        self._timer = QTimer(self)
        self._timer.setInterval(check_every_ms)
        self._timer.timeout.connect(self.check)

    @property
    def enabled(self):
        return self.timeout_seconds > 0

    def start(self):
        """Begin watching, counting from now."""
        self._touch()
        self._watching = True
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        if self.enabled:
            self._timer.start()

    def stop(self):
        self._watching = False
        self._timer.stop()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)

    def seconds_idle(self):
        return max(self._monotonic() - self._mono_at, self._wall() - self._wall_at, 0)

    def check(self):
        """Emit `idle` (once) if the timeout has passed. Called by the timer."""
        if self._watching and self.enabled and self.seconds_idle() >= self.timeout_seconds:
            self.stop()          # one lock per idle spell; the owner restarts us after login
            self.idle.emit()

    def eventFilter(self, obj, event):
        if event.type() in _ACTIVITY:
            self._touch()
        return False             # never swallow an event

    def _touch(self):
        self._mono_at, self._wall_at = self._monotonic(), self._wall()
