"""A button in the sidebar that appears when a newer BackOfficePro is available."""
import logging
import queue
import threading

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QPushButton

import config.styles as styles
from config.settings import APP_VERSION
from utils import updater

FIRST_CHECK_MS = 30_000
RECHECK_MS = 6 * 3_600_000


class UpdateBanner(QPushButton):
    """Checks quietly in the background; shows itself only when there is news.
    A failed check (no internet) is logged and otherwise ignored. The checking
    thread only fills a queue that the banner's own timer reads, so it never
    touches the banner after the window has gone."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(34)
        self.setStyleSheet(
            f"QPushButton{{background:{styles.CLR_ACCENT};border:none;border-radius:4px;"
            "color:white;font-weight:bold;font-size:11px;}}"
            f"QPushButton:hover{{background:{styles.CLR_ACCENT_HOVER};}}")
        self.hide()
        self._checking = False
        self._results = queue.Queue()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.check)
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._drain)
        self._poll.start(500)

    def start(self):
        """Begin checking: soon after opening, then every few hours."""
        if not updater.can_self_update():
            return
        QTimer.singleShot(FIRST_CHECK_MS, self.check)
        self._timer.start(RECHECK_MS)

    def check(self):
        if self._checking:
            return
        self._checking = True

        def _work():
            try:
                self._results.put(updater.check_for_update(APP_VERSION))
            except Exception as e:
                logging.info("Update check skipped: %s", e)
                self._results.put(None)
        threading.Thread(target=_work, daemon=True, name="update-check").start()

    def _drain(self):
        try:
            release = self._results.get_nowait()
        except queue.Empty:
            return
        self._checking = False
        if release is None:
            return
        self.setText(f"⬆  Update available: {release.version}")
        self.show()
