"""ATRIA login screen — the username and password the daily sales import uses."""
import logging
import queue
import threading

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)

import config.styles as styles
from controllers import atria_credentials_controller as creds

_STATUS_TEXT = {
    "keystore": "✓ A login is saved in Windows Credential Manager",
    "environment": "A login is set through the ATRIA_USERNAME and ATRIA_PASSWORD settings of this PC",
    "incomplete": "⚠ Only half a login is saved. Enter the username and password again.",
    "none": "⚠ No login is saved. Sales cannot import until you enter one.",
}


class AtriaScreen(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ATRIA Login")
        self.setMinimumWidth(560)
        self._results = queue.Queue()
        self._testing = False
        self._build_ui()
        self._load()
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._drain)
        self._poll.start(200)

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(14)

        title = QLabel("ATRIA Login")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        outer.addWidget(title)
        intro = QLabel("The username and password BackOfficePro uses to fetch your daily sales "
                       "from ATRIA. They are stored in Windows Credential Manager, not in your "
                       "database, so they are not in your backups. Keep a copy somewhere safe.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color: grey; font-size: 9pt;")
        outer.addWidget(intro)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("font-weight: bold;")
        outer.addWidget(self.status)

        form = QFormLayout()
        self.username = QLineEdit()
        self.username.setMinimumWidth(300)
        form.addRow("ATRIA username", self.username)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("ATRIA password", self.password)
        outer.addLayout(form)
        self.hint = QLabel("")
        self.hint.setStyleSheet("color: grey; font-size: 8pt;")
        outer.addWidget(self.hint)

        self.result = QLabel("")
        self.result.setWordWrap(True)
        outer.addWidget(self.result)

        row = QHBoxLayout()
        self.btn_test = QPushButton("Test Login")
        self.btn_test.clicked.connect(self._test)
        row.addWidget(self.btn_test)
        row.addStretch()
        btn_cancel = QPushButton("Cancel  [Esc]")
        btn_cancel.clicked.connect(self.close)
        row.addWidget(btn_cancel)
        self.btn_save = QPushButton("Save  [Ctrl+S]")
        self.btn_save.setStyleSheet(
            f"QPushButton {{ background: {styles.CLR_ACCENT}; color: white; border: none; "
            "border-radius: 4px; padding: 6px 18px; font-weight: bold; }")
        self.btn_save.clicked.connect(self._save)
        row.addWidget(self.btn_save)
        outer.addLayout(row)
        outer.addStretch()

        QShortcut(QKeySequence("Ctrl+S"), self, self._save)
        QShortcut(QKeySequence("Escape"), self, self.close)

    def _load(self):
        info = creds.status()
        self.status.setText(_STATUS_TEXT[info["source"]])
        self.username.setText(info["username"])
        self.password.clear()
        self.hint.setText("Leave the password blank to keep the one already saved."
                          if info["source"] == "keystore" else "")

    def _set_result(self, ok, text):
        colour = styles.CLR_SUCCESS if ok else styles.CLR_DANGER
        self.result.setStyleSheet(f"color: {colour}; font-weight: bold;")
        self.result.setText(text)

    def _save(self):
        ok, message = creds.save(self.username.text(), self.password.text())
        self._set_result(ok, message)
        if ok:
            self._load()

    # ── test: a real login to ATRIA, off the screen's thread ──────────
    def _test(self):
        if self._testing:
            return
        self._testing = True
        self.btn_test.setEnabled(False)
        self._set_result(True, "Trying ATRIA…")
        user, password = self.username.text(), self.password.text()

        def _work():
            try:
                self._results.put(creds.test_login(user, password))
            except Exception as e:
                logging.exception("ATRIA login test crashed")
                self._results.put((False, f"The test could not run: {e}"))
        threading.Thread(target=_work, daemon=True, name="atria-login-test").start()

    def _drain(self):
        try:
            ok, message = self._results.get_nowait()
        except queue.Empty:
            return
        self._testing = False
        self.btn_test.setEnabled(True)
        self._set_result(ok, message)
