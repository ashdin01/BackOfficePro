"""Home-screen panel: one line when all is well, the problems spelled out when not."""
import logging
import queue
import threading

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

import config.styles as styles
from controllers import health_controller as health

_COLOUR = {health.OK: styles.CLR_SUCCESS, health.WARN: "#EF9F27",
           health.BAD: styles.CLR_DANGER, health.OFF: styles.CLR_MUTED}
_MARK = {health.OK: "✓", health.WARN: "⚠", health.BAD: "✗", health.OFF: "–"}


class HealthPanel(QFrame):
    """The checks run on a thread that only fills a queue; the panel's own timer
    reads it, so a check that is still running can never touch a closed window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._checks: list = []
        self._expanded = False
        self._running = False
        self._results = queue.Queue()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 10)
        outer.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel("System health")
        title.setStyleSheet(
            f"font-size: 12px; color: {styles.CLR_EXTRA_DIM}; letter-spacing: 1px; background: transparent;")
        head.addWidget(title)
        self.summary = QLabel("Checking…")
        self.summary.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {styles.CLR_MUTED}; background: transparent;")
        head.addWidget(self.summary)
        head.addStretch()
        self.toggle = QPushButton("Show all")
        self.toggle.setFlat(True)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.setStyleSheet(f"color: {styles.CLR_MUTED}; font-size: 11px; border: none; background: transparent;")
        self.toggle.clicked.connect(self._toggle)
        head.addWidget(self.toggle)
        outer.addLayout(head)

        self.rows = QVBoxLayout()
        self.rows.setSpacing(3)
        outer.addLayout(self.rows)
        self._paint(health.OK)

        from PyQt6.QtCore import QTimer
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._drain)
        self._poll.start(300)

    # ── running ───────────────────────────────────────────────────────
    def refresh(self):
        if self._running:
            return
        self._running = True

        def _work():
            try:
                self._results.put(health.run_checks())
            except Exception:
                logging.exception("Health checks crashed")
                self._results.put(None)
        threading.Thread(target=_work, daemon=True, name="health-checks").start()

    def _drain(self):
        try:
            checks = self._results.get_nowait()
        except queue.Empty:
            return
        self._running = False
        if checks is None:
            checks = [health.Check("health", "Health checks", health.WARN, "Could not run")]
        self.show_checks(checks)

    # ── showing ───────────────────────────────────────────────────────
    def show_checks(self, checks):
        self._checks = list(checks)
        state = health.overall(self._checks)
        found = health.problems(self._checks)
        if not found:
            self.summary.setText("✓  Everything is working")
        else:
            n = len(found)
            self.summary.setText(f"{_MARK[state]}  {n} thing{'s need' if n != 1 else ' needs'} attention")
        self.summary.setStyleSheet(
            f"font-size: 13px; font-weight: bold; color: {_COLOUR[state]}; background: transparent;")
        self._paint(state)
        self._fill_rows()

    def _paint(self, state):
        self.setStyleSheet(
            f"HealthPanel {{ background: {styles.CLR_BG_PANEL}; border-radius: 8px; "
            f"border-left: 4px solid {_COLOUR[state]}; }}")

    def _visible(self):
        return self._checks if self._expanded else health.problems(self._checks)

    def _fill_rows(self):
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for c in self._visible():
            line = QLabel(f"<span style='color:{_COLOUR[c.status]}'>{_MARK[c.status]}</span>  "
                          f"<b>{c.name}</b>  <span style='color:{styles.CLR_MUTED}'>{c.detail}</span>")
            line.setTextFormat(Qt.TextFormat.RichText)
            line.setWordWrap(True)
            line.setStyleSheet("font-size: 12px; background: transparent;")
            self.rows.addWidget(line)
        self.toggle.setText("Show problems only" if self._expanded else "Show all")
        self.toggle.setVisible(bool(self._checks))

    def _toggle(self):
        self._expanded = not self._expanded
        self._fill_rows()
